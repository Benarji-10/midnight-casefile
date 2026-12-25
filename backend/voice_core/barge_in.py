"""Spoken-prefix barge-in helpers for Twilio ConversationRelay.

When a caller interrupts mid-sentence, Twilio sends an `interrupt` event with
`utteranceUntilInterrupt`. Truncating memory strictly to the spoken prefix keeps
agents from assuming the caller heard words that were never played.
"""

from dataclasses import dataclass, field


def heard_prefix(full_text: str, utterance_until_interrupt: str | None) -> str:
    """Return the part of `full_text` the caller actually heard (Track 1 matching rules)."""
    full = (full_text or "").strip()
    heard = (utterance_until_interrupt or "").strip()
    if not full:
        return ""
    if not heard:
        words = full.split()
        return " ".join(words[: max(1, len(words) // 2)])
    idx = full.lower().find(heard.lower())
    if idx != -1:
        return full[: idx + len(heard)].strip()
    return heard


@dataclass
class SpokenPrefixTracker:
    """Single in-flight utterance tracker kept from Track 1 for simple relay flows."""

    in_flight_text: str = ""
    is_speaking: bool = False
    last_interrupt_prefix: str = ""
    history_prefixes: list[str] = field(default_factory=list)

    def start_utterance(self, full_text: str) -> None:
        self.in_flight_text = full_text.strip()
        self.is_speaking = True

    def finish_utterance(self) -> str:
        spoken = self.in_flight_text
        if spoken:
            self.history_prefixes.append(spoken)
        self.in_flight_text = ""
        self.is_speaking = False
        return spoken

    def handle_interrupt(self, utterance_until_interrupt: str | None) -> str:
        heard = heard_prefix(self.in_flight_text, utterance_until_interrupt) if self.in_flight_text else ""
        self.last_interrupt_prefix = heard
        if heard:
            self.history_prefixes.append(f"{heard} [interrupted]")
        self.in_flight_text = ""
        self.is_speaking = False
        return heard
