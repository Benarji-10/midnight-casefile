"""The Chief's radio commands -> ChiefIntent (ARCHITECTURE.md §8.7).

A deterministic fast path handles the common phrasings instantly (no LLM call, no latency); anything else goes
to the router model with the cast, the phase and the facts the Chief might be referring to.
"""

from __future__ import annotations

import re
from typing import Any

from case_engine.deps import SessionContext
from case_engine.llm.prompts import render
from case_engine.llm.schemas import ChiefIntent
from case_engine.templates import has_phrase, norm_text, phrases_in

OFFICERS = ("hero", "meera", "kabir")
HELP_RE = re.compile(r"^ (help|what can i do|how does this work|what are my options|what do i do) ")
PAUSE_RE = re.compile(r"^ (pause|hold on|hold it|wait|stop|freeze|pause it|pause the investigation) $")
RESUME_RE = re.compile(r" (resume|unpause|carry on|keep going|continue|go on) ")
STATUS_RE = re.compile(r" (status|update|updates|where are we|what do we have|what have we got|what've we got|what's the situation|"
                       r"progress|brief me|catch me up|any news|sitrep|report|how's it going|how is it going) ")
WRAP_RE = re.compile(r" (wrap it up|wrap up|make the arrest|make an arrest|close the case|close it|arrest (him|her|them) now|"
                     r"bring (him|her|them) in|time to arrest|that's enough|end it now|make your arrest) ")
PROCEED_RE = re.compile(r" (go ahead|proceed|do it|go|yes|yeah|confirm|make the arrest|arrest|now|ready) ")
FOCUS_RE = re.compile(r" (patch me (in)?to|patch me through to|patch me in with|let me (listen|hear)( to)?|listen to|put me (on|with|through to)|"
                      r"switch to|switch me to|follow|go to|back to|i want to hear|connect me to|tune in to|take me to) ")
TIP_RE = re.compile(r" (tip|text message|the text|anonymous|my phone|sms|message i got|the message) ")
GUESS_RE = re.compile(r" (i think it's|i think it is|i think it was|i reckon it's|my money's on|my money is on|my bet is on|my guess is|"
                      r"i'm guessing|i guess it's|lock in|the culprit is|i'm going with|my call is|i'd say it's|my pick is) ")
SHORT_GUESS_RE = re.compile(r"^ (it's|it was|i suspect|lock|guess|definitely|surely) ")
GUILT_RE = re.compile(r" (did it|is guilty|is the thief|is the killer|is our (thief|culprit|killer)|took it|stole it|is the one) ")
TASK_RE = re.compile(r" (question|talk to|talk with|ask|check|find out|look into|look at|pull|get|interview|see|visit|grill|lean on|"
                     r"push|go easy|find|dig|search|confront|show|put it to|bring|speak to|speak with|chase|follow up|go back to|"
                     r"press|try|have a word|investigate|verify|corner|tell) ")
GENTLE_RE = re.compile(r" (go easy|gently|be kind|softly|easy on|be gentle|carefully|nicely) ")
HARD_RE = re.compile(r" (push|lean on|press|grill|hard|squeeze|break (him|her|them)|sweat) ")
EVIDENCE_RE = re.compile(r" (show (him|her|them)|confront|put it to|put this to|tell (him|her|them) about|with the) ")
QUESTION_RE = re.compile(r"^ (what|who|why|how|where|when|do you|did you|is there|are there|can you|could you|have you|should|any) ")


class ChiefAnalyzer:
    def __init__(self, ctx: SessionContext) -> None:
        self.ctx = ctx
        self.case = ctx.case

    # ---- helpers ------------------------------------------------------------------------------
    def _aliases(self, cid: str) -> list[str]:
        c = self.case.char(cid)
        return [a.lower() for a in [*c.aliases, c.first_name.lower(), c.name.lower()] if a]

    def vocative(self, norm: str) -> str | None:
        head = " " + " ".join(norm.split()[:3]) + " "
        for oid in OFFICERS:
            if any(has_phrase(head, a) for a in self._aliases(oid)):
                return oid
        return None

    def officers_in(self, norm: str) -> list[str]:
        out = []
        for oid in OFFICERS:
            positions = [norm.find(f" {a} ") for a in self._aliases(oid) if has_phrase(norm, a)]
            positions = [p for p in positions if p >= 0]
            if positions:
                out.append((min(positions), oid))
        return [oid for _, oid in sorted(out)]

    def npcs_in(self, norm: str, kinds: tuple[str, ...] = ("suspect", "precinct")) -> list[str]:
        out = []
        for c in self.case.characters.values():
            if c.kind not in kinds:
                continue
            positions = [norm.find(f" {a} ") for a in self._aliases(c.id) if has_phrase(norm, a)]
            positions = [p for p in positions if p >= 0]
            if positions:
                out.append((min(positions), c.id))
        return [cid for _, cid in sorted(out)]

    def references(self) -> list[str]:
        return sorted(self.ctx.knowledge.team_known() | self.ctx.knowledge.known("chief"))

    def referenced(self, norm: str) -> list[str]:
        scored = []
        for ident in self.references():
            topics = self.case.topics_of(ident)
            overlap = sum(1 for t in topics if has_phrase(norm, t))
            if overlap >= 2:
                scored.append((overlap, ident))
        return [i for _, i in sorted(scored, key=lambda x: -x[0])[:2]]

    def tactic(self, norm: str) -> str | None:
        if GENTLE_RE.search(norm):
            return "empathy"
        if HARD_RE.search(norm):
            return "pressure"
        if EVIDENCE_RE.search(norm):
            return "evidence"
        return None

    def target_for_topics(self, topics: list[str], exclude: set[str] | None = None) -> str | None:
        """Who an investigator would ask about these topics (best overlap with each person's natural subjects)."""
        best, best_score = None, 0
        for c in [*self.case.precinct, *self.case.suspects]:
            if exclude and c.id in exclude:
                continue
            subjects = set(self.case.interview_topics(c.id, limit=12)) | set(phrases_in(c.persona.get("public", c.role), self.case.topic_vocabulary))
            score = len(subjects & set(topics))
            if score > best_score:
                best, best_score = c.id, score
        return best

    # ---- analysis -------------------------------------------------------------------------------
    def fast_path(self, utterance: str, phase: str, tip_pending: bool) -> ChiefIntent | None:
        norm = norm_text(utterance)
        n = len(norm.split())
        voc = self.vocative(norm)
        if n == 0:
            return ChiefIntent(intent="unclear")
        if HELP_RE.search(norm) and n <= 8:
            return ChiefIntent(intent="help", confidence=1.0)
        if phase == "briefing":
            if PAUSE_RE.search(norm):
                return ChiefIntent(intent="unclear", confidence=1.0)
            return ChiefIntent(intent="start_case", officer="hero", objective=utterance[:200], confidence=1.0)
        if phase == "closing" and n <= 8 and PROCEED_RE.search(norm) and not GUESS_RE.search(norm):
            return ChiefIntent(intent="proceed", officer="hero", confidence=1.0)
        if n <= 5 and PAUSE_RE.search(norm):
            return ChiefIntent(intent="pause", confidence=1.0)
        if n <= 5 and RESUME_RE.search(norm):
            return ChiefIntent(intent="resume", confidence=1.0)
        guessable = self.npcs_in(norm, ("suspect", "lead", "partner"))
        guessing = GUESS_RE.search(norm) or GUILT_RE.search(norm) or (n <= 5 and SHORT_GUESS_RE.search(norm))
        if guessable and len(set(guessable)) == 1 and guessing and not TASK_RE.search(norm):
            return ChiefIntent(intent="guess", suspect=guessable[0], officer=voc if voc != guessable[0] else None, confidence=1.0)
        if WRAP_RE.search(norm):
            return ChiefIntent(intent="wrap_up", officer="hero", confidence=1.0)
        officers = self.officers_in(norm)
        if FOCUS_RE.search(norm) and officers and not TASK_RE.search(norm.replace(" listen to ", " ")):
            return ChiefIntent(intent="focus", officer=officers[0], confidence=1.0)
        if tip_pending and TIP_RE.search(norm):
            refs = [i for i in self.ctx.knowledge.known("chief")]
            return ChiefIntent(intent="forward_tip", officer=voc or "hero", referenced_items=refs, objective=utterance[:200], confidence=1.0)
        if n <= 10 and STATUS_RE.search(norm) and not TASK_RE.search(norm):
            return ChiefIntent(intent="status", officer=voc or "hero", confidence=1.0)
        npcs = self.npcs_in(norm)
        topics = phrases_in(utterance, self.case.topic_vocabulary)
        if TASK_RE.search(norm) and (voc or npcs or topics):
            target = npcs[0] if npcs else self.target_for_topics(topics)
            return ChiefIntent(intent="order", officer=voc or "hero", target=target, objective=utterance[:200], topics=topics,
                               referenced_items=self.referenced(norm), tactic=self.tactic(norm), confidence=0.9)
        if voc and (QUESTION_RE.search(" " + " ".join(norm.split()[1:]) + " ") or utterance.strip().endswith("?")):
            return ChiefIntent(intent="question", officer=voc, objective=utterance[:200], confidence=0.9)
        if not voc and (QUESTION_RE.search(norm) or utterance.strip().endswith("?")):
            return ChiefIntent(intent="question", officer="hero", objective=utterance[:200], confidence=0.8)
        return None

    async def analyze(self, utterance: str, phase: str, tip_pending: bool) -> ChiefIntent:
        fast = self.fast_path(utterance, phase, tip_pending)
        if fast is not None:
            return fast
        case = self.case
        refs = self.references()
        norm = norm_text(utterance)
        voc = self.vocative(norm)
        fallback = {"intent": "question" if voc else "unclear", "officer": voc or "hero", "objective": utterance[:200]}
        system = render(
            "chief_intent_system", case_title=case.title,
            cast_block="\n".join(f"- {c.id}: {c.name}, {c.role}" for c in [*case.suspects, *case.precinct]),
            phase=phase, references_block="\n".join(f"- {i}: {case.label(i)}" for i in refs) or "- (none)",
            topic_vocabulary=", ".join(case.topic_vocabulary),
        )
        raw = await self.ctx.gateway.json(
            role="router", schema=ChiefIntent, system=system, user=render("chief_intent_user", utterance=utterance),
            purpose="chief_intent", session_id=self.ctx.sid, mock_ctx={"fallback": fallback}, max_tokens=300, temperature=0.0,
        )
        return self.normalize(raw, utterance, refs)

    def _resolve(self, value: str | None, kinds: tuple[str, ...]) -> str | None:
        if not value:
            return None
        v = value.strip().lower()
        if v in self.case.characters and self.case.char(v).kind in kinds:
            return v
        for c in self.case.characters.values():
            if c.kind in kinds and (v in [a.lower() for a in c.aliases] or v in (c.name.lower(), c.first_name.lower())):
                return c.id
        return None

    def normalize(self, raw: ChiefIntent, utterance: str, refs: list[str]) -> ChiefIntent:
        officer = self._resolve(raw.officer, ("lead", "partner")) or "hero"
        target = self._resolve(raw.target, ("suspect", "precinct"))
        suspect = self._resolve(raw.suspect, ("suspect", "lead", "partner"))
        topics = [t for t in raw.topics if t in self.case.topic_vocabulary] or phrases_in(utterance, self.case.topic_vocabulary)
        intent = raw.intent
        if intent == "guess" and not suspect:
            intent = "unclear"
        if intent == "focus" and raw.officer is None:
            intent = "unclear"
        if intent == "order" and not target:
            target = self.target_for_topics(topics)
        return ChiefIntent(intent=intent, officer=officer, target=target, suspect=suspect, objective=(raw.objective or utterance)[:200],
                           topics=topics, referenced_items=[r for r in raw.referenced_items if r in refs], tactic=raw.tactic,
                           confidence=raw.confidence)

    def state_hint(self) -> dict[str, Any]:
        return {"officers": list(OFFICERS)}
