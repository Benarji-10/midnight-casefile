"""The case blueprint an LLM writes (ARCHITECTURE.md §6). Deliberately simpler than the runtime case schema:
the compiler derives IDs, keypad keys, voices, psych, disclosure rules, contradictions and pillars from it."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

Temperament = Literal["calm", "nervous", "proud", "hostile", "friendly"]
Pillar = Literal["presence", "means", "motive", "identity"]
Category = Literal["timeline", "means", "motive", "opportunity", "identity", "alibi", "access", "misc"]


def _lower_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        value = [value]
    return [str(v).strip().lower() for v in value if str(v).strip()]


def _key(value: Any) -> str:
    return str(value or "").strip().upper()


def _keys(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        value = [value]
    return [_key(v) for v in value if str(v).strip()]


class BpPerson(BaseModel):
    key: str = Field(description="S1-S4 for suspects, X1-X2 for experts")
    name: str
    role: str
    gender: Literal["female", "male"] = "male"
    bio: str = Field(description="Two sentences: who they are and what they want")
    public: str = Field(description="One line everyone knows about them")
    speech_style: str = ""
    temperament: Temperament = "calm"
    greeting: str = Field(default="", description="First line when an officer walks in, in their voice")
    deflection: str = Field(default="", description="What they say when they will not answer")

    _norm_key = field_validator("key", mode="before")(_key)

    @field_validator("gender", mode="before")
    @classmethod
    def _gender(cls, v: Any) -> str:
        return "female" if str(v or "").strip().lower().startswith("f") else "male"

    @field_validator("temperament", mode="before")
    @classmethod
    def _temperament(cls, v: Any) -> str:
        v = str(v or "calm").strip().lower()
        return v if v in ("calm", "nervous", "proud", "hostile", "friendly") else "calm"


class BpClue(BaseModel):
    key: str = Field(description="K1, K2, ...")
    kind: Literal["evidence", "fact"] = "fact"
    title: str = Field(description="Board title, at most eight words")
    text: str = Field(description="One full third-person sentence; name the people involved")
    holder: str = Field(description="Key of the person who knows it, or 'briefing', or 'tip'")
    access: Literal["free", "guarded", "secret"] = "free"
    spoken: str = Field(default="", description="How the holder says it, first person, one or two sentences")
    topics: list[str] = Field(description="3 to 6 lowercase keywords someone would ask about")
    time: str | None = Field(default=None, description="Story time HH:MM if the clue has one")
    category: Category = "misc"
    pillar: Pillar | None = Field(default=None, description="What it proves about the culprit, if anything")
    importance: int = 2

    _norm_key = field_validator("key", "holder", mode="before")(_key)
    _norm_topics = field_validator("topics", mode="before")(_lower_list)

    @field_validator("kind", mode="before")
    @classmethod
    def _kind(cls, v: Any) -> str:
        return "evidence" if str(v or "").strip().lower().startswith("e") else "fact"

    @field_validator("access", mode="before")
    @classmethod
    def _access(cls, v: Any) -> str:
        v = str(v or "free").strip().lower()
        return v if v in ("free", "guarded", "secret") else "free"

    @field_validator("pillar", mode="before")
    @classmethod
    def _pillar(cls, v: Any) -> str | None:
        v = str(v or "").strip().lower()
        return v if v in ("presence", "means", "motive", "identity") else None

    @field_validator("category", mode="before")
    @classmethod
    def _category(cls, v: Any) -> str:
        v = str(v or "misc").strip().lower()
        return v if v in ("timeline", "means", "motive", "opportunity", "identity", "alibi", "access", "misc") else "misc"

    @field_validator("importance", mode="before")
    @classmethod
    def _importance(cls, v: Any) -> int:
        try:
            return max(1, min(3, int(v)))
        except (TypeError, ValueError):
            return 2


class BpLie(BaseModel):
    key: str = Field(description="L1, L2, ...")
    speaker: str = Field(description="Suspect key")
    claim: str = Field(description="Third-person summary of the false statement")
    spoken: str = Field(description="The lie in the speaker's own words")
    topics: list[str] = Field(description="3 to 6 lowercase keywords that make them say it")
    hides: list[str] = Field(default=[], description="Clue keys (held by the speaker) the lie covers up")
    broken_by: list[str] = Field(description="Clue keys held by someone else that disprove it")
    reveals: list[str] = Field(default=[], description="Clue keys (held by the speaker) they admit once caught")

    _norm_key = field_validator("key", "speaker", mode="before")(_key)
    _norm_topics = field_validator("topics", mode="before")(_lower_list)
    _norm_keys = field_validator("hides", "broken_by", "reveals", mode="before")(_keys)


class BpTimeline(BaseModel):
    time: str
    text: str


class Blueprint(BaseModel):
    title: str
    tagline: str
    location: str
    date: str
    crime_time: str = Field(description="HH:MM")
    crime: str = Field(description="One sentence: what happened")
    briefing: str = Field(description="Two or three sentences Aryan says to the Chief to open the case")
    culprit: str = Field(description="Suspect key of the guilty person")
    motive: str
    method: str
    guilt: str = Field(description="Third-person statement of exactly what the culprit did (revealed only in the confession)")
    suspects: list[BpPerson]
    experts: list[BpPerson]
    clues: list[BpClue]
    lies: list[BpLie]
    confession: list[str] = Field(description="Two to four lines the culprit says when caught")
    timeline: list[BpTimeline]
    tip: str | None = Field(default=None, description="Clue key delivered as the anonymous SMS tip (holder 'tip')")
    tip_sms: str = ""

    _norm_culprit = field_validator("culprit", mode="before")(_key)

    @field_validator("tip", mode="before")
    @classmethod
    def _tip(cls, v: Any) -> str | None:
        v = _key(v)
        return v or None
