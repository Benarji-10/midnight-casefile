"""Speaker -> voice frames for Twilio (config_switch / lang_slots) and the browser simulator (ARCHITECTURE.md §9.3)."""

from __future__ import annotations

from typing import Any

from case_engine.llm.schemas import Segment
from case_engine.models import CharacterDef, LoadedCase
from settings import Settings
from voice_core.relay_protocol import config_voice_frame, text_frame
from voice_core.twiml import LanguageSlot

# Twilio's documented ElevenLabs defaults per language (used until real voice IDs are configured).
DEFAULT_SLOT_VOICES = {
    "en-US": "UgBBYS2sOqTuMpoF3BR0",
    "en-GB": "Fahco4VZzobUeiPqni1S",
    "en-AU": "9Ft9sm9dzvprPILZmLJl",
    "en-IN": "mCQMfsqGDT6IDkEKR20a",
}
SLOTS = ("en-US", "en-GB", "en-AU", "en-IN")


def is_placeholder(voice: str | None) -> bool:
    return not voice or "SET_VOICE_ID" in voice


def supports_audio_tags(voice: str) -> bool:
    return "-v3" in voice or "-v4" in voice


class VoiceRouter:
    def __init__(self, case: LoadedCase, settings: Settings, transport_kind: str, initial_speaker: str = "hero") -> None:
        self.case = case
        self.settings = settings
        self.strategy = settings.voice_strategy if transport_kind == "twilio" else "simulator"
        self._slot_voice = self._slot_voices()
        self.initial_speaker = initial_speaker
        self.current_voice = self.voice_for(case.char(initial_speaker))

    def _slot_voices(self) -> dict[str, str]:
        chosen: dict[str, str] = {}
        ordered = sorted(self.case.characters.values(), key=lambda c: (c.kind not in ("lead", "partner"), c.kind != "suspect"))
        for char in ordered:
            slot = char.voice.lang_slot
            if slot not in chosen and not is_placeholder(char.voice.elevenlabs):
                chosen[slot] = char.voice.elevenlabs  # type: ignore[assignment]
        for slot in SLOTS:
            chosen.setdefault(slot, DEFAULT_SLOT_VOICES[slot])
        return chosen

    def voice_for(self, char: CharacterDef) -> str:
        if self.strategy == "lang_slots":
            return self._slot_voice[char.voice.lang_slot]
        if not is_placeholder(char.voice.elevenlabs):
            return char.voice.elevenlabs  # type: ignore[return-value]
        return DEFAULT_SLOT_VOICES[char.voice.lang_slot]

    # ---- TwiML ---------------------------------------------------------------------------------
    def twiml_voice(self) -> str:
        return self.voice_for(self.case.char(self.initial_speaker))

    def twiml_tts_language(self) -> str:
        if self.strategy == "lang_slots":
            return self.case.char(self.initial_speaker).voice.lang_slot
        return self.settings.tts_language

    def twiml_languages(self) -> list[LanguageSlot]:
        if self.strategy != "lang_slots":
            return []
        return [LanguageSlot(code=slot, tts_provider=self.settings.tts_provider, voice=self._slot_voice[slot]) for slot in SLOTS]

    # ---- frames -------------------------------------------------------------------------------
    def _token(self, segments: list[Segment], tags: bool) -> str:
        parts = []
        for seg in segments:
            parts.append(f"[{seg.tag}] {seg.text}" if tags and seg.tag else seg.text)
        return " ".join(parts)

    def frames_for(self, speaker_id: str, segments: list[Segment], *, interruptible: bool = True, line_id: str = "",
                   thread: str = "") -> list[dict[str, Any]]:
        char = self.case.char(speaker_id)
        if self.strategy == "simulator":
            return [{
                "type": "text",
                "token": self._token(segments, tags=False),
                "last": True,
                "interruptible": interruptible,
                "speaker": char.id,
                "speaker_name": char.name,
                "voice": char.voice.sim.model_dump(),
                "item_id": line_id,
                "thread": thread,
            }]
        voice = self.voice_for(char)
        tags = self.settings.tts_provider.lower() == "elevenlabs" and supports_audio_tags(voice)
        token = self._token(segments, tags)
        if self.strategy == "lang_slots":
            return [text_frame(token, last=True, lang=char.voice.lang_slot, interruptible=interruptible)]
        frames: list[dict[str, Any]] = []
        if voice != self.current_voice:
            frames.append(config_voice_frame(self.settings.tts_language, self.settings.tts_provider, voice))
            self.current_voice = voice
        frames.append(text_frame(token, last=True, interruptible=interruptible))
        return frames
