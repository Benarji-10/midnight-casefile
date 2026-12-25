"""TwiML webhooks (ARCHITECTURE.md §9.1). All are signature-validated when enabled."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response

from case_engine.models import LoadedCase
from case_engine.templates import spoken
from case_engine.voice_router import VoiceRouter
from voice_core.security import verify_twilio_signature
from voice_core.twiml import RelayTwiml, build_gather_twiml, build_hangup_twiml, build_relay_twiml, build_say_hangup_twiml

router = APIRouter(prefix="/twiml", dependencies=[Depends(verify_twilio_signature)])
XML = "application/xml"


def hints_for(case: LoadedCase) -> list[str]:
    """Speech-recognition hints: everyone's names plus the case's multi-word topics."""
    hints: list[str] = []
    for c in case.characters.values():
        if c.kind != "control":
            hints += [c.first_name, c.name.split()[-1]]
    hints += [t for t in case.topic_vocabulary if " " in t][:25]
    hints += ["status", "wrap it up", "patch me into", "my money's on"]
    seen: list[str] = []
    for h in hints:
        h = h.strip()
        if h and h not in seen:
            seen.append(h)
    return seen[:60]


def relay_response(request: Request, sid: str) -> Response:
    registry = request.app.state.registry
    runtime = registry.get(sid)
    if runtime is None:
        return Response(build_say_hangup_twiml("That case file could not be found. Goodbye."), media_type=XML)
    settings = request.app.state.settings
    case = runtime.ctx.case
    router_ = VoiceRouter(case, settings, "twilio")
    public = settings.public_base_url.rstrip("/")
    ws_base = public.replace("https://", "wss://", 1).replace("http://", "ws://", 1)
    cfg = RelayTwiml(
        ws_url=f"{ws_base}/ws/relay/{sid}",
        welcome_greeting=spoken(runtime.show.greeting_text()),
        session_id=sid,
        voice=router_.twiml_voice(),
        tts_provider=settings.tts_provider,
        tts_language=router_.twiml_tts_language(),
        transcription_language=settings.stt_language,
        hints=hints_for(case),
        languages=router_.twiml_languages(),
        action_url=f"{public}/twiml/relay-ended?sid={sid}",
    )
    return Response(build_relay_twiml(cfg), media_type=XML)


@router.post("/browser")
async def browser(request: Request) -> Response:
    form = await request.form()
    sid = str(form.get("sessionId") or "").strip()
    if not sid:
        return Response(build_say_hangup_twiml("No case was selected. Start from the command desk and try again."), media_type=XML)
    return relay_response(request, sid)


@router.post("/inbound")
async def inbound(request: Request) -> Response:
    return Response(build_gather_twiml("/twiml/inbound/join?attempt=1", "Midnight Casefile, command line. Enter your four digit case code."),
                    media_type=XML)


@router.post("/inbound/join")
async def inbound_join(request: Request, attempt: int = 1) -> Response:
    form = await request.form()
    code = str(form.get("Digits") or "").strip()
    session = request.app.state.repo.session_by_join_code(code) if code else None
    if session:
        return relay_response(request, session["id"])
    if attempt >= 3:
        return Response(build_say_hangup_twiml("That code didn't match any open case. Goodbye."), media_type=XML)
    return Response(build_gather_twiml(f"/twiml/inbound/join?attempt={attempt + 1}", "That code didn't match. Enter your four digit case code."),
                    media_type=XML)


@router.post("/session/{sid}")
async def outbound(request: Request, sid: str) -> Response:
    return relay_response(request, sid)


@router.post("/relay-ended")
async def relay_ended(request: Request) -> Response:
    form = await request.form()
    sid = str(request.query_params.get("sid", ""))
    repo = request.app.state.repo
    if repo.get_session(sid):
        repo.add_event(sid, "relay.ended", "debug", {"handoff": str(form.get("HandoffData") or "")})
    return Response(build_hangup_twiml(), media_type=XML)
