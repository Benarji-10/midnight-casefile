"""Blueprint -> CaseFile (ARCHITECTURE.md §6). Every reference the compiler emits is one it created, so the
result is structurally valid by construction; the validator and a headless investigation then check solvability."""

from __future__ import annotations

import random
import re
from typing import Any

from case_engine.case_validator import validate_case
from case_engine.casegen.blueprint import Blueprint, BpClue, BpLie, BpPerson
from case_engine.models import (
    BreakCondition, CaseFile, CharacterDef, ContradictionDef, ItemDef, KnowledgeRule, LieDef, OnBreak, PillarDef, Psych, SimVoice,
    Squad, TipDef, TipTrigger, VariantDef, VoiceSpec,
)

RESERVED_IDS = {"hero", "meera", "kabir", "control", "chief"}
TITLES = {"inspector", "sub-inspector", "constable", "dr", "doctor", "officer", "detective", "mr", "mrs", "ms", "miss", "prof",
          "professor", "sir", "madam", "captain", "colonel", "major", "shri", "smt", "sergeant", "head"}
STOPWORDS = {"the", "and", "with", "from", "that", "this", "into", "onto", "their", "there", "were", "was", "for", "has", "had",
             "his", "her", "its", "who", "what", "when", "where", "which", "about", "after", "before", "night"}
ALIBI_TOPICS = ["where", "alibi", "night"]
PSYCH = {
    "calm": Psych(stress=20, trust=40, composure=0.7, susceptibility={"pressure": 0.9}),
    "nervous": Psych(stress=40, trust=35, composure=0.3, susceptibility={"pressure": 1.3, "empathy": 1.2}),
    "proud": Psych(stress=25, trust=25, composure=0.75, susceptibility={"pressure": 0.8, "rapport": 1.2, "evidence": 1.2}),
    "hostile": Psych(stress=35, trust=15, composure=0.6, susceptibility={"pressure": 1.1, "empathy": 0.8}),
    "friendly": Psych(stress=15, trust=55, composure=0.5, susceptibility={"empathy": 1.2, "rapport": 1.2}),
}
SIM_VOICES = {
    "female": [(1.12, 1.0), (0.96, 0.95), (1.2, 1.06), (1.04, 1.1)],
    "male": [(0.82, 0.95), (1.0, 1.05), (0.9, 0.9), (1.1, 1.0)],
}
SLOTS = ["en-US", "en-GB", "en-AU", "en-IN"]
PILLAR_LABELS = {"presence": "{name} was there when it happened", "means": "{name} had the means", "motive": "{name} had a reason",
                 "identity": "The evidence singles out {name}"}
TIME_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")


class CompileError(ValueError):
    def __init__(self, errors: list[str]) -> None:
        super().__init__("; ".join(errors))
        self.errors = errors


def first_name(name: str) -> str:
    words = [w for w in name.replace(".", "").split() if w]
    for w in words:
        if w.lower() not in TITLES:
            return w
    return words[-1] if words else "someone"


def slug(text: str, upper: bool = False, max_words: int = 3) -> str:
    text = re.sub(r"['’]s\b", "", text)
    words = [w for w in re.findall(r"[A-Za-z0-9]+", text) if w.lower() not in STOPWORDS][:max_words] or ["X"]
    out = "_".join(words)
    return out.upper() if upper else out.lower()


def _story_time(value: str | None) -> str | None:
    if not value:
        return None
    m = TIME_RE.match(value.strip())
    return f"{int(m.group(1)):02d}:{m.group(2)}" if m else None


def _topics(topics: list[str], fallback_text: str, extra: list[str] | None = None) -> list[str]:
    out: list[str] = []
    for t in [*topics, *(extra or [])]:
        t = re.sub(r"[^a-z0-9:' ]+", " ", t.lower()).strip()
        t = re.sub(r"\s+", " ", t)
        if t and t not in out and len(t) <= 30:
            out.append(t)
    for w in re.findall(r"[a-z]+", fallback_text.lower()):
        if len(out) >= 2:
            break
        if len(w) >= 4 and w not in STOPWORDS and w not in out:
            out.append(w)
    return out[:8]


def compile_blueprint(bp: Blueprint, squad: Squad, case_id: str, theme: str = "") -> CaseFile:
    errors: list[str] = []
    rng = random.Random(case_id)
    suspects = [p for p in bp.suspects if p.key][:4]
    experts = [p for p in bp.experts if p.key][:2]
    if len(suspects) < 3:
        errors.append(f"need 3 or 4 suspects, got {len(suspects)}")
    if not experts:
        errors.append("need at least one expert")
    if bp.culprit not in {p.key for p in suspects}:
        errors.append(f"culprit {bp.culprit!r} is not one of the suspects")
    if errors:
        raise CompileError(errors)

    # ---- people -----------------------------------------------------------------------------------
    people: dict[str, BpPerson] = {p.key: p for p in [*suspects, *experts]}
    ids: dict[str, str] = {}
    used: set[str] = set(RESERVED_IDS)
    for p in [*suspects, *experts]:
        base = slug(first_name(p.name)) or p.key.lower()
        cid = base if base not in used else f"{base}{len(used)}"
        used.add(cid)
        ids[p.key] = cid
    culprit = ids[bp.culprit]
    first = {k: first_name(people[k].name) for k in people}

    # ---- clues -> items -----------------------------------------------------------------------------
    valid_holders = set(people) | {"BRIEFING", "TIP"}
    clues: dict[str, BpClue] = {}
    for c in bp.clues:
        if c.key and c.key not in clues and c.holder in valid_holders and c.text.strip():
            clues[c.key] = c
    tip_key = bp.tip if bp.tip in clues and clues[bp.tip].holder == "TIP" else next((k for k, c in clues.items() if c.holder == "TIP"), None)
    clues = {k: c for k, c in clues.items() if c.holder != "TIP" or k == tip_key}
    item_ids: dict[str, str] = {}
    used_items: set[str] = set()
    for k, c in clues.items():
        base = ("E_" if c.kind == "evidence" else "F_") + slug(c.title, upper=True)
        iid = base if base not in used_items else f"{base}_{len(used_items)}"
        used_items.add(iid)
        item_ids[k] = iid
    topics_by_clue: dict[str, list[str]] = {k: _topics(c.topics, f"{c.title} {c.text}") for k, c in clues.items()}

    # ---- lies (fixed up so confrontations connect) ---------------------------------------------------
    lies: list[tuple[BpLie, str, list[str], list[str], list[str]]] = []
    lie_counter: dict[str, int] = {}
    for lie in bp.lies:
        if lie.speaker not in {p.key for p in suspects} or not lie.spoken.strip():
            continue
        broken = [k for k in lie.broken_by if k in clues and clues[k].holder != lie.speaker]
        if not broken:
            continue
        own = {k for k, c in clues.items() if c.holder == lie.speaker}
        hides = [k for k in lie.hides if k in own]
        reveals = [k for k in lie.reveals if k in own] or list(hides)
        speaker_first = first[lie.speaker].lower()
        for k in broken:
            text_norm = f" {clues[k].text.lower()} "
            if speaker_first not in topics_by_clue[k] and f" {speaker_first} " not in re.sub(r"[^a-z0-9 ]", " ", text_norm):
                topics_by_clue[k] = [*topics_by_clue[k], speaker_first][:8]
        lie_topics = _topics(lie.topics, lie.claim, ALIBI_TOPICS if re.search(r"\b(where|home|left|night|at the|was at|never)\b", lie.claim.lower()) else None)
        for k in broken:
            if not set(lie_topics) & set(topics_by_clue[k]):
                lie_topics = [*lie_topics, topics_by_clue[k][0]][:8]
        n = lie_counter.get(lie.speaker, 0) + 1
        lie_counter[lie.speaker] = n
        lie_id = f"L_{slug(first[lie.speaker], upper=True)}_{n}"
        lies.append((lie, lie_id, broken, hides, reveals))
        lie.topics = lie_topics
    if not any(l.speaker == bp.culprit for l, *_ in lies):
        raise CompileError([f"the culprit ({bp.culprit}) needs a lie that someone else's clue disproves"])

    hidden_by: dict[str, list[str]] = {}
    for lie, lie_id, _, hides, reveals in lies:
        for k in {*hides, *reveals}:
            hidden_by.setdefault(k, []).append(lie_id)

    # ---- items ---------------------------------------------------------------------------------------
    items: list[ItemDef] = []
    for k, c in clues.items():
        items.append(ItemDef(id=item_ids[k], kind=c.kind, text=c.text.strip(), board_title=c.title.strip()[:60], category=c.category,
                             topics=topics_by_clue[k], story_time=_story_time(c.time), importance=c.importance))
    guilt_id = f"F_{slug(first[bp.culprit], upper=True)}_GUILT"
    items.append(ItemDef(
        id=guilt_id, kind="fact", text=bp.guilt.strip() or f"{people[bp.culprit].name} committed the crime.", board_title="What really happened",
        category="means", topics=["confession", "truth", "did it"], importance=3,
        leak_patterns=[r"\bI (?:did it|took it|stole|killed|was the one|planned it)\b", r"\bit was me\b", r"\bI confess\b"],
    ))
    briefing_items = [item_ids[k] for k, c in clues.items() if c.holder == "BRIEFING"]
    if not briefing_items:
        items.append(ItemDef(id="F_CRIME", kind="fact", text=bp.crime.strip(), board_title="The crime", category="timeline",
                             topics=_topics([], bp.crime), story_time=_story_time(bp.crime_time), importance=1))
        briefing_items = ["F_CRIME"]

    # ---- characters --------------------------------------------------------------------------------
    keys = ["1", "2", "3", "4"]
    order = list(suspects)
    rng.shuffle(order)
    characters: list[CharacterDef] = []
    voice_count = {"female": 0, "male": 0}
    available_after_used = False
    for idx, p in enumerate([*order, *experts]):
        cid = ids[p.key]
        is_suspect = p in suspects
        variants = SIM_VOICES[p.gender]
        pitch, rate = variants[voice_count[p.gender] % len(variants)]
        voice_count[p.gender] += 1
        name_parts = [w.lower() for w in re.findall(r"[A-Za-z]+", p.name) if w.lower() not in TITLES]
        aliases = []
        for a in [first[p.key].lower(), " ".join(name_parts), name_parts[-1] if name_parts else ""]:
            if a and len(a) >= 3 and a not in aliases:
                aliases.append(a)
        rules: list[KnowledgeRule] = []
        for k, c in clues.items():
            if c.holder != p.key:
                continue
            spoken_line = (c.spoken or c.text).strip()
            if not is_suspect:
                after = None
                if c.kind == "evidence" and c.category in ("means", "identity") and not available_after_used:
                    after, available_after_used = 90, True
                rules.append(KnowledgeRule(item=item_ids[k], level="free", available_after_s=after, spoken=spoken_line))
            elif k in hidden_by:
                rules.append(KnowledgeRule(item=item_ids[k], level="secret", requires_broken=hidden_by[k][:1], spoken=spoken_line))
            elif c.access == "guarded":
                rules.append(KnowledgeRule(item=item_ids[k], level="guarded", trust_gte=45, stress_gte=60, spoken=spoken_line))
            elif c.access == "secret":
                rules.append(KnowledgeRule(item=item_ids[k], level="secret", trust_gte=70, stress_gte=80, spoken=spoken_line))
            else:
                rules.append(KnowledgeRule(item=item_ids[k], level="free", spoken=spoken_line))
        if cid == culprit:
            rules.append(KnowledgeRule(item=guilt_id, level="never"))
        persona: dict[str, Any] = {
            "bio": p.bio, "public": p.public, "speech_style": p.speech_style or "Plain and direct.",
            "greeting": p.greeting or f"{p.name}. What is this about?", "greeting_again": "You again. What now?",
            "deflections": [p.deflection or "I don't know anything about that."],
            "refusal_line": "I'm not saying another word without a lawyer.",
        }
        if is_suspect:
            persona["wrong_accusation_line"] = "You've got the wrong person. I didn't do this."
        else:
            persona["not_ready_line"] = "Results aren't back yet. Give the lab a couple of minutes."
        psych = PSYCH[p.temperament].model_copy(deep=True)
        if not is_suspect:
            psych = Psych(stress=10, trust=70, composure=0.9)
        characters.append(CharacterDef(
            id=cid, name=p.name.strip(), role=p.role.strip(), kind="suspect" if is_suspect else "precinct",
            dtmf=keys[order.index(p)] if is_suspect else None, aliases=aliases,
            voice=VoiceSpec(elevenlabs="SET_VOICE_ID-v4", lang_slot=SLOTS[idx % len(SLOTS)],  # type: ignore[arg-type]
                            sim=SimVoice(gender=p.gender, lang="en-IN", pitch=pitch, rate=rate)),
            persona=persona, psych=psych, knowledge=rules,
        ))

    # ---- lies and contradictions -----------------------------------------------------------------------
    lie_defs: list[LieDef] = []
    contradictions: list[ContradictionDef] = []
    for lie, lie_id, broken, hides, reveals in lies:
        lie_defs.append(LieDef(
            id=lie_id, speaker=ids[lie.speaker], text=lie.claim.strip(), spoken=lie.spoken.strip(), topics=lie.topics,
            covers=[item_ids[k] for k in hides], broken_by=[item_ids[k] for k in broken], break_condition=BreakCondition(),
            on_break=OnBreak(stress=20, trust=-5, reveals=[item_ids[k] for k in reveals]),
        ))
        titles = "; ".join(clues[k].title for k in broken)
        contradictions.append(ContradictionDef(
            id="C_" + lie_id[2:], claim=lie_id, refuted_by=[item_ids[k] for k in broken], severity="hard",
            explanation=f"{first[lie.speaker]} says: {lie.claim.strip().rstrip('.')}. But: {titles}.",
        ))

    # ---- pillars, tip, endings ------------------------------------------------------------------------
    pillars: list[PillarDef] = []
    for pid in ("presence", "means", "motive", "identity"):
        combos = [[item_ids[k]] for k, c in clues.items() if c.pillar == pid]
        if combos:
            pillars.append(PillarDef(id=pid, label=PILLAR_LABELS[pid].format(name=first[bp.culprit]), any_of=combos))  # type: ignore[arg-type]
    if len(pillars) < 2:
        raise CompileError([f"the culprit is only provable on {len(pillars)} pillar(s); tag clues for at least three"])
    tip = None
    if tip_key:
        tip = TipDef(item=item_ids[tip_key], sms_body=(bp.tip_sms or f"Anonymous: {clues[tip_key].text}").strip()[:300],
                     trigger=TipTrigger(hero_items_gte=6, elapsed_s_gte=240))
    confession = [l.strip() for l in bp.confession if l.strip()][:4] or ["Fine. It was me."]
    endings = {
        "correct_strong": {"speaker": culprit, "mode": "llm_confession", "must_mention": [guilt_id], "fallback": confession,
                           "wrap_up": {"speaker": "meera", "line": "It's over, {hero_first}. Good work, all of you."}},
        "correct_weak": {"speaker": culprit, "lines": ["You can't prove any of this, Inspector.", "I want my lawyer."],
                         "wrap_up": {"speaker": "kabir", "line": "It's the right person, boss, but a judge will want more than this."}},
        "wrong": {"wrap_up": {"speaker": "kabir", "line": "{hero_first}, this doesn't add up. I think we've got the wrong person."}},
        "control_close": "Case file closed. The full timeline is on your board.",
    }
    briefing = bp.briefing.strip()
    if "{address}" not in briefing:
        briefing = "{address}, Inspector Aryan Sen. " + briefing
    if "word" not in briefing.lower():
        briefing += " Meera and Kabir are with me. Give us the word and we'll start."
    variant = VariantDef(
        id="A", culprit=culprit, required_pillars=min(3, len(pillars)), pillars=pillars, tip=tip,
        timeline_truth=[{"time": _story_time(t.time) or t.time.strip(), "text": t.text.strip()} for t in bp.timeline if t.text.strip()],
        endings=endings,
    )
    case = CaseFile(
        id=case_id, title=bp.title.strip()[:80], tagline=bp.tagline.strip()[:160],
        setting={"location": bp.location, "night_of": bp.date, "crime_time": _story_time(bp.crime_time) or bp.crime_time, "crime": bp.crime},
        briefing={"greeting": briefing, "items": briefing_items},
        characters=characters, items=items, lies=lie_defs, contradictions=contradictions, vault=None, variants=[variant],
        source="generated", theme=theme[:200],
    )
    report = validate_case(case, squad, variant)
    if not report.ok:
        raise CompileError(report.errors)
    return case
