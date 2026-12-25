"""WebSockets: Twilio ConversationRelay, the browser simulator and the UI projection stream (ARCHITECTURE.md §12.2)."""

from __future__ import annotations

import json
import logging
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from api.auth import check_token
from case_engine.events import ChiefDtmf, ChiefSpeech, Interrupt, RelayError, RelayInfo, Setup
from case_engine.session_runtime import SessionRuntime
from voice_core.relay_protocol import InboundFrame, parse_inbound, validate_outbound
from voice_core.security import verify_twilio_ws_signature

logger = logging.getLogger(__name__)
router = APIRouter()


class TwilioTransport:
    kind = "twilio"

    def __init__(self, ws: WebSocket) -> None:
        self.ws = ws

    async def send(self, frame: dict[str, Any]) -> None:
        await self.ws.send_text(json.dumps(validate_outbound(frame)))

    async def close(self) -> None:
        await self.ws.close()


class SimTransport:
    kind = "sim"

    def __init__(self, ws: WebSocket) -> None:
        self.ws = ws

    async def send(self, frame: dict[str, Any]) -> None:
        await self.ws.send_text(json.dumps(frame))

    async def close(self) -> None:
        await self.ws.close()


def route_inbound(runtime: SessionRuntime, frame: InboundFrame, kind: str) -> None:
    d = frame.data
    if frame.type == "setup":
        runtime.post(Setup(kind, call_sid=str(d.get("callSid") or ""), caller=str(d.get("from") or ""),
                           reconnect=d.get("connectionType") == "reconnect",
                           acks=kind == "sim" and bool(d.get("playbackAcks"))))
    elif frame.type == "played" and kind == "sim":
        # Handled outside the inbox: the Show's loop may be busy, and a late ack would stall the next line.
        runtime.show.on_played(str(d.get("item_id") or ""), str(d.get("state") or ""))
    elif frame.type == "prompt":
        text = str(d.get("voicePrompt") or "").strip()
        if text and d.get("last", True):
            runtime.post(ChiefSpeech(text))
    elif frame.type == "dtmf":
        digit = str(d.get("digit") or "")
        if digit:
            runtime.post(ChiefDtmf(digit))
    elif frame.type == "interrupt":
        runtime.post(Interrupt(d.get("utteranceUntilInterrupt"), d.get("durationUntilInterruptMs")))
    elif frame.type == "info":
        runtime.post(RelayInfo(str(d.get("name") or ""), d.get("value")))
    elif frame.type == "error":
        runtime.post(RelayError(str(d.get("description") or "")))


async def _pump(websocket: WebSocket, runtime: SessionRuntime, transport: Any) -> None:
    runtime.attach(transport)
    try:
        while True:
            raw = await websocket.receive_text()
            frame = parse_inbound(raw)
            if frame is not None:
                route_inbound(runtime, frame, transport.kind)
    except WebSocketDisconnect:
        pass
    finally:
        runtime.detach(transport)


@router.websocket("/ws/relay/{sid}")
async def relay_socket(websocket: WebSocket, sid: str) -> None:
    if not verify_twilio_ws_signature(websocket):
        logger.warning("rejected ConversationRelay socket for %s: bad signature", sid)
        await websocket.close(code=1008)
        return
    runtime = websocket.app.state.registry.get(sid)
    if runtime is None:
        await websocket.close(code=1008)
        return
    await websocket.accept()
    await _pump(websocket, runtime, TwilioTransport(websocket))


@router.websocket("/ws/sim/{sid}")
async def sim_socket(websocket: WebSocket, sid: str) -> None:
    secret = websocket.app.state.settings.session_token_secret
    runtime = websocket.app.state.registry.get(sid)
    if runtime is None or not check_token(sid, websocket.query_params.get("token"), secret):
        await websocket.close(code=1008)
        return
    await websocket.accept()
    await _pump(websocket, runtime, SimTransport(websocket))


@router.websocket("/ws/ui/{sid}")
async def ui_socket(websocket: WebSocket, sid: str) -> None:
    secret = websocket.app.state.settings.session_token_secret
    runtime = websocket.app.state.registry.get(sid)
    if runtime is None or not check_token(sid, websocket.query_params.get("token"), secret):
        await websocket.close(code=1008)
        return
    await websocket.accept()
    runtime.ui.add(websocket)
    try:
        await websocket.send_text(json.dumps({"type": "snapshot", "snapshot": runtime.snapshot()}))
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        runtime.ui.remove(websocket)
