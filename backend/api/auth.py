"""HMAC session tokens for REST, the UI socket and the simulator socket."""

from __future__ import annotations

import hashlib
import hmac

from fastapi import HTTPException, Request

from settings import get_settings


def make_token(sid: str, secret: str | None = None) -> str:
    key = (secret or get_settings().session_token_secret).encode()
    return hmac.new(key, sid.encode(), hashlib.sha256).hexdigest()[:32]


def check_token(sid: str, token: str | None, secret: str | None = None) -> bool:
    return bool(token) and hmac.compare_digest(make_token(sid, secret), token or "")


def request_token(request: Request) -> str:
    header = request.headers.get("Authorization", "")
    if header.lower().startswith("bearer "):
        return header[7:].strip()
    return request.query_params.get("token", "")


def require_token(request: Request, sid: str) -> None:
    if not check_token(sid, request_token(request), request.app.state.settings.session_token_secret):
        raise HTTPException(status_code=401, detail="missing or invalid session token")
