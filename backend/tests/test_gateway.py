"""LLM gateway: Gemini request shape (thinking level, JSON schema, no sampling), fallbacks, strict mode, usage."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from case_engine.llm.gateway import LLMGateway, clamp_thinking
from case_engine.llm.schemas import OfficerTurn
from settings import Settings


class FakeModels:
    def __init__(self, responses: list[Any]) -> None:
        self.responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    async def generate_content(self, *, model: str, contents: str, config: Any) -> Any:
        self.calls.append({"model": model, "contents": contents, "config": config})
        out = self.responses.pop(0)
        if isinstance(out, Exception):
            raise out
        return out


class FakeGemini:
    def __init__(self, responses: list[Any]) -> None:
        self.models = FakeModels(responses)
        self.aio = SimpleNamespace(models=self.models, aclose=self._close)

    async def _close(self) -> None:
        return None


def reply(text: str) -> Any:
    return SimpleNamespace(text=text, usage_metadata=SimpleNamespace(prompt_token_count=120, candidates_token_count=30,
                                                                     thoughts_token_count=900))


GOOD = '{"utterance": "Where were you at two?", "tactic": "neutral", "topics": ["where"], "referenced_items": []}'


def gemini(**overrides: Any) -> LLMGateway:
    settings = Settings(_env_file=None, offline_mode=False, llm_provider="gemini", llm_api_key="test-key", **overrides)
    return LLMGateway(settings)


async def call(gw: LLMGateway, **kw: Any) -> OfficerTurn:
    return await gw.json(role=kw.pop("role", "dialogue"), schema=OfficerTurn, system="sys", user="usr", purpose="officer_turn",
                         session_id="S-1", mock_ctx={"target_first": "Tara", "history": []}, **kw)


async def test_gemini_request_uses_thinking_level_json_schema_and_no_sampling() -> None:
    gw = gemini()
    fake = FakeGemini([reply(GOOD)])
    gw._gemini = fake
    result = await call(gw, max_tokens=240)
    assert result.utterance == "Where were you at two?"
    sent = fake.models.calls[0]
    config = sent["config"]
    assert sent["model"] == "gemini-4-hydrogen"
    assert config.thinking_config.thinking_level.value == "HIGH"
    assert config.response_mime_type == "application/json"
    assert config.response_json_schema == OfficerTurn.model_json_schema()
    assert config.temperature is None and config.max_output_tokens >= 16384
    assert gw.usage_for("S-1") == {"calls": 1, "input": 120, "output": 30, "thoughts": 900}


def test_thinking_levels_and_model_defaults() -> None:
    assert clamp_thinking("gemini-4-hydrogen", "minimal") == "low"
    assert clamp_thinking("gemini-helium", "minimal") == "minimal"
    gw = gemini(llm_thinking_level="minimal", llm_thinking_casegen="high")
    assert gw.thinking_for("dialogue", gw.model_for("dialogue")) == "low"
    assert gw.thinking_for("casegen", gw.model_for("casegen")) == "high"
    helium = gemini(llm_model="gemini-helium", llm_thinking_level="minimal")
    assert helium.model_for("router") == "gemini-helium" and helium.thinking_for("router", "gemini-helium") == "minimal"
    split = gemini(llm_model_casegen="gemini-4-neon")
    assert split.model_for("casegen") == "gemini-4-neon" and split.model_for("dialogue") == "gemini-4-hydrogen"
    groq = LLMGateway(Settings(_env_file=None, offline_mode=False, llm_provider="groq", llm_api_key="k"))
    assert groq.model_for("router") == "llama-3.1-8b-instant" and groq.thinking_for("dialogue", "x") == ""
    assert LLMGateway(Settings(_env_file=None, llm_provider="gemini", llm_api_key="")).provider == "mock"


async def test_rejected_thinking_level_is_retried_without_it() -> None:
    gw = gemini()
    fake = FakeGemini([RuntimeError("400 INVALID_ARGUMENT: thinking_level is not supported for this model"), reply(GOOD)])
    gw._gemini = fake
    assert (await call(gw)).utterance.startswith("Where")
    assert fake.models.calls[1]["config"].thinking_config is None
    assert "gemini-4-hydrogen" in gw._no_thinking


async def test_failures_fall_back_to_the_mock_unless_strict() -> None:
    gw = gemini()
    gw._gemini = FakeGemini([RuntimeError("503 unavailable"), RuntimeError("503 unavailable")])
    fallback = await call(gw)
    assert "Tara" in fallback.utterance
    with pytest.raises(RuntimeError):
        await call(gw, strict=True)


async def test_invalid_json_gets_one_repair_attempt() -> None:
    gw = gemini()
    fake = FakeGemini([reply("not json at all"), reply(GOOD)])
    gw._gemini = fake
    assert (await call(gw)).utterance.startswith("Where")
    assert "previous reply was invalid" in fake.models.calls[1]["contents"]
