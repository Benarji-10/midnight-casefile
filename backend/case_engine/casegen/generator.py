"""LLM case generation (ARCHITECTURE.md §6): blueprint -> compile -> validate -> headless solve -> store.

A failed attempt is repaired once by sending the errors back to the model; if that fails too, the offline sample
blueprint is used instead, so "New case" always produces a playable case.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import json
import logging
from pathlib import Path
import secrets
import time
from typing import Any, Callable

from case_engine.case_loader import read_squad
from case_engine.casegen.blueprint import Blueprint
from case_engine.casegen.compiler import CompileError, compile_blueprint
from case_engine.casegen.simulate import simulate_case
from case_engine.llm.gateway import LLMGateway
from case_engine.llm.prompts import render
from case_engine.models import CaseFile
from persistence.repo import Repo, now_iso
from settings import Settings

logger = logging.getLogger(__name__)
SAMPLES_DIR = Path(__file__).resolve().parent / "samples"


def new_case_id() -> str:
    return f"gen-{secrets.token_hex(3)}"


def sample_blueprint(seed: int = 0) -> Blueprint:
    samples = sorted(SAMPLES_DIR.glob("*.json"))
    return Blueprint.model_validate(json.loads(samples[seed % len(samples)].read_text(encoding="utf-8")))


@dataclass
class GenerationResult:
    case: CaseFile
    meta: dict[str, Any] = field(default_factory=dict)


def blueprint_format_hint() -> str:
    """The exact JSON shape of a blueprint, for providers that cannot enforce a schema (Groq, OpenAI-compatible).

    Gemini receives the real JSON Schema; JSON mode elsewhere only guarantees valid JSON, so without this the model
    invents its own field names and the blueprint never validates.
    """
    person = {"key": "S1", "name": "...", "role": "...", "gender": "female or male", "bio": "two sentences",
              "public": "one line everyone knows", "speech_style": "...", "temperament": "calm|nervous|proud|hostile|friendly",
              "greeting": "first line in their voice", "deflection": "what they say when they will not answer"}
    example = {
        "title": "...", "tagline": "one sentence", "location": "...", "date": "...", "crime_time": "HH:MM", "crime": "one sentence",
        "briefing": "two or three sentences Aryan says to the Chief", "culprit": "S2", "motive": "...", "method": "...",
        "guilt": "exactly what the culprit did",
        "suspects": [person], "experts": [{**person, "key": "X1"}],
        "clues": [{"key": "K1", "kind": "evidence|fact", "title": "at most 8 words", "text": "one full sentence naming the people",
                   "holder": "S1|X1|briefing|tip", "access": "free|guarded|secret", "spoken": "how the holder says it",
                   "topics": ["lowercase", "keywords"], "time": "HH:MM or null",
                   "category": "timeline|means|motive|opportunity|identity|alibi|access|misc",
                   "pillar": "presence|means|motive|identity or null", "importance": 2}],
        "lies": [{"key": "L1", "speaker": "S1", "claim": "third person", "spoken": "the lie in their words",
                  "topics": ["lowercase", "keywords"], "hides": ["K3"], "broken_by": ["K5"], "reveals": ["K3"]}],
        "confession": ["two to four spoken lines"], "timeline": [{"time": "HH:MM", "text": "what really happened"}],
        "tip": "K9", "tip_sms": "the anonymous text message",
    }
    return ("\n\nOUTPUT FORMAT. Return one JSON object with exactly these field names (arrays hold many items; the example shows "
            "one each; use the allowed values separated by | as written):\n" + json.dumps(example, ensure_ascii=False))


class CaseGenerator:
    def __init__(self, settings: Settings, gateway: LLMGateway, repo: Repo) -> None:
        self.settings = settings
        self.gateway = gateway
        self.repo = repo

    async def _blueprint(self, theme: str, suspects: int, feedback: str = "") -> Blueprint:
        user = render("case_blueprint_user", theme=theme or "Surprise me: any setting in India", suspects=suspects)
        if feedback:
            user += f"\n\nYour previous blueprint could not be used:\n{feedback}\nFix every problem and return the complete blueprint again."
        gemini = self.gateway.provider == "gemini"
        system = render("case_blueprint_system", suspects=suspects) + ("" if gemini else blueprint_format_hint())
        return await self.gateway.json(
            role="casegen", schema=Blueprint, system=system, user=user,
            purpose="case_blueprint", session_id="casegen", mock_ctx={"seed": secrets.randbelow(1000)},
            max_tokens=32768 if gemini else self.settings.llm_casegen_max_tokens, temperature=0.9, strict=True,
        )

    async def _check(self, case: CaseFile) -> tuple[bool, dict[str, Any]]:
        if not self.settings.casegen_simulate:
            return True, {"simulated": False}
        result = await simulate_case(case, read_squad(self.settings.cases_dir), self.settings)
        return result["solved"], {"simulated": True, **result}

    async def generate(self, theme: str, suspects: int, progress: Callable[[str], None]) -> GenerationResult:
        suspects = 4 if suspects >= 4 else 3
        squad = read_squad(self.settings.cases_dir)
        provider = self.gateway.provider
        t0 = time.perf_counter()
        attempts: list[str] = []
        feedback = ""
        for attempt in (1, 2):
            if provider == "mock":
                break
            progress("Writing the case file" if attempt == 1 else "Fixing the case file")
            case_id = new_case_id()
            try:
                bp = await self._blueprint(theme, suspects, feedback)
                case = compile_blueprint(bp, squad, case_id, theme)
                progress("Test-running the investigation")
                ok, sim = await self._check(case)
                if ok:
                    return GenerationResult(case, {"provider": provider, "model": self.gateway.model_for("casegen"), "attempts": attempt,
                                                   "fallback": None, "seconds": round(time.perf_counter() - t0, 1), **sim})
                feedback = (f"A test investigation could not prove the case (it established {sim.get('established')} of "
                            f"{sim.get('required')} pillars). Make sure every pillar clue is held by someone other than the culprit "
                            "and that every lie is broken by a clue that names the liar.")
                attempts.append("unsolvable")
            except CompileError as exc:
                feedback = "\n".join(f"- {e}" for e in exc.errors[:12])
                attempts.append("invalid: " + "; ".join(exc.errors[:3]))
            except Exception as exc:  # noqa: BLE001 - any failure falls through to the offline sample
                logger.exception("case generation attempt %s failed", attempt)
                attempts.append(f"{type(exc).__name__}: {' '.join(str(exc).split())[:220]}")
                feedback = ""
        progress("Opening an offline case file")
        case_id = new_case_id()
        bp = sample_blueprint(secrets.randbelow(1000))
        case = compile_blueprint(bp, squad, case_id, theme)
        ok, sim = await self._check(case)
        reason = "No LLM_API_KEY is set, so the offline case writer is used." if provider == "mock" else " | ".join(attempts)[:500]
        return GenerationResult(case, {"provider": provider, "model": None if provider == "mock" else self.gateway.model_for("casegen"),
                                       "attempts": len(attempts), "fallback": "sample", "errors": attempts, "reason": reason,
                                       "seconds": round(time.perf_counter() - t0, 1), **sim})

    def store(self, result: GenerationResult) -> None:
        case = result.case
        self.repo.save_case_file(case.id, case.title, case.tagline, "generated", case.theme, case.model_dump(), result.meta)


@dataclass
class Job:
    id: str
    theme: str
    suspects: int
    status: str = "running"
    stage: str = "Queued"
    case_id: str | None = None
    title: str | None = None
    tagline: str | None = None
    fallback: str | None = None
    reason: str | None = None
    error: str | None = None
    created_at: str = field(default_factory=now_iso)

    def view(self) -> dict[str, Any]:
        return {"job_id": self.id, "status": self.status, "stage": self.stage, "case_id": self.case_id, "title": self.title,
                "tagline": self.tagline, "fallback": self.fallback, "reason": self.reason, "error": self.error, "theme": self.theme}


class CaseJobs:
    """In-memory registry of generation jobs (the browser polls them)."""

    def __init__(self, generator: CaseGenerator, max_parallel: int = 2) -> None:
        self.generator = generator
        self.jobs: dict[str, Job] = {}
        self._sem = asyncio.Semaphore(max_parallel)
        self._tasks: set[asyncio.Task] = set()

    def start(self, theme: str, suspects: int) -> Job:
        job = Job(id=f"J-{secrets.token_hex(4)}", theme=theme.strip()[:200], suspects=suspects)
        self.jobs[job.id] = job
        task = asyncio.create_task(self._run(job), name=f"casegen-{job.id}")
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return job

    def get(self, job_id: str) -> Job | None:
        return self.jobs.get(job_id)

    async def _run(self, job: Job) -> None:
        def progress(stage: str) -> None:
            job.stage = stage

        async with self._sem:
            try:
                result = await self.generator.generate(job.theme, job.suspects, progress)
                self.generator.store(result)
                job.case_id, job.title, job.tagline = result.case.id, result.case.title, result.case.tagline
                job.fallback = result.meta.get("fallback")
                job.reason = result.meta.get("reason") if job.fallback else None
                job.stage, job.status = "Case file ready", "done"
            except Exception as exc:  # noqa: BLE001 - surfaced to the lobby
                logger.exception("case generation job %s failed", job.id)
                job.status, job.error, job.stage = "failed", f"{type(exc).__name__}: {exc}"[:200], "Failed"

    async def shutdown(self) -> None:
        for task in list(self._tasks):
            task.cancel()
        for task in list(self._tasks):
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass
