"""ConversationRelay WebSocket send helpers (strict for Twilio, permissive for the browser simulator)."""

import json
from typing import Any

from fastapi import WebSocket

from voice_core.relay_protocol import config_voice_frame, end_frame, play_frame, text_frame, validate_outbound


async def send_frame(websocket: WebSocket, frame: dict[str, Any], *, strict: bool = True) -> None:
    if strict:
        validate_outbound(frame)
    await websocket.send_text(json.dumps(frame))


async def send_relay_text(
    websocket: WebSocket,
    token: str,
    last: bool = True,
    lang: str | None = None,
    interruptible: bool | None = None,
    preemptible: bool | None = None,
) -> None:
    await send_frame(websocket, text_frame(token, last=last, lang=lang, interruptible=interruptible, preemptible=preemptible))


async def send_relay_config(websocket: WebSocket, code: str, tts_provider: str, voice: str) -> None:
    await send_frame(websocket, config_voice_frame(code, tts_provider, voice))


async def send_relay_play(websocket: WebSocket, source: str, loop: int = 1) -> None:
    await send_frame(websocket, play_frame(source, loop=loop))


async def send_relay_end(websocket: WebSocket, handoff_data: dict[str, Any] | None = None) -> None:
    await send_frame(websocket, end_frame(handoff_data))
