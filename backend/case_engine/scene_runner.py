"""Scenes (ARCHITECTURE.md §8.5): officer <-> NPC interviews, radio exchanges, whispers and debriefs.

Every line is committed in-world the moment it is generated (knowledge, disclosures, NPC state), then performed
on the stage. The next line is generated while the current one is being performed (one-line lookahead), so LLM
latency hides behind speech. Clue events for the board fire when the line that revealed them finishes.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import random
import re
from typing import Any

from case_engine.contradictions import whisper_candidate
from case_engine.deps import SessionContext
from case_engine.llm.prompts import bullets, render
from case_engine.llm.schemas import Debrief, OfficerTurn, Segment
from case_engine.models import TACTICS
from case_engine.npc_graph import NpcTurnResult, Perception
from case_engine.stage import Line, Stage
from case_engine.templates import NPC_GENERIC, OFFICER, phrases_in, render as fill, spoken, split_leading_tag
from persistence.repo import now_iso

WHISPER_COOLDOWN_S = 60.0
ID_RE = re.compile(r"\b[EFLC]_[A-Z0-9_]+\b")
MAX_TURNS = {"interview": 6, "confront": 4, "implicate": 4, "consult": 4, "revisit": 3, "soften": 5, "probe": 4, "chief": 5}


@dataclass
class Finding:
    id: str
    kind: str  # "item" | "claim"
    source_id: str
    quote: str


@dataclass
class SceneResult:
    scene_id: str
    findings: list[Finding] = field(default_factory=list)
    turns: int = 0
    ended: str = ""


def clean_text(text: str) -> str:
    return spoken(ID_RE.sub("", split_leading_tag(text)[1])).strip()


class SceneRunner:
    def __init__(self, ctx: SessionContext, stage: Stage) -> None:
        self.ctx = ctx
        self.case = ctx.case
        self.stage = stage
        self.whisper_ready_at: dict[str, float] = {}
        self._rng = random.Random(ctx.sid)

    # ---- primitives -------------------------------------------------------------------------------
    def seg(self, text: str, items: list[str] | None = None, claims: list[str] | None = None, tag: str | None = None) -> Segment:
        lead, body = split_leading_tag(text)
        return Segment(text=spoken(body), items=items or [], claims=claims or [], tag=tag or lead)

    async def open_scene(self, kind: str, thread: str, participants: list[str], title: str, task_id: str | None = None) -> dict[str, Any]:
        scene = self.ctx.repo.create_conversation(self.ctx.sid, kind, thread, participants, title=title, task_id=task_id)
        await self.stage.scene_started(scene)
        return scene

    async def close_scene(self, scene: dict[str, Any], summary: str = "") -> None:
        self.ctx.repo.update_conversation(scene["id"], status="closed", ended_at=now_iso(), summary=summary or None)
        await self.stage.scene_ended(self.ctx.repo.conversation(scene["id"]) or scene)

    def commit(self, scene: dict[str, Any], speaker: str, addressee: str | None, kind: str, segments: list[Segment], *,
               tactic: str | None = None, meta: dict[str, Any] | None = None, learners: dict[str, str] | None = None,
               chief_channel: bool = False) -> Line:
        ctx, case = self.ctx, self.case
        segments = [s for s in segments if s.text.strip()]
        text = " ".join(s.text for s in segments)
        before = ctx.knowledge.team_known()
        utt = ctx.repo.add_utterance(ctx.sid, scene["id"], speaker, kind, text, [s.model_dump() for s in segments],
                                     addressee_id=addressee, tactic=tactic, meta=meta or {})
        ctx.memory.add(speaker, "said", f"You said: {text}", counterpart=addressee, conversation_id=scene["id"], utterance_id=utt["id"])
        for p in scene["participants"]:
            if p != speaker:
                ctx.memory.add(p, "heard", f"{ctx.name(speaker)}: {text}", counterpart=speaker, conversation_id=scene["id"],
                               utterance_id=utt["id"])
        for holder, source in (learners or {}).items():
            for s in segments:
                for ident in [*s.items, *s.claims]:
                    if ident in case.items or ident in case.lies:
                        ctx.knowledge.learn(holder, ident, source, source_ref=f"utt:{utt['id']}", speaker_id=speaker)
        after = ctx.knowledge.team_known() if learners else before
        team_new: list[str] = []
        for s in segments:
            for ident in [*s.items, *s.claims]:
                if ident in after and ident not in before and ident not in team_new:
                    team_new.append(ident)
        return Line(utt["id"], scene["id"], scene["thread_id"], speaker, addressee, kind, segments, team_new=team_new,
                    chief_channel=chief_channel)

    async def say(self, scene: dict[str, Any], speaker: str, addressee: str | None, kind: str, segments: list[Segment], **kw: Any) -> Line:
        line = self.commit(scene, speaker, addressee, kind, segments, **kw)
        if line.segments:
            await self.stage.perform(line)
        return line

    async def _await(self, task: asyncio.Task, thread: str, speaker: str) -> Any:
        if task.done():
            return task.result()
        await self.stage.thinking(thread, speaker, True)
        try:
            return await task
        finally:
            await self.stage.thinking(thread, speaker, False)

    def visits(self, target: str) -> int:
        return sum(1 for c in self.ctx.repo.conversations(self.ctx.sid) if c["kind"] in ("interrogation", "consult")
                   and target in c["participants"])

    # ---- interview ----------------------------------------------------------------------------------
    async def interview(self, task_id: str, officer: str, target: str, spec: dict[str, Any], *, chief_order: str = "") -> SceneResult:
        ctx, case = self.ctx, self.case
        tchar = case.char(target)
        first_visit = self.visits(target) == 0
        kind = "consult" if tchar.kind == "precinct" else "interrogation"
        scene = await self.open_scene(kind, officer, [officer, target], f"{ctx.first(officer)} with {tchar.name}", task_id)
        result = SceneResult(scene["id"])
        max_turns = max(1, min(MAX_TURNS.get(spec.get("kind") or "interview", 5), ctx.settings.game_scene_max_turns))
        refs: list[str] = [r for r in spec.get("referenced_items", []) if ctx.knowledge.knows(officer, r)]
        persona = tchar.persona
        greeting = persona.get("greeting") if first_visit else persona.get("greeting_again")
        greeting = greeting or (NPC_GENERIC["greeting"] if first_visit else NPC_GENERIC["greeting_again"])
        await self.say(scene, target, officer, "greeting", [self.seg(fill(greeting, name=tchar.name, partner=ctx.first(officer),
                                                                          officer=ctx.first(officer)))])
        history: list[dict[str, Any]] = []
        q_task: asyncio.Task | None = asyncio.create_task(
            self.officer_question(scene, officer, target, spec, history, result.findings, refs, 1, max_turns, first_visit, chief_order))
        no_new = 0
        try:
            for turn in range(1, max_turns + 1):
                assert q_task is not None
                q: OfficerTurn = await self._await(q_task, officer, officer)
                q_task = None
                if q.end_conversation and turn > 1:
                    result.ended = "done"
                    break
                q_text = clean_text(q.utterance) or f"Anything else you can tell me, {tchar.first_name}?"
                q_line = self.commit(scene, officer, target, "question", [Segment(text=q_text, items=q.referenced_items)],
                                     tactic=q.tactic, meta={"topics": q.topics, "referenced_items": q.referenced_items})
                history.append({"topics": q.topics, "referenced_items": q.referenced_items})
                a_task = asyncio.create_task(self.npc_answer(officer, target, q_text, q))
                await self.stage.perform(q_line)
                npc: NpcTurnResult = await self._await(a_task, officer, target)
                a_line, new = self.commit_answer(scene, officer, target, npc)
                result.findings.extend(new)
                result.turns = turn
                whisper = self.prepare_whisper(scene, officer, [c for s in a_line.segments for c in s.claims], refs)
                no_new = 0 if new else no_new + 1
                stop = ""
                if npc.refused:
                    stop = "refused"
                elif no_new >= 2:
                    stop = "dry"
                elif self.stage.preempt_requested(officer):
                    stop = "preempted"
                elif turn == max_turns:
                    stop = "max_turns"
                if not stop:
                    q_task = asyncio.create_task(self.officer_question(
                        scene, officer, target, spec, history, result.findings, refs, turn + 1, max_turns, first_visit, chief_order))
                await self.stage.perform(a_line)
                if whisper is not None:
                    await self.stage.perform(whisper)
                if stop:
                    result.ended = stop
                    break
            closing = {"preempted": OFFICER["scene_preempt"], "refused": OFFICER["scene_refused"]}.get(result.ended, OFFICER["scene_close"])
            await self.say(scene, officer, target, "closing", [self.seg(closing)])
        finally:
            if q_task is not None and not q_task.done():
                q_task.cancel()
        if officer == "hero" and result.findings:
            aside = await self.debrief("hero", "chief", f"questioning {tchar.name}", result.findings, tchar.first_name)
            if aside.spoken:
                await self.say(scene, "hero", "chief", "aside", aside.spoken)
        await self.close_scene(scene, "; ".join(case.label(f.id) for f in result.findings[:4]))
        return result

    async def officer_question(self, scene: dict[str, Any], officer: str, target: str, spec: dict[str, Any],
                               history: list[dict[str, Any]], findings: list[Finding], refs: list[str], turn: int,
                               max_turns: int, first_visit: bool, chief_order: str) -> OfficerTurn:
        ctx, case = self.ctx, self.case
        ochar, tchar = case.char(officer), case.char(target)
        vocab = case.topic_vocabulary
        known_rows = ctx.knowledge.rows(officer)
        known = [{"id": r["item_id"], "kind": "claim" if r["item_type"] == "claim" else "item",
                  "topics": sorted(case.topics_of(r["item_id"])), "title": case.label(r["item_id"]),
                  "text": case.items[r["item_id"]].text if r["item_id"] in case.items else case.lies[r["item_id"]].text,
                  "importance": case.items[r["item_id"]].importance if r["item_id"] in case.items else 1}
                 for r in known_rows]
        focus = [t for t in spec.get("focus_topics", []) if t in vocab] or case.interview_topics(target)
        tactic_hint = spec.get("tactic") or None
        utts = ctx.repo.utterances(scene["id"])[-10:]
        transcript = "\n".join(f"{ctx.name(u['speaker_id'])}: {u['text_full']}" for u in utts) or "(no one has spoken yet)"
        persona = ochar.persona
        system = render(
            "officer_turn_system", name=ochar.name, role=ochar.role, case_title=case.title, target_name=tchar.name,
            target_role=tchar.role, bio=persona.get("bio", ""), interrogation_style=persona.get("interrogation_style", ""),
            speech_style=persona.get("speech_style", ""), purpose=spec.get("objective") or "Find out what they know.",
            chief_order=f"Your commanding officer ordered: \"{chief_order}\"" if chief_order else "",
            focus_topics=", ".join(focus) or "(anything relevant)", knowledge_block=ctx.knowledge.knowledge_block(officer),
            preferred_tactics=", ".join(ochar.preferred_tactics) or "neutral", tactic_hint=tactic_hint or "your usual style",
            topic_vocabulary=", ".join(vocab),
        )
        user = render("officer_turn_user", transcript_block=transcript, target_name=tchar.first_name,
                      findings_block=bullets([case.label(f.id) for f in findings]), turn=turn, max_turns=max_turns)
        intro = f"I'm {ochar.name}." if first_visit else ""
        pt = await ctx.gateway.json(
            role="dialogue", schema=OfficerTurn, system=system, user=user, purpose="officer_turn", session_id=ctx.sid,
            mock_ctx={"target_first": tchar.first_name, "target_kind": tchar.kind, "focus_topics": focus,
                      "public_topics": phrases_in(tchar.persona.get("public", tchar.role), vocab),
                      "preferred_tactics": ochar.preferred_tactics, "style_hint": tactic_hint, "known": known,
                      "refs": list(refs), "history": list(history), "turn": turn, "max_turns": max_turns, "intro": intro},
            max_tokens=240, temperature=0.6,
        )
        known_ids = {k["id"] for k in known}
        allowed = set(ochar.preferred_tactics) | {"neutral", "evidence", "small_talk"} | ({tactic_hint} if tactic_hint else set())
        tactic = pt.tactic if pt.tactic in allowed else (tactic_hint or (ochar.preferred_tactics or ["neutral"])[0])
        topics = [t for t in pt.topics if t in vocab] or phrases_in(pt.utterance, vocab)
        return OfficerTurn(
            utterance=pt.utterance.strip(), tactic=tactic if tactic in TACTICS else "neutral", topics=topics,
            referenced_items=[i for i in pt.referenced_items if i in known_ids and i in case.items],
            end_conversation=pt.end_conversation or not pt.utterance.strip(), reason=pt.reason,
        )

    async def npc_answer(self, officer: str, target: str, question: str, q: OfficerTurn) -> NpcTurnResult:
        return await self.ctx.npc.respond(
            target, officer, question, Perception(q.tactic, q.topics, q.referenced_items),
            role="scene", conversation_label=f"Questioned by {self.ctx.name(officer)}",
        )

    def commit_answer(self, scene: dict[str, Any], officer: str, target: str, npc: NpcTurnResult) -> tuple[Line, list[Finding]]:
        ctx, case = self.ctx, self.case
        ctx.npc.commit_state(npc)
        ctx.repo.update_char_state(ctx.sid, target, observed={"stress": round(npc.stress), "trust": round(npc.trust), "at": now_iso()})
        segs = [Segment(text=spoken(s.text), items=s.items, claims=s.claims, tag=s.tag) for s in npc.reply.segments]
        policy = npc.policy
        meta = {**npc.meta(), "emotion": npc.reply.emotion, "evasive_topics": policy.evasive_topics, "pending": bool(policy.pending),
                "pending_topics": sorted({t for i in policy.pending for t in case.rule_topics(target, i)})[:4], "at_g": ctx.clock.now()}
        before = ctx.knowledge.known(officer)
        line = self.commit(scene, target, officer, "reply", segs, meta=meta, learners={officer: "heard"})
        for s in segs:
            for item in s.items:
                ctx.repo.add_disclosure(ctx.sid, target, item, officer, line.utterance_id)
        line.suspect_update = target
        findings = []
        for s in segs:
            for ident in [*s.items, *s.claims]:
                if ident not in before and all(f.id != ident for f in findings):
                    findings.append(Finding(ident, "claim" if ident in case.lies else "item", target, s.text))
        return line, findings

    def prepare_whisper(self, scene: dict[str, Any], officer: str, claims: list[str], refs: list[str]) -> Line | None:
        """A partner radios Aryan when a suspect's statement contradicts something the partner knows."""
        if officer != "hero" or not claims or not self.ctx.settings.game_whispers:
            return None
        ctx, case = self.ctx, self.case
        now = ctx.clock.now()
        for p in case.partners:
            if now < self.whisper_ready_at.get(p.id, 0.0):
                continue
            cand = whisper_candidate(case, ctx.repo, ctx.sid, p.id, claims)
            if cand:
                _, item = cand
                seg = self.seg(fill(OFFICER["whisper"], hero_first=ctx.hero_first, fact=case.items[item].text), items=[item])
                self.whisper_ready_at[p.id] = now + WHISPER_COOLDOWN_S
                if item not in refs:
                    refs.insert(0, item)
                return self.commit(scene, p.id, "hero", "whisper", [seg], learners={"hero": "whisper"})
        return None

    # ---- debriefs -----------------------------------------------------------------------------------
    async def debrief(self, officer: str, listener: str, scene_label: str, findings: list[Finding], target_first: str) -> Debrief:
        ctx, case = self.ctx, self.case
        char = case.char(officer)
        f_dicts = []
        for f in findings:
            text = case.lies[f.id].text if f.kind == "claim" else case.items[f.id].text
            f_dicts.append({"id": f.id, "kind": f.kind, "title": case.label(f.id), "text": text, "source_id": f.source_id,
                            "source_first": ctx.first(f.source_id) if f.source_id else "",
                            "importance": case.items[f.id].importance if f.kind == "item" else 1})
        if listener == "chief":
            listener_label = f"your commanding officer ({ctx.address})"
            length_rule = f"One or two short spoken sentences, at most 40 words, addressed to the Chief as \"{ctx.address}\"."
            opener = f"{ctx.address},"
        else:
            listener_label = ctx.name(listener)
            length_rule = (f"Two or three short spoken sentences, at most 55 words. Start with \"{ctx.first(listener)}, "
                           f"{char.first_name} here.\"")
            opener = f"{ctx.first(listener)}, {char.first_name} here."
        system = render(
            "debrief_system", name=char.name, role=char.role, case_title=case.title, scene_label=scene_label,
            bio=char.persona.get("bio", ""), speech_style=char.persona.get("speech_style", ""), listener=listener_label,
            findings_block="\n".join(f"- {f['id']}: {f['text']} (source: {ctx.name(f['source_id'])}"
                                     f"{', a claim that may be false' if f['kind'] == 'claim' else ''})" for f in f_dicts) or "- (nothing new)",
            length_rule=length_rule,
        )
        raw = await ctx.gateway.json(
            role="dialogue", schema=Debrief, system=system, user=render("debrief_user", listener=listener_label), purpose="debrief",
            session_id=ctx.sid, mock_ctx={"findings": f_dicts, "target_first": target_first, "opener": opener,
                                          "max_points": 2 if listener == "chief" else 3},
            max_tokens=320, temperature=0.5,
        )
        allowed = {f.id for f in findings}
        spoken_segs = []
        for s in raw.spoken[:4]:
            text = clean_text(s.text)
            if text:
                spoken_segs.append(Segment(text=text, items=[i for i in s.items if i in allowed and i in case.items],
                                           claims=[c for c in s.claims if c in allowed and c in case.lies], tag=None))
        if findings and not any(s.items or s.claims for s in spoken_segs):
            fallback = Debrief.model_validate(ctx.gateway.mock.respond("debrief", {
                "findings": f_dicts, "target_first": target_first, "opener": opener, "max_points": 2 if listener == "chief" else 3}))
            spoken_segs = [Segment(text=clean_text(s.text), items=s.items, claims=s.claims) for s in fallback.spoken]
        hunch = ID_RE.sub("", raw.hunch or "").strip()
        return Debrief(headline=(raw.headline or "Update")[:80], spoken=spoken_segs, hunch=hunch)

    def report_ack(self, partner: str) -> Segment:
        lines = self.case.hero.persona.get("report_acks") or [OFFICER["report_ack"]]
        return self.seg(fill(self._rng.choice(lines), partner_first=self.ctx.first(partner)))
