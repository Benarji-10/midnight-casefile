"""Twilio X-Twilio-Signature validation for HTTP webhooks and the ConversationRelay WebSocket handshake."""

from fastapi import HTTPException, Request, WebSocket
from twilio.request_validator import RequestValidator

from settings import get_settings


def _https_variant(url: str, forwarded_proto: str) -> str:
    if forwarded_proto == "https" and url.startswith("http://"):
        return "https://" + url[len("http://"):]
    return url


async def verify_twilio_signature(request: Request) -> None:
    """FastAPI dependency: validate webhook signatures unless disabled for local testing."""
    settings = get_settings()
    if not settings.twilio_validate_signature:
        return
    if not settings.twilio_auth_token:
        raise HTTPException(status_code=500, detail="TWILIO_AUTH_TOKEN is not configured")
    signature = request.headers.get("X-Twilio-Signature", "")
    if not signature:
        raise HTTPException(status_code=403, detail="Missing X-Twilio-Signature header")

    validator = RequestValidator(settings.twilio_auth_token)
    form = await request.form()
    params = {k: str(v) for k, v in form.items()}

    # Behind TLS-terminating proxies (Render/ngrok) the internal URL may show http://
    forwarded_proto = request.headers.get("X-Forwarded-Proto", "").split(",")[0].strip().lower()
    url = _https_variant(str(request.url), forwarded_proto)
    if validator.validate(url, params, signature):
        return

    public_base = settings.public_base_url.strip().rstrip("/")
    if public_base.startswith("https://"):
        canonical = f"{public_base}{request.url.path}"
        if request.url.query:
            canonical = f"{canonical}?{request.url.query}"
        if validator.validate(canonical, params, signature):
            return
    raise HTTPException(status_code=403, detail="Invalid Twilio signature")


def verify_twilio_ws_signature(websocket: WebSocket) -> bool:
    """Validate the signature Twilio sends when opening the ConversationRelay WebSocket."""
    settings = get_settings()
    if not settings.twilio_validate_signature:
        return True
    signature = websocket.headers.get("x-twilio-signature", "")
    if not signature or not settings.twilio_auth_token:
        return False
    validator = RequestValidator(settings.twilio_auth_token)
    path_q = websocket.url.path + (f"?{websocket.url.query}" if websocket.url.query else "")
    public_base = settings.public_base_url.strip().rstrip("/")
    wss_base = public_base.replace("https://", "wss://", 1).replace("http://", "ws://", 1)
    raw = str(websocket.url)
    candidates = {
        f"{wss_base}{path_q}",
        raw,
        raw.replace("ws://", "wss://", 1),
        f"{public_base}{path_q}",
    }
    return any(validator.validate(url, {}, signature) for url in candidates)
