"""REST API (ARCHITECTURE.md §12.1)."""

from __future__ import annotations

import asyncio
from collections import defaultdict, deque
import time
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from api.auth import make_token, require_token
from case_engine.case_generator import new_seed
from case_engine.case_loader import case_summaries, list_case_ids, load_any_case
from case_engine.events import ChiefDtmf, ChiefSpeech
from case_engine.session_runtime import SessionRuntime
from case_engine.session_setup import create_session
from voice_core.twilio_client import TwilioService
from voice_core.voice_sdk_token import create_voice_sdk_token

router = APIRouter(prefix="/api")
_RATE_LOG: dict[str, deque[float]] = defaultdict(deque)
CREATE_LIMIT_PER_MIN = 20
GENERATE_LIMIT_PER_MIN = 6


class CreateSessionRequest(BaseModel):
    case_id: str = "vault_breach"
    chief_name: str = Field(default="", max_length=60)
    address: str = Field(default="Chief", max_length=24)
    seed: int | None = None
    variant_id: str | None = None
    sms_number: str = Field(default="", max_length=20)


# casegen disabled: single offline case only
# class GenerateRequest(BaseModel):
#     theme: str = Field(default="", max_length=200)
#     suspects: int = Field(default=4, ge=3, le=4)


class CallRequest(BaseModel):
    to_number: str = Field(min_length=6, max_length=20)


def _runtime(request: Request, sid: str) -> SessionRuntime:
    runtime = request.app.state.registry.get(sid)
    if runtime is None:
        raise HTTPException(status_code=404, detail="session not found")
    return runtime


def _rate_limit(request: Request, bucket: str, limit: int) -> None:
    ip = request.client.host if request.client else "unknown"
    now = time.monotonic()
    log = _RATE_LOG[f"{bucket}:{ip}"]
    while log and now - log[0] > 60:
        log.popleft()
    if len(log) >= limit:
        raise HTTPException(status_code=429, detail="too many requests, slow down")
    log.append(now)


@router.get("/health")
async def health(request: Request) -> dict[str, Any]:
    s = request.app.state.settings
    return {
        "ok": True,
        "twilio_configured": s.twilio_configured,
        "voice_sdk_configured": s.voice_sdk_configured,
        "public_url_ready": s.public_url_ready,
        "live_ready": s.voice_sdk_configured and s.public_url_ready,
        "voice_strategy": s.voice_strategy,
        "llm": request.app.state.gateway.describe(),
        "phone_number": s.twilio_phone_number if s.twilio_configured else "",
        "cases": list_case_ids(s.cases_dir),
    }


@router.get("/cases")
async def cases(request: Request) -> dict[str, Any]:
    s = request.app.state.settings
    # casegen disabled: generated cases are no longer listed
    # generated = [{"id": r["id"], "title": r["title"], "tagline": r["tagline"], "source": r["source"], "theme": r["theme"],
    #               "created_at": r["created_at"], "fallback": (r.get("meta") or {}).get("fallback")}
    #              for r in request.app.state.repo.case_files(limit=12)]
    return {"classic": case_summaries(s.cases_dir), "generated": []}


# casegen disabled: single offline story mode
# @router.post("/cases/generate")
# async def generate_case(request: Request, body: GenerateRequest) -> dict[str, Any]:
#     _rate_limit(request, "generate", GENERATE_LIMIT_PER_MIN)
#     job = request.app.state.jobs.start(body.theme, body.suspects)
#     return job.view()
#
#
# @router.get("/cases/jobs/{job_id}")
# async def generation_status(request: Request, job_id: str) -> dict[str, Any]:
#     job = request.app.state.jobs.get(job_id)
#     if job is None:
#         raise HTTPException(status_code=404, detail="job not found")
#     return job.view()


@router.post("/sessions")
async def create(request: Request, body: CreateSessionRequest) -> dict[str, Any]:
    _rate_limit(request, "sessions", CREATE_LIMIT_PER_MIN)
    s = request.app.state.settings
    repo = request.app.state.repo
    seed = body.seed if body.seed is not None else new_seed()
    try:
        case = load_any_case(body.case_id, repo, body.variant_id, seed=seed, randomize=s.game_randomize_code, directory=s.cases_dir)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    session = create_session(repo, case, request.app.state.clock, chief_name=body.chief_name, address=body.address, seed=seed,
                             sms_number=body.sms_number)
    runtime = request.app.state.registry.get(session["id"])
    return {"session_id": session["id"], "join_code": session["join_code"], "ui_token": make_token(session["id"], s.session_token_secret),
            "snapshot": runtime.snapshot()}


@router.get("/sessions/{sid}/snapshot")
async def snapshot(request: Request, sid: str) -> dict[str, Any]:
    require_token(request, sid)
    return _runtime(request, sid).snapshot()


@router.post("/sessions/{sid}/commands")
async def command(request: Request, sid: str, payload: dict[str, Any]) -> dict[str, Any]:
    require_token(request, sid)
    runtime = _runtime(request, sid)
    ctype = payload.get("type")
    if ctype == "say":
        runtime.post(ChiefSpeech(str(payload.get("text", ""))[:500]))
        return {"accepted": True}
    if ctype == "dtmf":
        runtime.post(ChiefDtmf(str(payload.get("digit", ""))[:1]))
        return {"accepted": True}
    try:
        return await runtime.submit(payload)
    except KeyError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/sessions/{sid}/call")
async def call_me(request: Request, sid: str, body: CallRequest) -> dict[str, Any]:
    require_token(request, sid)
    _runtime(request, sid)
    service = TwilioService(request.app.state.settings)
    request.app.state.repo.update_session(sid, sms_number=body.to_number)
    try:
        return await asyncio.to_thread(service.place_outbound_call, body.to_number, sid)
    except Exception as exc:  # noqa: BLE001 - surface Twilio errors to the lobby
        raise HTTPException(status_code=502, detail=f"call failed: {exc}") from exc


@router.get("/sessions/{sid}/directors-cut")
async def directors_cut(request: Request, sid: str) -> dict[str, Any]:
    require_token(request, sid)
    runtime = _runtime(request, sid)
    repo = request.app.state.repo
    session = repo.get_session(sid) or {}
    if session.get("phase") != "ended" and request.app.state.settings.app_env != "dev":
        raise HTTPException(status_code=403, detail="the Director's Cut unlocks when the case is closed")

    def build() -> dict[str, Any]:
        ctx = runtime.ctx
        proj = runtime.show.projection
        threads = {c["id"]: c["thread_id"] for c in repo.conversations(sid)}
        scenes = []
        for conv in repo.conversations(sid):
            scenes.append({**proj.scene_view(conv), "lines": [
                {**proj.line_view(u, threads.get(u["conversation_id"], "")), "segments": u["segments"], "meta": u.get("meta")}
                for u in repo.utterances(conv["id"])]})
        return {
            "session_id": sid,
            "phase": session.get("phase"),
            "culprit_id": ctx.case.culprit,
            "culprit_name": ctx.name(ctx.case.culprit),
            "pillars": runtime.show.rules.pillars(),
            "timeline_truth": ctx.case.variant.timeline_truth,
            "outcome": session.get("outcome"),
            "scenes": scenes,
            "tasks": [{"id": t["id"], "officer_id": t["officer_id"], "source": t["source"], "type": t["type"], "status": t["status"],
                       "instruction": t.get("instruction_text"), "spec": t.get("spec"), "result": t.get("result"), "error": t.get("error")}
                      for t in repo.tasks(sid)],
            "guesses": repo.guesses(sid),
            "llm_calls": [e["payload"] for e in repo.events(sid, visibility="debug") if e["type"] == "llm.call"][-300:],
            "llm_usage": ctx.gateway.usage_for(sid),
        }

    return await asyncio.to_thread(build)


@router.get("/twilio/token")
async def twilio_token(request: Request, sid: str) -> dict[str, Any]:
    require_token(request, sid)
    return create_voice_sdk_token(f"chief-{sid}", request.app.state.settings)
