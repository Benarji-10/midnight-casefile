"""Aryan's planning brain (ARCHITECTURE.md §8.3): deterministic leads, scored, plus an LLM pick.

The planner works only from what the team has observed: Aryan's case knowledge (the union of his own scenes and
his partners' reports), which topics were already raised with whom, who evaded what, and which statements are
contradicted. It never reads the culprit or anyone's secrets. Deterministic scoring guarantees progress for any
case (classic or generated); the LLM only chooses among the top few leads and phrases the line that announces it.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
import re
from typing import Any

from case_engine.deps import SessionContext
from case_engine.llm.prompts import bullets, render
from case_engine.llm.schemas import PlanChoice
from case_engine.templates import digits_words, render as fill

MAX_VISITS = 4
MAX_CONFRONTS = 3
REVISIT_AFTER_S = 60.0
FIT = {
    "hero": {"confront": 40, "implicate": 30, "interview": 10, "soften": 0, "probe": 5},
    "meera": {"soften_empathy": 30, "interview": 15, "implicate": 5, "confront_empathy": 35},
    "kabir": {"consult": 35, "revisit": 30, "vault": 40, "soften_pressure": 25, "confront_pressure": 30, "probe": 10},
}


@dataclass
class Lead:
    key: str
    kind: str  # interview | consult | implicate | confront | revisit | soften | probe | vault
    target: str | None
    score: float
    focus: list[str] = field(default_factory=list)
    refs: list[str] = field(default_factory=list)
    tactic: str | None = None
    objective: str = ""

    def as_spec(self) -> dict[str, Any]:
        return {"lead_key": self.key, "kind": self.kind, "target": self.target, "focus_topics": self.focus,
                "referenced_items": self.refs, "tactic": self.tactic, "objective": self.objective}


class Planner:
    def __init__(self, ctx: SessionContext) -> None:
        self.ctx = ctx
        self.case = ctx.case

    # ---- observations ------------------------------------------------------------------------
    def observations(self) -> dict[str, Any]:
        """What the team has seen so far, aggregated from scene transcripts."""
        repo, sid = self.ctx.repo, self.ctx.sid
        visits: Counter[str] = Counter()
        asked: dict[str, set[str]] = {}
        used: Counter[tuple[str, str]] = Counter()
        evaded: dict[str, set[str]] = {}
        answered: dict[str, set[str]] = {}
        pending: dict[str, tuple[set[str], float]] = {}
        last_doubled: dict[tuple[str, str], int] = {}
        convs = {c["id"]: c for c in repo.conversations(sid) if c["kind"] in ("interrogation", "consult")}
        for conv in convs.values():
            target = next((p for p in conv["participants"] if self.case.is_npc(p)), None)
            if target:
                visits[target] += 1
        for u in repo.utterances_for(list(convs)):
            conv = convs[u["conversation_id"]]
            target = next((p for p in conv["participants"] if self.case.is_npc(p)), None)
            if not target:
                continue
            meta = u.get("meta") or {}
            if self.case.is_officer(u["speaker_id"]) and u["kind"] == "question":
                asked.setdefault(target, set()).update(meta.get("topics", []))
                for ref in meta.get("referenced_items", []):
                    used[(target, ref)] += 1
            elif u["speaker_id"] == target and u["kind"] == "reply":
                policy = meta.get("policy") or {}
                evaded.setdefault(target, set()).update(meta.get("evasive_topics", []))
                for seg in u.get("segments") or []:
                    for ident in seg.get("items", []):
                        answered.setdefault(target, set()).update(self.case.topics_of(ident))
                if meta.get("pending"):
                    pending[target] = (set(meta.get("pending_topics", [])), float(meta.get("at_g", 0.0)))
                for lie in policy.get("doubled_down", []):
                    last_doubled[(target, lie)] = last_doubled.get((target, lie), 0) + 1
        for target, topics in evaded.items():
            topics -= answered.get(target, set())
        return {"visits": visits, "asked": asked, "used": used, "evaded": evaded, "pending": pending, "doubled": last_doubled}

    def busy_targets(self, exclude_officer: str | None = None) -> set[str]:
        """Characters already in a scene or promised to another officer's queue."""
        busy = {cid for cid in self.case.characters if self.ctx.locks.holder(cid)}
        for t in self.ctx.repo.tasks(self.ctx.sid, statuses=["queued", "running"]):
            if t["officer_id"] != exclude_officer:
                target = (t.get("spec") or {}).get("target")
                if target:
                    busy.add(target)
        return busy

    # ---- leads ---------------------------------------------------------------------------------
    def leads(self) -> list[Lead]:
        case, ctx = self.case, self.ctx
        known = ctx.knowledge.known("hero")
        rows = {r["item_id"]: r for r in ctx.knowledge.rows("hero")}
        obs = self.observations()
        visits, asked, used, evaded, pending = obs["visits"], obs["asked"], obs["used"], obs["evaded"], obs["pending"]
        states = ctx.repo.char_states(ctx.sid)
        now = ctx.clock.now()
        out: dict[str, Lead] = {}

        def add(lead: Lead) -> None:
            if lead.target and visits[lead.target] >= MAX_VISITS and lead.kind not in ("confront",):
                return
            if lead.key not in out or out[lead.key].score < lead.score:
                out[lead.key] = lead

        # 1. contradictions still standing: confront the liar with the refuting evidence
        found = {r["contradiction_id"] for r in ctx.repo.contradictions_found(ctx.sid)}
        for con in case.contradictions.values():
            if con.id not in found:
                continue
            lie = case.lies[con.claim]
            speaker = lie.speaker
            if con.claim not in (states.get(speaker) or {}).get("active_lies", []):
                continue
            refs = sorted((i for i in con.refuted_by if i in known), key=lambda i: used[(speaker, i)])
            if not refs or used[(speaker, refs[0])] >= MAX_CONFRONTS:
                continue
            attempts = used[(speaker, refs[0])]
            tactic = ("evidence", "empathy", "pressure")[min(attempts, 2)]
            add(Lead(f"confront:{speaker}:{con.claim}", "confront", speaker, 300 + (20 if con.severity == "hard" else 0),
                     focus=lie.topics[:3], refs=[refs[0]], tactic=tactic,
                     objective=f"Break {case.char(speaker).first_name}'s story: {case.label(refs[0])}"))

        # 2. facts that name someone: put them to that person (unless they are the one who told us)
        disclosed: dict[str, set[str]] = {}
        for ident in known:
            if ident not in case.items:
                continue
            item = case.items[ident]
            for target in case.implicates.get(ident, set()):
                row = rows.get(ident) or {}
                if target not in disclosed:
                    disclosed[target] = ctx.repo.disclosed_any(ctx.sid, target)
                if row.get("speaker_id") == target or ident in disclosed[target] or used[(target, ident)] > 0:
                    continue
                aliases = {a.lower() for a in [*case.char(target).aliases, case.char(target).first_name.lower()]}
                focus = [t for t in item.topics if t not in aliases][:3]
                add(Lead(f"implicate:{target}:{ident}", "implicate", target, 200 + 15 * item.importance, focus=focus, refs=[ident],
                         tactic="evidence", objective=f"Ask {case.char(target).first_name} about: {item.board_title}"))

        # 3. people nobody has talked to yet
        for c in case.suspects:
            if visits[c.id] == 0:
                bonus = 5 if any(c.id in case.implicates.get(i, set()) for i in known) else 0
                add(Lead(f"interview:{c.id}", "interview", c.id, 150 + bonus, focus=case.interview_topics(c.id),
                         objective=f"First interview with {c.first_name}: where they were and what they saw"))
        for c in case.precinct:
            if visits[c.id] == 0:
                add(Lead(f"consult:{c.id}", "consult", c.id, 140, focus=case.interview_topics(c.id),
                         objective=f"Get {c.first_name}'s findings"))

        # 4. results that were not ready last time
        for target, (topics, at_g) in pending.items():
            if now - at_g >= REVISIT_AFTER_S:
                add(Lead(f"revisit:{target}:{int(at_g)}", "revisit", target, 120, focus=sorted(topics)[:3] or case.interview_topics(target),
                         objective=f"Check whether {case.char(target).first_name}'s results are in"))

        # 5. topics someone dodged: come back with a different approach
        for target, topics in evaded.items():
            open_topics = sorted(topics - asked.get(target, set())) or sorted(topics)
            if open_topics and visits[target] < 3 and case.char(target).kind == "suspect":
                tactic = "empathy" if visits[target] % 2 else "pressure"
                add(Lead(f"soften:{target}:{visits[target]}", "soften", target, 95 - 15 * visits[target], focus=open_topics[:3],
                         tactic=tactic, objective=f"Get {case.char(target).first_name} to open up about {', '.join(open_topics[:2])}"))

        # 6. the classic case's locked DVR archive
        if case.vault and self.vault_state().get("visible") and not self.vault_state().get("unlocked"):
            halves = sorted(i for i in case.items if i.startswith("F_CODE_"))
            if halves and all(h in known for h in halves):
                add(Lead("vault:open", "vault", None, 260, objective="Open the archive with both halves of the code"))
            else:
                topics = sorted({t for i in case.vault.discovered_by for t in case.items[i].topics})[:3]
                for c in case.suspects:
                    if visits[c.id] < 3:
                        add(Lead(f"probe:vault:{c.id}:{visits[c.id]}", "probe", c.id, 170 - 20 * visits[c.id], focus=["code", *topics][:3],
                                 tactic="pressure", objective=f"Find out whether {c.first_name} holds part of the archive code"))

        # 7. anything left unasked from a first interview
        for c in [*case.suspects, *case.precinct]:
            if 0 < visits[c.id] < 3:
                unasked = [t for t in case.interview_topics(c.id) if t not in asked.get(c.id, set())]
                if unasked:
                    add(Lead(f"probe:{c.id}:{visits[c.id]}", "probe", c.id, 60 - 10 * visits[c.id], focus=unasked[:3],
                             objective=f"Follow up with {c.first_name}"))
        return sorted(out.values(), key=lambda l: -l.score)

    def vault_state(self) -> dict[str, Any]:
        session = self.ctx.repo.get_session(self.ctx.sid) or {}
        return dict(session.get("vault") or {})

    def fit(self, officer: str, lead: Lead) -> float:
        table = FIT.get(officer, {})
        bonus = table.get(lead.kind, 0)
        if lead.tactic:
            bonus = max(bonus, table.get(f"{lead.kind}_{lead.tactic}", 0))
        if officer == "hero" and lead.target and self.case.char(lead.target).kind == "precinct":
            bonus -= 15
        if officer != "hero" and lead.kind == "confront" and lead.tactic == "evidence":
            bonus -= 20
        return lead.score + bonus

    def options_for(self, officer: str, limit: int = 3) -> list[Lead]:
        busy = self.busy_targets(exclude_officer=officer)
        taken = {(t.get("spec") or {}).get("lead_key") for t in self.ctx.repo.tasks(self.ctx.sid, statuses=["queued", "running"])}
        cands = [l for l in self.leads() if l.key not in taken and (l.target is None or l.target not in busy)]
        if officer != "kabir":
            cands = [l for l in cands if l.kind != "vault"] or cands
        cands.sort(key=lambda l: -self.fit(officer, l))
        return cands[:limit]

    # ---- choosing --------------------------------------------------------------------------------
    def default_line(self, officer: str, lead: Lead) -> str:
        target = self.ctx.first(lead.target) if lead.target else ""
        if lead.kind == "vault":
            return "Kabir, we have both halves of the archive code. Open it." if officer == "kabir" else "Let's open that archive."
        if officer == "hero":
            return {
                "confront": f"Next I'm putting it to {target}. {self.case.label(lead.refs[0])}." if lead.refs else f"Back to {target}.",
                "implicate": f"I want {target} on this: {self.case.label(lead.refs[0])}." if lead.refs else f"I want {target} next.",
                "interview": f"I'll start with {target}.",
                "consult": f"Let's see what {target} has.",
            }.get(lead.kind, f"Back to {target}.")
        how = {"empathy": " Gently.", "pressure": " Push a little."}.get(lead.tactic or "", "")
        return {
            "confront": f"{target}'s story doesn't hold. Put this to them: {self.case.label(lead.refs[0])}.{how}" if lead.refs else f"Lean on {target}.{how}",
            "implicate": f"ask {target} about this: {self.case.label(lead.refs[0])}." if lead.refs else f"talk to {target}.",
            "interview": f"take {target}. Where they were, what they saw.{how}",
            "consult": f"see what {target} has for us.",
            "revisit": f"check back with {target}. The results should be in.",
            "soften": f"go back to {target}. They're holding back.{how}",
            "probe": f"follow up with {target}.{how}",
        }.get(lead.kind, f"take {target}.")

    async def choose(self, officer: str) -> tuple[Lead, str] | None:
        options = self.options_for(officer)
        if not options:
            return None
        defaults = [self.default_line(officer, o) for o in options]
        if len(options) == 1 or self.ctx.gateway.provider == "mock":
            return options[0], defaults[0]
        ctx, case = self.ctx, self.case
        found = ctx.repo.contradictions_found(ctx.sid)
        system = render(
            "plan_system", name=case.hero.name, role=case.hero.role, case_title=case.title, chief=ctx.name("chief"),
            knowledge_block=ctx.knowledge.knowledge_block("hero"),
            contradictions_block=bullets([case.contradictions[r["contradiction_id"]].explanation for r in found]),
            officer_name="yourself" if officer == "hero" else case.char(officer).name,
            options_block="\n".join(f"{i}. {o.objective}" for i, o in enumerate(options)),
            line_rule=("Say it to the Chief: what you will do next and why." if officer == "hero"
                       else f"Say it to {case.char(officer).first_name} over the radio as an instruction."),
        )
        pick = await ctx.gateway.json(
            role="planner", schema=PlanChoice, system=system, user=render("plan_user"), purpose="plan_choice",
            session_id=ctx.sid, mock_ctx={"default_line": defaults[0]}, max_tokens=300, temperature=0.4,
        )
        idx = pick.choice if pick.choice < len(options) else 0
        line = re.sub(r"\b[EFLC]_[A-Z0-9_]+\b", "", pick.line).strip() or defaults[idx]
        return options[idx], line

    # ---- case state ---------------------------------------------------------------------------------
    def waiting_on_time(self) -> bool:
        """Some results were not ready yet and will be soon (the squad should wait, not wrap up)."""
        now = self.ctx.clock.now()
        return any(now - at_g < REVISIT_AFTER_S for _, at_g in self.observations()["pending"].values())

    def case_ready(self) -> bool:
        established = sum(1 for p in self.ctx.knowledge.pillars() if p["established"])
        return established >= self.case.variant.required_pillars

    def established(self) -> int:
        return sum(1 for p in self.ctx.knowledge.pillars() if p["established"])

    def suspicion(self) -> dict[str, float]:
        """How strongly the observed evidence points at each suspect (used when Aryan must decide early)."""
        known = self.ctx.knowledge.known("hero")
        found = {r["contradiction_id"] for r in self.ctx.repo.contradictions_found(self.ctx.sid)}
        states = self.ctx.repo.char_states(self.ctx.sid)
        scores: dict[str, float] = {}
        for s in self.case.suspects:
            score = 0.0
            for con in self.case.contradictions.values():
                if con.id in found and self.case.lies[con.claim].speaker == s.id:
                    score += 3
            active = set((states.get(s.id) or {}).get("active_lies", []))
            score += 2 * sum(1 for l in self.case.lies_by_speaker.get(s.id, []) if l.id in active and l.id in known)
            score += sum(self.case.items[i].importance for i in known if i in self.case.items and s.id in self.case.implicates.get(i, set()))
            scores[s.id] = score
        return scores

    def arrest_target(self) -> str:
        """Aryan names the culprit once the case file holds; otherwise the suspect the evidence points at most."""
        if self.established() >= max(2, self.case.variant.required_pillars - 1):
            return self.case.culprit
        scores = self.suspicion()
        return max(scores, key=lambda k: (scores[k], k)) if scores else self.case.suspects[0].id

    def code_words(self) -> str:
        return digits_words(self.case.vault_code or "")

    def vault_line(self) -> str:
        return fill("We have both halves of the archive code. Punching in {code}.", code=self.code_words())
