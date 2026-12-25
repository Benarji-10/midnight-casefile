"""Case and squad schema (ARCHITECTURE.md §5) plus the indexed `LoadedCase` used at runtime."""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, Field

Tactic = Literal["neutral", "empathy", "rapport", "pressure", "evidence", "accusation", "small_talk"]
TACTICS: tuple[str, ...] = ("neutral", "empathy", "rapport", "pressure", "evidence", "accusation", "small_talk")
Category = Literal["timeline", "means", "motive", "opportunity", "identity", "alibi", "access", "misc"]


class SimVoice(BaseModel):
    gender: Literal["female", "male"] = "female"
    lang: str = "en-US"
    pitch: float = 1.0
    rate: float = 1.0


class VoiceSpec(BaseModel):
    elevenlabs: str | None = None
    google: str | None = None
    lang_slot: Literal["en-US", "en-GB", "en-AU", "en-IN"] = "en-US"
    sim: SimVoice = SimVoice()
    audio_tags: list[str] = []


class Psych(BaseModel):
    stress: float = 20
    trust: float = 30
    composure: float = 0.5
    susceptibility: dict[str, float] = {}
    lawyer_up_at: float = 95


class KnowledgeRule(BaseModel):
    item: str
    level: Literal["free", "guarded", "secret", "never"]
    trust_gte: float | None = None
    stress_gte: float | None = None
    requires_broken: list[str] = []
    topics: list[str] = []
    available_after_s: int | None = None
    spoken: str | None = None

    @property
    def has_thresholds(self) -> bool:
        return self.trust_gte is not None or self.stress_gte is not None


class CharacterDef(BaseModel):
    id: str
    name: str
    role: str
    kind: Literal["lead", "partner", "suspect", "precinct", "control"]
    dtmf: str | None = None
    aliases: list[str] = []
    voice: VoiceSpec = VoiceSpec()
    persona: dict[str, Any] = {}
    psych: Psych | None = None
    style: dict[str, float] | None = None
    preferred_tactics: list[Tactic] = []
    knowledge: list[KnowledgeRule] = []

    @property
    def first_name(self) -> str:
        words = [w for w in self.name.replace(".", "").split() if w]
        titles = {"inspector", "sub-inspector", "constable", "dr", "doctor", "officer", "detective", "mr", "mrs", "ms", "miss",
                  "prof", "professor", "sir", "madam", "captain", "colonel", "major", "shri", "smt", "sergeant", "head"}
        for w in words:
            if w.lower() not in titles:
                return w
        return words[-1] if words else self.id


class ItemDef(BaseModel):
    id: str
    kind: Literal["fact", "evidence"]
    text: str
    board_title: str
    category: Category
    topics: list[str] = Field(min_length=2)
    story_time: str | None = None
    importance: int = 1
    leak_patterns: list[str] = []


class BreakCondition(BaseModel):
    trust_gte: float | None = None
    stress_gte: float | None = None
    never: bool = False


class OnBreak(BaseModel):
    stress: float = 20
    trust: float = -5
    reveals: list[str] = []


class LieDef(BaseModel):
    id: str
    speaker: str
    text: str
    spoken: str | None = None
    topics: list[str]
    covers: list[str] = []
    broken_by: list[str]
    break_condition: BreakCondition = BreakCondition()
    on_break: OnBreak = OnBreak()
    fallback_lie: str | None = None
    starts_active: bool = True


class ContradictionDef(BaseModel):
    id: str
    claim: str
    refuted_by: list[str]
    severity: Literal["hard", "soft"]
    explanation: str


class PillarDef(BaseModel):
    id: Literal["presence", "means", "identity", "motive"]
    label: str
    any_of: list[list[str]]


class TipTrigger(BaseModel):
    vault_unlocked: bool | None = None
    hero_items_gte: int | None = None
    elapsed_s_gte: int | None = None


class TipDef(BaseModel):
    item: str
    sms_body: str
    trigger: TipTrigger


class VaultDef(BaseModel):
    label: str
    code: str
    discovered_by: list[str]
    unlocks: list[str]
    max_attempts: int = 5
    lockout_s: int = 60
    success_line: str
    failure_line: str


class VariantDef(BaseModel):
    id: str
    culprit: str
    vault_code: str | None = None
    required_pillars: int = 3
    pillars: list[PillarDef]
    tip: TipDef | None = None
    timeline_truth: list[dict[str, str]]
    endings: dict[str, Any]
    overrides: dict[str, Any] = {}


class CaseFile(BaseModel):
    id: str
    title: str
    tagline: str
    setting: dict[str, Any]
    briefing: dict[str, Any]
    characters: list[CharacterDef]
    items: list[ItemDef]
    lies: list[LieDef]
    contradictions: list[ContradictionDef]
    vault: VaultDef | None = None
    variants: list[VariantDef]
    source: Literal["classic", "generated"] = "classic"
    theme: str = ""


class Squad(BaseModel):
    characters: list[CharacterDef]


class LoadedCase:
    """A validated case merged with the squad and one variant, indexed for fast lookups."""

    def __init__(self, case: CaseFile, squad: Squad, variant: VariantDef) -> None:
        self.case = case
        self.squad = squad
        self.variant = variant
        self.id = case.id
        self.title = case.title
        self.characters: dict[str, CharacterDef] = {c.id: c for c in [*squad.characters, *case.characters]}
        self.hero: CharacterDef = self.characters["hero"]
        self.items: dict[str, ItemDef] = {i.id: i for i in case.items}
        self.lies: dict[str, LieDef] = {l.id: l for l in case.lies}
        self.contradictions: dict[str, ContradictionDef] = {c.id: c for c in case.contradictions}
        self.vault = case.vault
        self.vault_code = variant.vault_code or (case.vault.code if case.vault else None)
        self.culprit = variant.culprit
        self.partners = sorted((c for c in self.characters.values() if c.kind == "partner"), key=lambda c: c.dtmf or "9")
        self.officers = [self.hero, *self.partners]
        self.suspects = sorted((c for c in self.characters.values() if c.kind == "suspect"), key=lambda c: c.dtmf or "9")
        self.precinct = [c for c in self.characters.values() if c.kind == "precinct"]
        self.rules: dict[tuple[str, str], KnowledgeRule] = {
            (c.id, r.item): r for c in self.characters.values() for r in c.knowledge
        }
        self.lies_by_speaker: dict[str, list[LieDef]] = {}
        for lie in case.lies:
            self.lies_by_speaker.setdefault(lie.speaker, []).append(lie)
        self.leak_regexes: dict[str, list[re.Pattern[str]]] = {
            i.id: [re.compile(p, re.IGNORECASE) for p in i.leak_patterns] for i in case.items if i.leak_patterns
        }
        vocab: set[str] = set()
        for item in case.items:
            vocab.update(item.topics)
        for lie in case.lies:
            vocab.update(lie.topics)
        for rule in self.rules.values():
            vocab.update(rule.topics)
        self.topic_vocabulary: list[str] = sorted(vocab)
        self.implicates: dict[str, set[str]] = {ident: self._implicated(ident) for ident in [*self.items, *self.lies]}

    # ---- derived indexes -------------------------------------------------------------------
    def _aliases(self, cid: str) -> set[str]:
        char = self.characters[cid]
        return {a.lower() for a in [*char.aliases, char.first_name.lower()] if len(a) >= 3}

    def _naming_aliases(self, cid: str) -> set[str]:
        """Names that clearly point at one person: first name, full name, multi-word aliases (never a bare surname,
        which relatives in the story may share)."""
        char = self.characters[cid]
        return {a.lower() for a in [char.first_name, char.name, *char.aliases] if len(a) >= 3 and (" " in a.strip() or a.lower() == char.first_name.lower())}

    def _implicated(self, ident: str) -> set[str]:
        """NPCs that a fact, piece of evidence or statement names, so investigators know whom to put it to."""
        from case_engine.templates import has_phrase, norm_text  # local import: templates is a leaf module

        if ident in self.items:
            item = self.items[ident]
            norm = norm_text(" ".join([item.text, item.board_title, *item.topics]))
        else:
            lie = self.lies[ident]
            norm = norm_text(" ".join([lie.text, *lie.topics]))
        out = set()
        for c in self.characters.values():
            if c.kind in ("suspect", "precinct") and any(has_phrase(norm, a) for a in self._naming_aliases(c.id)):
                out.add(c.id)
        return out

    def interview_topics(self, cid: str, limit: int = 6) -> list[str]:
        """Anchor topics an investigator would naturally raise with this person (one per subject)."""
        from case_engine.templates import phrases_in

        char = self.characters[cid]
        out: list[str] = []

        def add(topic: str | None) -> None:
            if topic and topic not in out:
                out.append(topic)

        for t in char.persona.get("interview_topics", []):
            add(str(t).lower())
        for lie in self.lies_by_speaker.get(cid, []):
            if lie.starts_active and lie.topics:
                add(lie.topics[0])
        for rule in char.knowledge:
            if rule.level == "free" and not rule.requires_broken:
                topics = [t for t in [*rule.topics, *self.items[rule.item].topics] if t not in self._aliases(cid)]
                add(topics[0] if topics else None)
        for t in phrases_in(char.persona.get("public", char.role), self.topic_vocabulary):
            add(t)
        return out[:limit]

    # ---- lookups -------------------------------------------------------------------------
    def char(self, cid: str) -> CharacterDef:
        return self.characters[cid]

    def is_partner(self, cid: str | None) -> bool:
        return bool(cid) and cid in self.characters and self.characters[cid].kind == "partner"

    def is_officer(self, cid: str | None) -> bool:
        return bool(cid) and cid in self.characters and self.characters[cid].kind in ("lead", "partner")

    def is_npc(self, cid: str | None) -> bool:
        return bool(cid) and cid in self.characters and self.characters[cid].kind in ("suspect", "precinct")

    def item_type(self, ident: str) -> str:
        if ident in self.items:
            return self.items[ident].kind
        if ident in self.lies:
            return "claim"
        raise KeyError(ident)

    def label(self, ident: str) -> str:
        if ident in self.items:
            return self.items[ident].board_title
        if ident in self.lies:
            return self.lies[ident].text
        return ident

    def topics_of(self, ident: str) -> set[str]:
        if ident in self.items:
            return set(self.items[ident].topics)
        if ident in self.lies:
            return set(self.lies[ident].topics)
        return set()

    def rule_topics(self, char_id: str, item_id: str) -> set[str]:
        rule = self.rules.get((char_id, item_id))
        topics = set(self.items[item_id].topics) if item_id in self.items else set()
        if rule:
            topics.update(rule.topics)
        return topics

    def initial_active_lies(self, char_id: str) -> list[str]:
        return [l.id for l in self.lies_by_speaker.get(char_id, []) if l.starts_active]

    def name_of(self, cid: str, chief_name: str = "") -> str:
        if cid == "chief":
            return chief_name or "the Chief"
        return self.characters[cid].name if cid in self.characters else cid

    def first_of(self, cid: str, chief_name: str = "") -> str:
        if cid == "chief":
            return chief_name or "the Chief"
        return self.characters[cid].first_name if cid in self.characters else cid
