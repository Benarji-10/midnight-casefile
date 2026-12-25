"""Twilio REST wrapper for outbound "call me" calls and the anonymous SMS tip (with graceful fallback)."""

import logging
import uuid

from twilio.base.exceptions import TwilioRestException
from twilio.rest import Client

from settings import Settings, get_settings

logger = logging.getLogger(__name__)


def mask_phone(number: str) -> str:
    digits = number.strip()
    if len(digits) <= 4:
        return "****"
    return f"{digits[:3]}******{digits[-4:]}"


class TwilioService:
    """Wraps Twilio REST operations and simulates them when credentials are missing."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.account_sid = self.settings.twilio_account_sid.strip()
        self.auth_token = self.settings.twilio_auth_token.strip()
        self.from_number = self.settings.twilio_phone_number.strip()
        self.public_base_url = self.settings.public_base_url.rstrip("/")

    @property
    def is_configured(self) -> bool:
        return bool(self.account_sid and self.auth_token and self.from_number)

    def _client(self) -> Client:
        return Client(self.account_sid, self.auth_token)

    def place_outbound_call(self, to_number: str, session_id: str) -> dict[str, str]:
        twiml_url = f"{self.public_base_url}/twiml/session/{session_id}"
        if not self.is_configured or not to_number.strip():
            return {"mode": "simulated", "call_sid": f"SIM-CALL-{uuid.uuid4().hex[:10].upper()}", "status": "queued-simulated"}
        call = self._client().calls.create(to=to_number, from_=self.from_number, url=twiml_url)
        return {"mode": "live", "call_sid": call.sid, "status": str(call.status)}

    def send_sms(self, to_number: str, body: str) -> dict[str, str]:
        if not self.is_configured or not to_number.strip():
            return {
                "mode": "simulated",
                "sid": f"SIM-SMS-{uuid.uuid4().hex[:10].upper()}",
                "status": "delivered-simulated",
                "to": to_number or "board-only",
                "body": body,
            }
        try:
            msg = self._client().messages.create(to=to_number, from_=self.from_number, body=body)
            return {"mode": "live", "sid": msg.sid, "status": str(msg.status), "to": to_number, "body": body}
        except TwilioRestException as exc:
            # Geo-permissions or DLT/A2P registration can block live SMS; the tip still reaches the board.
            logger.warning("SMS to %s failed (twilio-%s)", mask_phone(to_number), exc.code)
            return {
                "mode": "fallback",
                "sid": f"FALLBACK-SMS-{uuid.uuid4().hex[:10].upper()}",
                "status": f"logged-fallback (twilio-{exc.code})",
                "to": to_number,
                "body": body,
            }
