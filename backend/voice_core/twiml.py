"""TwiML builders for Twilio ConversationRelay (multi-voice) and PSTN dial-in."""

from dataclasses import dataclass, field
from xml.sax.saxutils import escape, quoteattr


@dataclass
class LanguageSlot:
    code: str
    tts_provider: str
    voice: str


@dataclass
class RelayTwiml:
    ws_url: str
    welcome_greeting: str
    session_id: str
    voice: str = ""
    tts_provider: str = "ElevenLabs"
    tts_language: str = "en-US"
    transcription_language: str = "en-US"
    transcription_provider: str = "Deepgram"
    speech_model: str = "nova-3-general"
    interruptible: str = "any"
    welcome_greeting_interruptible: str = "any"
    dtmf_detection: bool = True
    hints: list[str] = field(default_factory=list)
    application_reconnect: bool = True
    echo_prompt_filtering: bool = True
    ignore_backchannel: bool = True
    elevenlabs_text_normalization: str = "off"
    events: str = ""
    languages: list[LanguageSlot] = field(default_factory=list)
    action_url: str = ""


def _bool(value: bool) -> str:
    return "true" if value else "false"


def build_relay_twiml(cfg: RelayTwiml) -> str:
    """Return TwiML that connects the call to a ConversationRelay WebSocket session."""
    attrs: list[tuple[str, str]] = [
        ("url", cfg.ws_url),
        ("welcomeGreeting", cfg.welcome_greeting),
        ("welcomeGreetingInterruptible", cfg.welcome_greeting_interruptible),
        ("ttsLanguage", cfg.tts_language),
        ("transcriptionLanguage", cfg.transcription_language),
        ("ttsProvider", cfg.tts_provider),
    ]
    if cfg.voice:
        attrs.append(("voice", cfg.voice))
    attrs += [
        ("transcriptionProvider", cfg.transcription_provider),
        ("speechModel", cfg.speech_model),
        ("interruptible", cfg.interruptible),
        ("dtmfDetection", _bool(cfg.dtmf_detection)),
    ]
    if cfg.hints:
        attrs.append(("hints", ",".join(h.replace(",", " ") for h in cfg.hints)))
    attrs += [
        ("applicationReconnect", _bool(cfg.application_reconnect)),
        ("echoPromptFiltering", _bool(cfg.echo_prompt_filtering)),
        ("ignoreBackchannel", _bool(cfg.ignore_backchannel)),
    ]
    if cfg.tts_provider.lower() == "elevenlabs":
        attrs.append(("elevenlabsTextNormalization", cfg.elevenlabs_text_normalization))
    if cfg.events:
        attrs.append(("events", cfg.events))

    attr_text = "".join(f"\n      {name}={quoteattr(value)}" for name, value in attrs)
    children = [f'      <Parameter name="sessionId" value={quoteattr(cfg.session_id)}/>']
    for slot in cfg.languages:
        children.append(
            f"      <Language code={quoteattr(slot.code)} ttsProvider={quoteattr(slot.tts_provider)} "
            f"voice={quoteattr(slot.voice)}/>"
        )
    connect_open = f"<Connect action={quoteattr(cfg.action_url)}>" if cfg.action_url else "<Connect>"
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        "<Response>\n"
        f"  {connect_open}\n"
        f"    <ConversationRelay{attr_text}>\n"
        + "\n".join(children)
        + "\n    </ConversationRelay>\n"
        "  </Connect>\n"
        "</Response>"
    )


def build_gather_twiml(action_url: str, prompt: str, num_digits: int = 4) -> str:
    """Ask a PSTN caller for their case join code."""
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        "<Response>\n"
        f"  <Gather input=\"dtmf\" numDigits=\"{num_digits}\" timeout=\"8\" action={quoteattr(action_url)} method=\"POST\">\n"
        f"    <Say>{escape(prompt)}</Say>\n"
        "  </Gather>\n"
        f"  <Say>{escape('We did not receive a code. Goodbye.')}</Say>\n"
        "</Response>"
    )


def build_say_hangup_twiml(text: str) -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        "<Response>\n"
        f"  <Say>{escape(text)}</Say>\n"
        "  <Hangup/>\n"
        "</Response>"
    )


def build_hangup_twiml() -> str:
    return '<?xml version="1.0" encoding="UTF-8"?>\n<Response>\n  <Hangup/>\n</Response>'
