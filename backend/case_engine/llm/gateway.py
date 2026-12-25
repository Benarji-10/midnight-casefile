"""LLMGateway: one entry point for every model call (ARCHITECTURE.md §10.1).

Chief-facing calls (router, chat) are admitted before queued scene calls, every call has a timeout, and every
failure (timeout, HTTP error, invalid JSON after one repair attempt, budget exhausted) falls back to the
deterministic mock so the investigation never stalls. Gemini calls set an explicit thinking level and an
output cap large enough for thinking tokens, and token usage is tracked per session.
"""

from __future__ import annotations

import asyncio
from collections import Counter
import json
import logging
import re
import time
from typing import Any, Callable, Literal, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from case_engine.llm.mock import MockLLM
from settings import Settings

logger = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)
Role = Literal["router", "chat", "dialogue", "planner", "casegen"]
PRIORITY_ROLES = {"router", "chat"}
MIN_OUTPUT_TOKENS = 1500
MAX_RATE_LIMIT_WAIT_S = 10.0


class LLMProviderError(RuntimeError):
    """An HTTP error from an OpenAI-compatible provider, with the provider's own explanation."""

    def __init__(self, provider: str, model: str, status: int, detail: str) -> None:
        super().__init__(f"{provider} {model} HTTP {status}: {detail}")
        self.status = status
        self.detail = detail


def _error_detail(res: httpx.Response) -> str:
    try:
        err = res.json().get("error")
        detail = err.get("message") if isinstance(err, dict) else err
    except (ValueError, AttributeError):
        detail = None
    return " ".join(str(detail or res.text or res.reason_phrase).split())[:240]


def _retry_after(res: httpx.Response) -> float | None:
    try:
        return float(res.headers.get("retry-after", ""))
    except ValueError:
        return None
# Thinking tokens count toward max_output_tokens, so the cap grows with the thinking level.
OUTPUT_FLOOR = {"minimal": 2048, "low": 4096, "medium": 8192, "high": 16384, "xhigh": 32768}
PROVIDER_DEFAULTS: dict[str, dict[str, str]] = {
    "gemini": {"*": "gemini-4-hydrogen"},
    "groq": {"*": "llama-3.3-70b-versatile", "router": "llama-3.1-8b-instant", "casegen": "openai/gpt-oss-120b"},
    "openai": {"*": "gpt-4o-mini"},
    "nvidia": {"*": "nvidia/llama-3.1-nemotron-70b-instruct"},
}


class PriorityLimiter:
    """Concurrency limiter where waiting priority calls always go before normal calls."""

    def __init__(self, total: int) -> None:
        self.total = max(1, total)
        self.in_use = 0
        self.priority_waiting = 0
        self._cond: asyncio.Condition | None = None

    def _condition(self) -> asyncio.Condition:
        if self._cond is None:
            self._cond = asyncio.Condition()
        return self._cond

    async def acquire(self, priority: bool) -> None:
        cond = self._condition()
        async with cond:
            if priority:
                self.priority_waiting += 1
            try:
                await cond.wait_for(lambda: self.in_use < self.total and (priority or self.priority_waiting == 0))
            finally:
                if priority:
                    self.priority_waiting -= 1
            self.in_use += 1

    async def release(self) -> None:
        cond = self._condition()
        async with cond:
            self.in_use -= 1
            cond.notify_all()


def extract_json(text: str) -> Any:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.IGNORECASE | re.DOTALL).strip()
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start != -1 and end > start:
        cleaned = cleaned[start : end + 1]
    return json.loads(cleaned)


def sampling_ignored(model: str) -> bool:
    """Gemini 4-family models ignore temperature/top_p/top_k, and Google asks callers to drop them."""
    return "gemini-4" in model or "helium" in model


def clamp_thinking(model: str, level: str) -> str:
    """Gemini Hydrogen has no `minimal` level; its lowest is `low`."""
    if level == "minimal" and "hydrogen" in model:
        return "low"
    return level


class LLMGateway:
    def __init__(self, settings: Settings, telemetry: Callable[[str, dict[str, Any]], None] | None = None) -> None:
        self.settings = settings
        self.telemetry = telemetry
        self.mock = MockLLM()
        self.limiter = PriorityLimiter(settings.llm_max_concurrency)
        self.calls: Counter[str] = Counter()
        self.usage: dict[str, Counter[str]] = {}
        self._http: httpx.AsyncClient | None = None
        self._gemini: Any = None
        self._no_thinking: set[str] = set()
        self._no_schema: set[str] = set()

    # ---- configuration ----------------------------------------------------------------------
    @property
    def provider(self) -> str:
        # Offline mode: force deterministic mock storyteller unless explicitly turned off.
        if self.settings.offline_mode:
            return "mock"
        p = self.settings.llm_provider.strip().lower()
        return p if (p == "mock" or self.settings.llm_api_key.strip()) else "mock"

    def model_for(self, role: Role) -> str:
        s = self.settings
        override = {"dialogue": s.llm_model_dialogue, "chat": s.llm_model_dialogue, "planner": s.llm_model_planner,
                    "router": s.llm_model_router, "casegen": s.llm_model_casegen}.get(role, "")
        if override.strip():
            return override.strip()
        if s.llm_model.strip():
            return s.llm_model.strip()
        defaults = PROVIDER_DEFAULTS.get(self.provider, PROVIDER_DEFAULTS["openai"])
        return defaults.get(role, defaults["*"])

    def thinking_for(self, role: Role, model: str) -> str:
        if self.provider != "gemini":
            return ""
        s = self.settings
        level = {"router": s.llm_thinking_router, "casegen": s.llm_thinking_casegen}.get(role, "") or s.llm_thinking_level
        return clamp_thinking(model, level) if level else ""

    def timeout_for(self, role: Role) -> float:
        return self.settings.llm_casegen_timeout_s if role == "casegen" else self.settings.llm_timeout_s

    def describe(self) -> dict[str, Any]:
        roles: tuple[Role, ...] = ("dialogue", "planner", "router", "casegen")
        return {"provider": self.provider,
                "models": {r: self.model_for(r) for r in roles},
                "thinking": {r: self.thinking_for(r, self.model_for(r)) or None for r in roles}}

    # ---- helpers ----------------------------------------------------------------------------
    def _mock(self, schema: type[T], purpose: str, ctx: dict[str, Any]) -> T:
        return schema.model_validate(self.mock.respond(purpose, ctx))

    def _emit(self, session_id: str, data: dict[str, Any]) -> None:
        if self.telemetry:
            try:
                self.telemetry(session_id, data)
            except Exception:  # telemetry must never break a call
                logger.exception("telemetry failed")

    def _count(self, session_id: str, usage: dict[str, int]) -> None:
        bucket = self.usage.setdefault(session_id, Counter())
        bucket["calls"] += 1
        for key, value in usage.items():
            bucket[key] += int(value or 0)

    def usage_for(self, session_id: str) -> dict[str, int]:
        return dict(self.usage.get(session_id, Counter()))

    # ---- public API -------------------------------------------------------------------------
    async def json(
        self,
        *,
        role: Role,
        schema: type[T],
        system: str,
        user: str,
        purpose: str,
        session_id: str,
        mock_ctx: dict[str, Any],
        max_tokens: int = 400,
        temperature: float = 0.5,
        timeout_s: float | None = None,
        strict: bool = False,
    ) -> T:
        """Call the model and validate its JSON. On any failure, return the mock's answer (or raise if `strict`)."""
        if self.provider == "mock":
            return self._mock(schema, purpose, mock_ctx)
        priority = role in PRIORITY_ROLES
        if not priority and role != "casegen" and self.calls[session_id] >= self.settings.llm_session_call_cap:
            self._emit(session_id, {"purpose": purpose, "role": role, "fallback": "budget"})
            return self._mock(schema, purpose, mock_ctx)
        self.calls[session_id] += 1
        await self.limiter.acquire(priority)
        t0 = time.perf_counter()
        model = self.model_for(role)
        thinking = self.thinking_for(role, model)
        try:
            timeout = timeout_s or self.timeout_for(role)
            text = await asyncio.wait_for(self._call(model, system, user, max_tokens, temperature, thinking, schema, session_id), timeout)
            try:
                result = schema.model_validate(extract_json(text))
            except (ValueError, ValidationError) as exc:
                repair = f"{user}\n\nYour previous reply was invalid ({str(exc)[:300]}). Return ONLY a valid JSON object in the required format."
                text = await asyncio.wait_for(self._call(model, system, repair, max_tokens, temperature, thinking, schema, session_id), timeout)
                result = schema.model_validate(extract_json(text))
            self._emit(session_id, {"purpose": purpose, "role": role, "model": model, "thinking": thinking or None, "ok": True,
                                    "latency_ms": int((time.perf_counter() - t0) * 1000)})
            return result
        except Exception as exc:  # noqa: BLE001 - any provider failure falls back to the mock
            logger.warning("LLM %s/%s failed (%s: %s); using deterministic fallback", purpose, model, type(exc).__name__, str(exc)[:160])
            self._emit(session_id, {"purpose": purpose, "role": role, "model": model, "thinking": thinking or None, "ok": False,
                                    "fallback": type(exc).__name__, "latency_ms": int((time.perf_counter() - t0) * 1000)})
            if strict:
                raise
            return self._mock(schema, purpose, mock_ctx)
        finally:
            await self.limiter.release()

    # ---- providers --------------------------------------------------------------------------
    async def _call(self, model: str, system: str, user: str, max_tokens: int, temperature: float, thinking: str,
                    schema: type[BaseModel], session_id: str) -> str:
        if self.provider == "gemini":
            text, usage = await self._call_gemini(model, system, user, max_tokens, temperature, thinking, schema)
        else:
            text, usage = await self._call_openai_compatible(model, system, user, max_tokens, temperature)
        self._count(session_id, usage)
        return text

    def _endpoint(self) -> str:
        base = self.settings.llm_base_url.strip().rstrip("/")
        if base:
            return f"{base}/chat/completions"
        return {
            "groq": "https://api.groq.com/openai/v1/chat/completions",
            "nvidia": "https://integrate.api.nvidia.com/v1/chat/completions",
        }.get(self.provider, "https://api.openai.com/v1/chat/completions")

    async def _call_openai_compatible(self, model: str, system: str, user: str, max_tokens: int,
                                      temperature: float) -> tuple[str, dict[str, int]]:
        if self._http is None:
            self._http = httpx.AsyncClient(timeout=max(30.0, self.settings.llm_casegen_timeout_s))
        candidates = [model]
        if self.provider == "groq":
            candidates += [m for m in ("openai/gpt-oss-120b", "llama-3.1-8b-instant") if m != model]
        last_error: Exception | None = None
        for cand in candidates:
            budget = max_tokens + (400 if "gpt-oss" in cand else 0)
            for attempt in range(3):
                payload: dict[str, Any] = {
                    "model": cand,
                    "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                    "response_format": {"type": "json_object"},
                    "temperature": temperature,
                    "max_tokens": budget,
                }
                if "gpt-oss" in cand:
                    payload["reasoning_effort"] = "low"
                res = await self._http.post(
                    self._endpoint(), headers={"Authorization": f"Bearer {self.settings.llm_api_key}"}, json=payload
                )
                if res.status_code < 400:
                    body = res.json()
                    usage = body.get("usage") or {}
                    return (body["choices"][0]["message"]["content"] or "").strip(), {
                        "input": usage.get("prompt_tokens", 0), "output": usage.get("completion_tokens", 0)}
                last_error = LLMProviderError(self.provider, cand, res.status_code, _error_detail(res))
                if res.status_code in (401, 403):
                    raise last_error  # a bad key will not get better with another model
                if res.status_code == 413 and budget > MIN_OUTPUT_TOKENS:
                    # Groq counts the requested output against the per-minute token limit; ask for less.
                    budget = max(MIN_OUTPUT_TOKENS, budget // 2)
                    continue
                wait = _retry_after(res)
                if res.status_code == 429 and attempt == 0 and wait is not None and wait <= MAX_RATE_LIMIT_WAIT_S:
                    await asyncio.sleep(wait)
                    continue
                break  # try the next model
            logger.warning("%s", last_error)
        raise last_error or RuntimeError("no model candidates")

    async def _call_gemini(self, model: str, system: str, user: str, max_tokens: int, temperature: float,
                           thinking: str, schema: type[BaseModel]) -> tuple[str, dict[str, int]]:
        from google import genai  # imported lazily so the mock path never needs the SDK
        from google.genai import types

        if self._gemini is None:
            self._gemini = genai.Client(api_key=self.settings.llm_api_key)
        config: dict[str, Any] = {"system_instruction": system, "response_mime_type": "application/json",
                                  "max_output_tokens": max_tokens}
        if model not in self._no_schema:
            config["response_json_schema"] = schema.model_json_schema()
        if thinking and model not in self._no_thinking:
            config["thinking_config"] = types.ThinkingConfig(thinking_level=types.ThinkingLevel[thinking.upper()])
            config["max_output_tokens"] = max(max_tokens, OUTPUT_FLOOR.get(thinking, 8192))
        if not sampling_ignored(model) and "thinking_config" not in config:
            config["temperature"] = temperature
        resp = None
        for _ in range(3):
            try:
                resp = await self._gemini.aio.models.generate_content(
                    model=model, contents=user, config=types.GenerateContentConfig(**config))
                break
            except Exception as exc:
                message = str(exc).lower()
                if "thinking_config" in config and "thinking" in message:
                    logger.warning("model %s rejected thinking_level=%s; retrying without it", model, thinking)
                    self._no_thinking.add(model)
                    config.pop("thinking_config")
                    config["max_output_tokens"] = max_tokens
                elif "response_json_schema" in config and "schema" in message:
                    logger.warning("model %s rejected the response schema; retrying with JSON mode only", model)
                    self._no_schema.add(model)
                    config.pop("response_json_schema")
                else:
                    raise
        if resp is None:
            raise RuntimeError(f"gemini call to {model} kept failing")
        meta = resp.usage_metadata
        usage = {
            "input": getattr(meta, "prompt_token_count", 0) or 0,
            "output": getattr(meta, "candidates_token_count", 0) or 0,
            "thoughts": getattr(meta, "thoughts_token_count", 0) or 0,
        } if meta else {}
        return (resp.text or "").strip(), usage

    async def aclose(self) -> None:
        if self._http is not None:
            await self._http.aclose()
            self._http = None
        client, self._gemini = self._gemini, None
        if client is not None:
            try:
                await client.aio.aclose()
            except Exception:  # older SDKs have no async close
                pass
