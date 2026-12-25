"""ConversationRelay WebSocket frames: tolerant inbound parsing and strict outbound encoders.

Twilio rejects outbound messages with unknown fields (error 64107) and closes the socket after
ten consecutive invalid messages, so every outbound frame is validated against the documented keys.
"""

from dataclasses import dataclass
import json
from typing import Any

ALLOWED_OUTBOUND: dict[str, set[str]] = {
    "text": {"type", "token", "last", "lang", "interruptible", "preemptible"},
    "config": {"type", "language", "session"},
    "play": {"type", "source", "loop", "preemptible", "interruptible"},
    "end": {"type", "handoffData"},
    "sendDigits": {"type", "digits"},
    "language": {"type", "ttsLanguage", "transcriptionLanguage", "hints"},
}


class FrameError(ValueError):
    """Raised when an outbound frame would be rejected by ConversationRelay."""


def validate_outbound(frame: dict[str, Any]) -> dict[str, Any]:
    ftype = frame.get("type")
    allowed = ALLOWED_OUTBOUND.get(str(ftype))
    if allowed is None:
        raise FrameError(f"unknown outbound frame type: {ftype!r}")
    unknown = set(frame) - allowed
    if unknown:
        raise FrameError(f"undocumented keys for {ftype!r} frame: {sorted(unknown)}")
    if ftype == "text" and frame.get("token") is None:
        raise FrameError("text frame token cannot be null")
    if ftype == "config" and not (frame.get("language") or frame.get("session")):
        raise FrameError("config frame needs language or session settings")
    return frame


def text_frame(
    token: str,
    *,
    last: bool = True,
    lang: str | None = None,
    interruptible: bool | None = None,
    preemptible: bool | None = None,
) -> dict[str, Any]:
    frame: dict[str, Any] = {"type": "text", "token": token, "last": last}
    if lang:
        frame["lang"] = lang
    if interruptible is not None:
        frame["interruptible"] = interruptible
    if preemptible is not None:
        frame["preemptible"] = preemptible
    return validate_outbound(frame)


def config_voice_frame(code: str, tts_provider: str, voice: str) -> dict[str, Any]:
    return validate_outbound(
        {"type": "config", "language": {"code": code, "ttsProvider": tts_provider, "voice": voice}}
    )


def play_frame(source: str, *, loop: int = 1, interruptible: bool = True, preemptible: bool = False) -> dict[str, Any]:
    return validate_outbound(
        {"type": "play", "source": source, "loop": loop, "interruptible": interruptible, "preemptible": preemptible}
    )


def end_frame(handoff: dict[str, Any] | None = None) -> dict[str, Any]:
    frame: dict[str, Any] = {"type": "end"}
    if handoff:
        frame["handoffData"] = json.dumps(handoff)
    return validate_outbound(frame)


@dataclass
class InboundFrame:
    type: str
    data: dict[str, Any]


def parse_inbound(raw: str) -> InboundFrame | None:
    """Parse a frame sent by ConversationRelay (or the browser simulator). Unknown types are kept."""
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("type"), str):
        return None
    return InboundFrame(type=data["type"], data=data)
