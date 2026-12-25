"""Voice spike (ARCHITECTURE.md §16 step 11, §17): a standalone ConversationRelay test bench for a real Twilio call.

Run from backend/:      uv run python scripts/voice_spike.py          (listens on :8001)
Expose it publicly:     ngrok http 8001   ->  set PUBLIC_BASE_URL=https://<host> in backend/.env
Twilio console:         Phone number -> Voice -> "A call comes in" -> Webhook POST https://<host>/spike/voice
Then call the number. Meera's voice greets you. Press:

  1  config switch: a reply in Meera's voice, `config` to Kabir's voice, a reply, then a reply with lang="en-GB"
  2  back-to-back: two replies queued at once in different voices (does the second wait for the first?)
  3  long reply (~80 words): barge in half way to see what happens to the queued tail and calibrate WORDS_PER_S
  #  end the call with an `end` frame
Anything you say is echoed back, so name recognition with `hints` can be checked (set STT_LANGUAGE to compare).

Every inbound frame is printed and appended to scripts/spike_frames.jsonl with a monotonic timestamp; outbound
frames are logged too. Copy the findings into docs/spike-notes.md.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

import uvicorn  # noqa: E402
from fastapi import FastAPI, WebSocket, WebSocketDisconnect  # noqa: E402
from fastapi.responses import Response  # noqa: E402
from twilio.request_validator import RequestValidator  # noqa: E402

from settings import get_settings  # noqa: E402
from voice_core.relay_protocol import config_voice_frame, end_frame, parse_inbound, text_frame  # noqa: E402
from voice_core.twiml import LanguageSlot, RelayTwiml, build_relay_twiml  # noqa: E402

DEFAULT_SLOT_VOICES = {
    "en-US": "UgBBYS2sOqTuMpoF3BR0",
    "en-GB": "Fahco4VZzobUeiPqni1S",
    "en-AU": "9Ft9sm9dzvprPILZmLJl",
    "en-IN": "mCQMfsqGDT6IDkEKR20a",
}
LOG_PATH = Path(__file__).resolve().parent / "spike_frames.jsonl"
LONG_REPLY = (
    "This is a long reply for timing. Count along with me. Twilio sends this text to the speech engine, and the "
    "speech engine reads it out loud at its own pace. Interrupt me somewhere in the middle of this paragraph, and "
    "watch the log for the interrupt frame and the spoken prefix it reports. If you stay quiet instead, note how "
    "long the whole paragraph takes, because eighty words divided by those seconds gives the real speaking rate."
)

settings = get_settings()
app = FastAPI(title="Midnight Casefile voice spike")
T0 = time.monotonic()


def squad_voice(char_id: str) -> tuple[str, str]:
    """(voice, lang_slot) for a squad member, falling back to Twilio's documented defaults for placeholders."""
    data = json.loads((BACKEND / "cases" / "squad.json").read_text(encoding="utf-8"))
    char = next(c for c in data["characters"] if c["id"] == char_id)
    slot = char["voice"]["lang_slot"]
    voice = char["voice"].get("elevenlabs") or ""
    return (DEFAULT_SLOT_VOICES[slot] if not voice or "SET_VOICE_ID" in voice else voice), slot


MEERA_VOICE, MEERA_SLOT = squad_voice("meera")
KABIR_VOICE, _ = squad_voice("kabir")
ALT_VOICE = KABIR_VOICE if KABIR_VOICE != MEERA_VOICE else DEFAULT_SLOT_VOICES["en-US"]


def log(direction: str, frame: dict[str, Any], **extra: Any) -> None:
    entry = {"t": round(time.monotonic() - T0, 3), "dir": direction, "frame": frame, **extra}
    print(json.dumps(entry, ensure_ascii=False), flush=True)
    with LOG_PATH.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")


def public_wss(path: str) -> str:
    base = settings.public_base_url.strip().rstrip("/")
    return base.replace("https://", "wss://", 1).replace("http://", "ws://", 1) + path


@app.post("/spike/voice")
async def spike_voice() -> Response:
    twiml = build_relay_twiml(RelayTwiml(
        ws_url=public_wss("/spike/relay"),
        welcome_greeting="Voice spike. This is Meera. Press one, two or three to run a test, or say a name.",
        session_id="voice-spike",
        voice=MEERA_VOICE,
        tts_provider=settings.tts_provider,
        tts_language=settings.tts_language,
        transcription_language=settings.stt_language,
        hints=["Meera", "Kabir", "Vikram", "Nisha", "Rahul", "Tara", "Joseph", "Helix", "Zentrix", "Server Bay"],
        events="speaker-events tokens-played",
        languages=[LanguageSlot(code=code, tts_provider=settings.tts_provider, voice=DEFAULT_SLOT_VOICES[code])
                   for code in ("en-US", "en-GB", "en-IN")],
    ))
    log("twiml", {"xml": twiml})
    return Response(content=twiml, media_type="application/xml")


def signature_report(ws: WebSocket) -> dict[str, Any]:
    """Which URL form does Twilio sign for the WebSocket handshake? (open question in ARCHITECTURE.md §9.2)"""
    signature = ws.headers.get("x-twilio-signature", "")
    if not signature or not settings.twilio_auth_token:
        return {"signature_present": bool(signature), "checked": False}
    validator = RequestValidator(settings.twilio_auth_token)
    path_q = ws.url.path + (f"?{ws.url.query}" if ws.url.query else "")
    base = settings.public_base_url.strip().rstrip("/")
    candidates = {
        "wss_public": public_wss(path_q),
        "https_public": f"{base}{path_q}",
        "raw_internal": str(ws.url),
    }
    return {"signature_present": True, "matches": {k: validator.validate(u, {}, signature) for k, u in candidates.items()}}


@app.websocket("/spike/relay")
async def spike_relay(ws: WebSocket) -> None:
    await ws.accept()
    log("handshake", {"headers": {k: v for k, v in ws.headers.items() if k.lower() != "authorization"}}, **signature_report(ws))

    async def send(frame: dict[str, Any]) -> None:
        log("out", frame)
        await ws.send_text(json.dumps(frame))

    async def run_test(digit: str) -> None:
        if digit == "1":
            await send(config_voice_frame(settings.tts_language, settings.tts_provider, MEERA_VOICE))
            await send(text_frame("Test one. Meera speaking, before the switch."))
            await send(config_voice_frame(settings.tts_language, settings.tts_provider, ALT_VOICE))
            await send(text_frame("Kabir here, after a config switch. Did my voice change cleanly?"))
            await send(text_frame("And this reply uses the British language slot.", lang="en-GB"))
        elif digit == "2":
            await send(config_voice_frame(settings.tts_language, settings.tts_provider, MEERA_VOICE))
            await send(text_frame("Test two. First reply, queued together with the next one."))
            await send(config_voice_frame(settings.tts_language, settings.tts_provider, ALT_VOICE))
            await send(text_frame("Second reply. Did I wait for the first one to finish?"))
        elif digit == "3":
            await send(config_voice_frame(settings.tts_language, settings.tts_provider, MEERA_VOICE))
            await send(text_frame(LONG_REPLY, interruptible=True))
            await send(text_frame("This is the queued tail after the long reply. Did you hear it after barging in?"))
        elif digit == "#":
            await send(text_frame("Ending the spike. Goodbye."))
            await send(end_frame({"reason": "spike-complete"}))

    try:
        while True:
            raw = await ws.receive_text()
            frame = parse_inbound(raw)
            if frame is None:
                log("in-unparsed", {"raw": raw})
                continue
            log("in", frame.data)
            if frame.type == "dtmf":
                await run_test(str(frame.data.get("digit", "")))
            elif frame.type == "prompt" and frame.data.get("last"):
                heard = frame.data.get("voicePrompt", "")
                await send(text_frame(f"I heard: {heard}" if heard else "I heard nothing."))
    except WebSocketDisconnect:
        log("disconnect", {})


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8001)
