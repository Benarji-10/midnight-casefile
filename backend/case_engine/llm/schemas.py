"""Structured LLM outputs (ARCHITECTURE.md §10.2). Validators are tolerant; callers re-validate IDs."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, field_validator

from case_engine.models import TACTICS

EMOTIONS = ("calm", "guarded", "irritated", "nervous", "panicked", "relieved", "defiant")
MOODS = ("warm", "teasing", "serious", "worried", "triumphant", "neutral")
CHIEF_INTENTS = (
    "start_case", "order", "status", "question", "focus", "guess", "wrap_up", "proceed", "pause", "resume",
    "forward_tip", "help", "unclear",
)


def _list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value] if value else []
    return [str(v) for v in value if v is not None]


def _tactic(value: Any) -> str:
    v = str(value or "neutral").strip().lower()
    return v if v in TACTICS else "neutral"


def _opt_id(value: Any) -> str | None:
    if value in (None, "", "null", "none", "None"):
        return None
    return str(value).strip().lower() or None


class Segment(BaseModel):
    text: str
    items: list[str] = []
    claims: list[str] = []
    tag: str | None = None

    _norm_lists = field_validator("items", "claims", mode="before")(_list)

    @field_validator("tag", mode="before")
    @classmethod
    def _tag(cls, v: Any) -> str | None:
        if v in (None, "", "null", "none"):
            return None
        return str(v).strip().strip("[]").lower() or None


class NpcReply(BaseModel):
    segments: list[Segment] = Field(min_length=1)
    emotion: str = "calm"

    @field_validator("emotion", mode="before")
    @classmethod
    def _emotion(cls, v: Any) -> str:
        v = str(v or "calm").lower()
        return v if v in EMOTIONS else "calm"


class SpokenReply(BaseModel):
    segments: list[Segment] = Field(min_length=1)
    mood: str = "neutral"

    @field_validator("mood", mode="before")
    @classmethod
    def _mood(cls, v: Any) -> str:
        v = str(v or "neutral").lower()
        return v if v in MOODS else "neutral"


class OfficerTurn(BaseModel):
    """One question (or confrontation) from an officer during a scene."""

    utterance: str
    tactic: str = "neutral"
    topics: list[str] = []
    referenced_items: list[str] = []
    end_conversation: bool = False
    reason: str = ""

    _norm_lists = field_validator("topics", "referenced_items", mode="before")(_list)
    _norm_tactic = field_validator("tactic", mode="before")(_tactic)


class Debrief(BaseModel):
    """A partner's radio report to Aryan, or Aryan's aside to the Chief, after a scene."""

    headline: str = "Update"
    spoken: list[Segment] = []
    hunch: str = ""


class PlanChoice(BaseModel):
    """Aryan picks the next lead from a short list and says one line about it."""

    choice: int = 0
    line: str = ""
    rationale: str = ""

    @field_validator("choice", mode="before")
    @classmethod
    def _choice(cls, v: Any) -> int:
        try:
            return max(0, int(v))
        except (TypeError, ValueError):
            return 0


class ChiefIntent(BaseModel):
    """What the commanding officer wants (parsed from speech or typed text)."""

    intent: str = "unclear"
    officer: str | None = None
    target: str | None = None
    suspect: str | None = None
    objective: str = ""
    topics: list[str] = []
    referenced_items: list[str] = []
    tactic: str | None = None
    confidence: float = 0.0

    _norm_lists = field_validator("topics", "referenced_items", mode="before")(_list)
    _norm_ids = field_validator("officer", "target", "suspect", mode="before")(_opt_id)

    @field_validator("intent", mode="before")
    @classmethod
    def _intent(cls, v: Any) -> str:
        v = str(v or "unclear").lower()
        return v if v in CHIEF_INTENTS else "unclear"

    @field_validator("tactic", mode="before")
    @classmethod
    def _opt_tactic(cls, v: Any) -> str | None:
        if v in (None, "", "null", "none"):
            return None
        v = str(v).lower()
        return v if v in TACTICS else None
