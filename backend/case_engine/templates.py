"""Spoken-text normalization and every deterministic line (Control, partner pings, hints)."""

from __future__ import annotations

import re
from string import Formatter
from typing import Any

_ONES = [
    "zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve",
    "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen",
]
_TENS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]
_DIGITS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"]


def number_words(n: int) -> str:
    if n < 20:
        return _ONES[n]
    if n < 100:
        tens, ones = divmod(n, 10)
        return _TENS[tens] + (f"-{_ONES[ones]}" if ones else "")
    if n < 1000:
        hundreds, rest = divmod(n, 100)
        return f"{_ONES[hundreds]} hundred" + (f" {number_words(rest)}" if rest else "")
    thousands, rest = divmod(n, 1000)
    return f"{number_words(thousands)} thousand" + (f" {number_words(rest)}" if rest else "")


def digits_words(digits: str) -> str:
    return " ".join(_DIGITS[int(d)] for d in digits if d.isdigit())


def time_words(hour: int, minute: int, ampm: str | None) -> str:
    suffix = ""
    if ampm:
        suffix = " A M" if ampm.lower().startswith("a") else " P M"
    elif hour >= 13:
        hour -= 12
        suffix = " P M"
    elif hour == 0:
        hour = 12
    if minute == 0:
        mins = " o'clock" if not suffix else ""
    elif minute < 10:
        mins = f" oh {_ONES[minute]}"
    else:
        mins = f" {number_words(minute)}"
    return f"{number_words(hour)}{mins}{suffix}"


_TIME = r"(\d{1,2}):(\d{2})(?::\d{2})?(?:\s*([AaPp](?:\.[Mm]\.|[Mm])))?"
_TIME_RANGE_RE = re.compile(rf"\b{_TIME}\s*[-–]\s*{_TIME}")
_TIME_RE = re.compile(rf"\b{_TIME}")
_TAG_RE = re.compile(r"\[[a-zA-Z][a-zA-Z ,'\-]{0,40}\]\s*")


def _time_sub(m: re.Match[str], offset: int = 0) -> str:
    return time_words(int(m.group(1 + offset)), int(m.group(2 + offset)), m.group(3 + offset))


def spoken(text: str) -> str:
    """Make text safe for TTS: no markdown, times and numbers as words (idempotent on worded text)."""
    out = text.replace("**", "").replace("__", "").replace("`", "")
    out = re.sub(r"^\s*[-*#]+\s*", "", out)
    out = _TIME_RANGE_RE.sub(lambda m: f"{_time_sub(m)} to {_time_sub(m, 3)}", out)
    out = _TIME_RE.sub(_time_sub, out)
    out = re.sub(r"#\s?(\d+)", lambda m: f"number {digits_words(m.group(1))}", out)
    out = re.sub(r"\b(\d)-(\d)\b", lambda m: f"{_DIGITS[int(m.group(1))]} {_DIGITS[int(m.group(2))]}", out)
    out = re.sub(r"\b([A-Z])(\d)\b", lambda m: f"{m.group(1)} {_DIGITS[int(m.group(2))]}", out)
    out = re.sub(r"\b\d{3,}\b", lambda m: digits_words(m.group(0)), out)
    out = re.sub(r"\b\d{1,2}\b", lambda m: number_words(int(m.group(0))), out)
    out = out.replace("&", " and ").replace("%", " percent").replace("₹", "rupees ")
    return re.sub(r"\s{2,}", " ", out).strip()


def strip_tags(text: str) -> str:
    return _TAG_RE.sub("", text).strip()


def norm_text(text: str) -> str:
    """Lowercase, punctuation-free text padded with spaces for whole-phrase matching."""
    cleaned = re.sub(r"[^a-z0-9:' ]+", " ", text.lower().replace("’", "'"))
    collapsed = re.sub(r"\s+", " ", cleaned).strip()
    return f" {collapsed} "


def has_phrase(norm: str, phrase: str) -> bool:
    p = phrase.lower().strip()
    if not p:
        return False
    variants = {p, f"{p}s", spoken(p).lower()}
    return any(f" {v} " in norm for v in variants)


def phrases_in(text: str, phrases: list[str]) -> list[str]:
    norm = norm_text(text)
    return [p for p in phrases if has_phrase(norm, p)]


def split_leading_tag(text: str) -> tuple[str | None, str]:
    m = re.match(r"\s*\[([a-zA-Z][a-zA-Z ,'\-]{0,40})\]\s*(.*)", text, re.DOTALL)
    if m:
        return m.group(1).strip().lower(), m.group(2).strip()
    return None, text.strip()


class _SafeDict(dict):
    def __missing__(self, key: str) -> str:
        return ""


def render(template: str, **values: Any) -> str:
    return Formatter().vformat(template, (), _SafeDict(values))


CONTROL = {
    "scene_interrogation": "Interview room. {officer_first} with {target_name}.",
    "scene_consult": "{officer_first} with {target_name}, {target_role}.",
    "scene_arrest": "Interview room one. Aryan, Meera and Kabir with {target_name}.",
    "focus": "Patching you into {officer_first}.",
    "focus_same": "You're already listening to {officer_first}.",
    "guess_locked": "Your call is locked: {name}. You can change it until Aryan makes the arrest.",
    "guess_changed": "Changed. Your call is now {name}.",
    "guess_same": "{name} is already your call.",
    "guess_select": "Lock in your call. Press one to {count} for the suspect.",
    "guess_confirm": "{name}. Press pound to lock it in, or star to cancel.",
    "guess_cancelled": "Cancelled. Nothing changed.",
    "guess_too_late": "Too late to change your call. The arrest is under way.",
    "not_a_suspect": "That key isn't assigned to a suspect.",
    "suspect_card": "Suspect {key}: {name}, {role}. {notes}",
    "paused": "Investigation paused. Say resume, or press pound, to continue.",
    "resumed": "Resuming the investigation.",
    "not_started": "The team is waiting for your word. Tell Aryan to take the case.",
    "tip_arrived": "{address}, an anonymous text just came in on your phone. It says: {body} Say pass it on, and Aryan will run with it.",
    "tip_arrived_desk": "{address}, an anonymous tip just came in at the desk. It says: {body} Say pass it on, and Aryan will run with it.",
    "tip_auto_forward": "Control here. The anonymous tip has been forwarded to Inspector Aryan.",
    "no_tip": "There's no tip on your phone yet.",
    "vault_open": "Archive unlocked.",
    "help": "You're the commanding officer. Speak to an officer by name to give an order, like Meera, ask Tara about the cameras. Say status for an update, or say I think it's, then a name, to lock in your call. Press seven, eight or nine to listen to Meera, Kabir or Aryan, zero for a status update, star then a suspect's number to lock your call, and pound to pause.",
    "case_closed": "Case file closed. The full timeline is on your board.",
    "already_arresting": "The arrest is under way.",
    "ended": "This case is closed.",
}

OFFICER = {
    "ack": "Understood, {address}.",
    "busy_ack": "Understood, {address}. I'll wrap up with {current_target}, then {target}.",
    "status_empty": "Nothing solid yet, {address}. We're working it.",
    "status_open": "Here's where we stand, {address}.",
    "closing_ready": "{address}, we have enough. I'm ready to make the arrest. Lock in your call now; you have {seconds} seconds.",
    "closing_weak": "{address}, we've gone as far as the evidence takes us. I'll make the arrest on what we have. Lock in your call now; you have {seconds} seconds.",
    "closing_ordered": "Understood, {address}. We'll wrap it up on what we have. Lock in your call; you have {seconds} seconds.",
    "closing_proceed": "Going in now, {address}.",
    "accuse_open": "{accused_first}, sit down. We know what happened.",
    "accuse_evidence": "{evidence}.",
    "accuse_close": "It was you.",
    "tip_ack": "Got it, {address}. I'll put that to {target} myself.",
    "tip_ack_generic": "Got it, {address}. We'll run it down.",
    "whisper": "{hero_first}, that doesn't match what I've got. {fact}",
    "assign": "{partner_first}, {instruction}",
    "take": "On it.",
    "report_ack": "Noted. Thanks, {partner_first}.",
    "scene_close": "That's all for now. Don't go far.",
    "scene_preempt": "Hold that thought. I'll be back.",
    "scene_refused": "We'll leave it there. For now.",
    "unclear": "Sorry, {address}, say that again?",
    "nothing_on_it": "Nothing on that yet, {address}.",
    "no_target": "Understood, {address}. We'll dig into it.",
    "vault_try": "We have both halves of the archive code. Punching in {code_words}.",
    "welcome_back": "{address}, Aryan here. We're still on the case. Say status for an update.",
    "closing_no_orders": "We're wrapping up for the arrest, {address}. No new leads now.",
}

NPC_GENERIC = {
    "greeting": "{name}. What is this about?",
    "greeting_again": "You again. Go on.",
    "deflection": "I don't know anything about that.",
    "refusal": "I've said all I'm going to say.",
    "wrong_accusation": "You've got the wrong person, Inspector. I didn't do this.",
    "weak_denial": "You can't prove any of this, Inspector. I want my lawyer.",
}