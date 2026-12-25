"""NPC agent as a LangGraph pipeline (ARCHITECTURE.md §8.6).

load_context -> appraise -> decide_policy -> (refusal | generate -> validate -> END/retry/fallback)

The graph never persists anything: callers commit `NpcTurnResult` (psych, lies) when the reply is sent
and commit spoken items only once they are heard.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import re
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from case_engine.clock import Clock
from case_engine.disclosure import DisclosurePolicy, confronted_lies, decide
from case_engine.llm.gateway import LLMGateway
from case_engine.llm.prompts import bullets, render
from case_engine.llm.schemas import NpcReply, Segment
from case_engine.memory import MemoryStore
from case_engine.models import LoadedCase
from case_engine.psych import LAWYER_SECONDS, clamp, confrontation_spike, decayed_stress, emotion_hint, tactic_delta
from case_engine.templates import has_phrase, norm_text, split_leading_tag
from persistence.repo import Repo

MAX_WORDS = 70


@dataclass
class Perception:
    tactic: str = "neutral"
    topics: list[str] = field(default_factory=list)
    referenced_items: list[str] = field(default_factory=list)


@dataclass
class NpcTurnResult:
    npc_id: str
    speaker_id: str
    reply: NpcReply
    stress: float
    trust: float
    stress_before: float
    trust_before: float
    active_lies: list[str]
    broken_lies: list[str]
    lawyered_until: float | None
    policy: DisclosurePolicy
    refused: bool
    trace: list[dict[str, Any]]

    def meta(self) -> dict[str, Any]:
        return {
            "psych_delta": {"stress": round(self.stress - self.stress_before, 1), "trust": round(self.trust - self.trust_before, 1)},
            "stress": round(self.stress, 1),
            "trust": round(self.trust, 1),
            "policy": self.policy.model_dump(include={"must", "allowed", "assert_lies", "broken_now", "doubled_down", "confronted"}),
            "refused": self.refused,
        }


class NpcTurnState(TypedDict, total=False):
    npc_id: str
    speaker_id: str
    conversation_label: str
    utterance: str
    perception: Perception
    role: str
    now: float
    elapsed: float
    disclosed_to: set[str]
    disclosed_any: set[str]
    stress_before: float
    trust_before: float
    stress: float
    trust: float
    active_lies: list[str]
    broken_lies: list[str]
    lawyered_until: float | None
    policy: DisclosurePolicy
    refused: bool
    draft: NpcReply | None
    reply: NpcReply
    attempts: int
    failed: bool
    trace: list[dict[str, Any]]


class NpcAgent:
    def __init__(
        self,
        case: LoadedCase,
        repo: Repo,
        gateway: LLMGateway,
        clock: Clock,
        memory: MemoryStore,
        sid: str,
    ) -> None:
        self.case = case
        self.repo = repo
        self.gateway = gateway
        self.clock = clock
        self.memory = memory
        self.sid = sid
        g = StateGraph(NpcTurnState)
        g.add_node("load_context", self._load_context)
        g.add_node("appraise", self._appraise)
        g.add_node("decide_policy", self._decide_policy)
        g.add_node("generate", self._generate)
        g.add_node("validate", self._validate)
        g.add_node("refusal", self._refusal)
        g.add_node("fallback", self._fallback)
        g.add_edge(START, "load_context")
        g.add_edge("load_context", "appraise")
        g.add_edge("appraise", "decide_policy")
        g.add_conditional_edges("decide_policy", lambda s: "refuse" if s.get("refused") else "speak",
                                {"refuse": "refusal", "speak": "generate"})
        g.add_edge("generate", "validate")
        g.add_conditional_edges("validate", self._route_after_validate, {"ok": END, "retry": "generate", "fail": "fallback"})
        g.add_edge("refusal", END)
        g.add_edge("fallback", END)
        self.graph = g.compile()

    # ---- public API -------------------------------------------------------------------------
    async def respond(
        self,
        npc_id: str,
        speaker_id: str,
        utterance: str,
        perception: Perception,
        *,
        role: str,
        conversation_label: str,
    ) -> NpcTurnResult:
        state = await self.graph.ainvoke(
            {
                "npc_id": npc_id,
                "speaker_id": speaker_id,
                "utterance": utterance,
                "perception": perception,
                "role": role,
                "conversation_label": conversation_label,
                "attempts": 0,
                "trace": [],
            },
            config={"recursion_limit": 20},
        )
        return NpcTurnResult(
            npc_id=npc_id,
            speaker_id=speaker_id,
            reply=state["reply"],
            stress=state["stress"],
            trust=state["trust"],
            stress_before=state["stress_before"],
            trust_before=state["trust_before"],
            active_lies=state["active_lies"],
            broken_lies=state["broken_lies"],
            lawyered_until=state.get("lawyered_until"),
            policy=state.get("policy") or DisclosurePolicy(),
            refused=bool(state.get("refused")),
            trace=state["trace"],
        )

    def commit_state(self, result: NpcTurnResult) -> None:
        self.repo.update_char_state(
            self.sid,
            result.npc_id,
            stress=round(result.stress, 2),
            trust=round(result.trust, 2),
            active_lies=result.active_lies,
            broken_lies=result.broken_lies,
            lawyered_until=result.lawyered_until,
            last_active_g=self.clock.now(),
        )

    # ---- nodes --------------------------------------------------------------------------------
    def _load_context(self, state: NpcTurnState) -> dict[str, Any]:
        npc_id, speaker = state["npc_id"], state["speaker_id"]
        cs = self.repo.char_state(self.sid, npc_id)
        char = self.case.char(npc_id)
        now = self.clock.now()
        stress = cs["stress"]
        if cs.get("last_active_g") is not None and char.psych:
            stress = decayed_stress(stress, char.psych.stress, now - cs["last_active_g"])
        session = self.repo.get_session(self.sid) or {}
        started = session.get("started_g") or now
        return {
            "now": now,
            "elapsed": max(0.0, now - started),
            "disclosed_to": self.repo.disclosed_to(self.sid, npc_id, speaker),
            "disclosed_any": self.repo.disclosed_any(self.sid, npc_id),
            "stress_before": stress,
            "trust_before": cs["trust"],
            "active_lies": list(cs["active_lies"]),
            "broken_lies": list(cs["broken_lies"]),
            "lawyered_until": cs.get("lawyered_until"),
            "trace": [*state["trace"], {"node": "load_context", "stress": round(stress, 1), "trust": cs["trust"]}],
        }

    def _appraise(self, state: NpcTurnState) -> dict[str, Any]:
        char = self.case.char(state["npc_id"])
        psych = char.psych
        perception = state["perception"]
        speaker = state["speaker_id"]
        style = self.case.char(speaker).style if self.case.is_officer(speaker) else None
        if psych is None:
            return {"stress": state["stress_before"], "trust": state["trust_before"]}
        delta = tactic_delta(psych, perception.tactic, style)
        confronted = confronted_lies(self.case, state["active_lies"], perception.referenced_items)
        if confronted:
            delta.stress += confrontation_spike(psych)
        stress = clamp(state["stress_before"] + delta.stress)
        trust = clamp(state["trust_before"] + delta.trust)
        return {
            "stress": stress,
            "trust": trust,
            "trace": [*state["trace"], {"node": "appraise", "tactic": perception.tactic, "confronted": sorted(confronted),
                                        "stress": round(stress, 1), "trust": round(trust, 1)}],
        }

    def _decide_policy(self, state: NpcTurnState) -> dict[str, Any]:
        npc_id = state["npc_id"]
        char = self.case.char(npc_id)
        now = state["now"]
        lawyered_until = state.get("lawyered_until")
        if lawyered_until and now < lawyered_until:
            return {"refused": True, "policy": DisclosurePolicy(),
                    "trace": [*state["trace"], {"node": "decide_policy", "refused": "lawyered"}]}
        perception = state["perception"]
        dec = decide(
            self.case,
            npc_id,
            stress=state["stress"],
            trust=state["trust"],
            active_lies=state["active_lies"],
            broken_lies=state["broken_lies"],
            topics=perception.topics,
            referenced_items=perception.referenced_items,
            disclosed_to_speaker=state["disclosed_to"],
            disclosed_any=state["disclosed_any"],
            elapsed_s=state["elapsed"],
        )
        stress = clamp(state["stress"] + dec.extra_delta.stress)
        trust = clamp(state["trust"] + dec.extra_delta.trust)
        refused = False
        if char.kind == "suspect" and char.psych and stress >= char.psych.lawyer_up_at and state.get("role") != "ending":
            lawyered_until = now + LAWYER_SECONDS
            refused = not dec.policy.must
        return {
            "policy": dec.policy,
            "stress": stress,
            "trust": trust,
            "active_lies": dec.active_lies,
            "broken_lies": dec.broken_lies,
            "lawyered_until": lawyered_until if lawyered_until and lawyered_until > now else None,
            "refused": refused,
            "trace": [*state["trace"], {"node": "decide_policy", **dec.policy.model_dump(
                include={"must", "allowed", "assert_lies", "broken_now", "doubled_down", "pending"})}],
        }

    def _speaker_label(self, speaker: str) -> str:
        if speaker == "hero":
            return f"the lead inspector, {self.case.hero.name}"
        if speaker in self.case.characters:
            char = self.case.char(speaker)
            return f"{char.name} ({char.role})"
        return self.case.name_of(speaker)

    def _mock_ctx(self, state: NpcTurnState) -> dict[str, Any]:
        npc_id = state["npc_id"]
        policy = state["policy"]
        persona = self.case.char(npc_id).persona

        def line(item_id: str) -> dict[str, str]:
            rule = self.case.rules.get((npc_id, item_id))
            text = rule.spoken if rule and rule.spoken else f"Fine. {self.case.items[item_id].text}"
            return {"id": item_id, "spoken": text}

        return {
            "must": [line(i) for i in policy.must],
            "allowed": [line(i) for i in policy.allowed],
            "repeatable": [line(i) for i in policy.repeatable],
            "lies": [{"id": l, "spoken": self.case.lies[l].spoken or self.case.lies[l].text} for l in policy.assert_lies],
            "pending_line": persona.get("not_ready_line") if policy.pending else None,
            "deflection": (persona.get("deflections") or ["I don't know anything about that."])[0],
            "emotion": emotion_hint(state["stress"], persona),
        }

    async def _generate(self, state: NpcTurnState) -> dict[str, Any]:
        npc_id, speaker = state["npc_id"], state["speaker_id"]
        char = self.case.char(npc_id)
        persona = char.persona
        policy = state["policy"]
        items = self.case.items
        perception = state["perception"]
        speaker_label = self._speaker_label(speaker)
        confronted = [self.case.label(i) for i in perception.referenced_items if i in items]
        note = ""
        if policy.confronted:
            note = f"They confronted you with: {'; '.join(confronted)}."
            if policy.broken_now:
                note += " You cannot keep up your story about that any more."
            elif policy.doubled_down:
                note += " Stick to your story, but you are rattled."
        secrets = ""
        if policy.secrets:
            secrets = "YOUR PRIVATE TRUTH (never admit any of it, even under pressure; lie or deflect instead):\n" + bullets(
                [items[i].text for i in policy.secrets]
            )
        pending = ""
        if policy.pending:
            pending = "Not ready yet (say you do not have it yet): " + ", ".join(items[i].board_title for i in policy.pending)
        system = render(
            "npc_system",
            name=char.name,
            role=char.role,
            case_title=self.case.title,
            speaker_label=speaker_label,
            bio=persona.get("bio", ""),
            speech_style=persona.get("speech_style", ""),
            quirks=persona.get("quirks", ""),
            stress=int(state["stress"]),
            trust=int(state["trust"]),
            emotion_hint=emotion_hint(state["stress"], persona),
            must_block=bullets([f"{i}: {items[i].text}" for i in policy.must]),
            allowed_block=bullets([f"{i}: {items[i].text}" for i in policy.allowed]),
            repeatable_block=bullets([f"{i}: {items[i].text}" for i in policy.repeatable]),
            lies_block=bullets([f"{l}: {self.case.lies[l].spoken or self.case.lies[l].text}" for l in policy.assert_lies]),
            evasive_topics=", ".join(policy.evasive_topics) or "(nothing in particular)",
            pending_block=pending,
            secrets_block=secrets,
            allowed_tags=", ".join(char.voice.audio_tags) or "(none)",
        )
        user = render(
            "npc_user",
            conversation_label=state["conversation_label"],
            memory_block=self.memory.render(npc_id),
            speaker_label=speaker_label,
            utterance=state["utterance"],
            tactic=perception.tactic,
            confrontation_note=note,
        )
        draft = await self.gateway.json(
            role="dialogue",
            schema=NpcReply,
            system=system,
            user=user,
            purpose="npc_reply",
            session_id=self.sid,
            mock_ctx=self._mock_ctx(state),
            max_tokens=260,
            temperature=0.6,
        )
        return {"draft": draft, "attempts": state.get("attempts", 0) + 1}

    def _clean_segments(self, state: NpcTurnState, draft: NpcReply) -> list[Segment]:
        npc_id = state["npc_id"]
        char = self.case.char(npc_id)
        policy = state["policy"]
        speakable = policy.speakable
        out: list[Segment] = []
        for seg in draft.segments:
            tag, text = split_leading_tag(seg.text)
            text = re.sub(r"[*_`#]+", "", text).strip()
            if not text:
                continue
            tag = seg.tag or tag
            norm = norm_text(text)
            items = [i for i in seg.items if i in speakable]
            claims = [c for c in seg.claims if c in policy.assert_lies]
            if not seg.items and not seg.claims:
                # Safety net for models that ignore tagging: only strong topic matches count.
                for i in speakable:
                    if sum(1 for t in self.case.rule_topics(npc_id, i) if has_phrase(norm, t)) >= 3:
                        items.append(i)
                for c in policy.assert_lies:
                    if sum(1 for t in self.case.lies[c].topics if has_phrase(norm, t)) >= 3:
                        claims.append(c)
            out.append(Segment(text=text, items=items, claims=claims, tag=tag if tag in char.voice.audio_tags else None))
        return out

    def _validate(self, state: NpcTurnState) -> dict[str, Any]:
        npc_id = state["npc_id"]
        policy = state["policy"]
        segs = self._clean_segments(state, state["draft"])  # type: ignore[arg-type]
        full = " ".join(s.text for s in segs)
        for secret in policy.secrets:
            for rx in self.case.leak_regexes.get(secret, []):
                if rx.search(full):
                    return {"failed": True, "trace": [*state["trace"], {"node": "validate", "leak": secret}]}
        present = {i for s in segs for i in s.items}
        for m in policy.must:
            if m not in present:
                rule = self.case.rules.get((npc_id, m))
                segs.append(Segment(text=rule.spoken if rule and rule.spoken else f"Fine. {self.case.items[m].text}", items=[m]))
        kept: list[Segment] = []
        words = 0
        for s in segs:
            n = len(s.text.split())
            if kept and words + n > MAX_WORDS and not (set(s.items) & set(policy.must)):
                continue
            kept.append(s)
            words += n
        if not kept:
            return {"failed": True, "trace": [*state["trace"], {"node": "validate", "empty": True}]}
        reply = NpcReply(segments=kept[:4], emotion=state["draft"].emotion if state.get("draft") else "calm")
        return {"failed": False, "reply": reply, "trace": [*state["trace"], {"node": "validate", "ok": True}]}

    def _route_after_validate(self, state: NpcTurnState) -> str:
        if not state.get("failed"):
            return "ok"
        return "retry" if state.get("attempts", 0) < 2 else "fail"

    def _fallback(self, state: NpcTurnState) -> dict[str, Any]:
        draft = NpcReply.model_validate(self.gateway.mock.respond("npc_reply", self._mock_ctx(state)))
        return {"reply": NpcReply(segments=self._clean_segments(state, draft) or draft.segments, emotion=draft.emotion),
                "trace": [*state["trace"], {"node": "fallback"}]}

    def _refusal(self, state: NpcTurnState) -> dict[str, Any]:
        persona = self.case.char(state["npc_id"]).persona
        line = persona.get("refusal_line") or "I've said all I'm going to say."
        return {"reply": NpcReply(segments=[Segment(text=line)], emotion="defiant"),
                "trace": [*state["trace"], {"node": "refusal"}]}
