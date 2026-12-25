"""Twilio Voice JS SDK AccessToken generator for one-click browser calling."""

from twilio.jwt.access_token import AccessToken
from twilio.jwt.access_token.grants import VoiceGrant

from settings import Settings, get_settings


def create_voice_sdk_token(identity: str, settings: Settings | None = None) -> dict[str, str | bool]:
    s = settings or get_settings()
    if not s.voice_sdk_configured:
        return {
            "configured": False,
            "identity": identity,
            "token": "",
            "reason": "Set TWILIO_ACCOUNT_SID, TWILIO_API_KEY, TWILIO_API_SECRET and TWILIO_TWIML_APP_SID to enable live browser calls.",
        }
    token = AccessToken(s.twilio_account_sid, s.twilio_api_key, s.twilio_api_secret, identity=identity, ttl=3600)
    token.add_grant(VoiceGrant(outgoing_application_sid=s.twilio_twiml_app_sid, incoming_allow=False))
    return {"configured": True, "identity": identity, "token": token.to_jwt(), "reason": ""}
