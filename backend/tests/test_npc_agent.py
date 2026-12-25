"""NPC agent guardrails and prompt isolation, using a scripted fake model."""

from __future__ import annotations

from typing import Any

import pytest

from case_engine.case_loader import load_case
from case_engine.clock import ManualClock
from case_engine.deps import SessionContext
from case_engine.knowledge import KnowledgeStore
from case_engine.llm.mock import MockLLM
from case_engine.locks import CharacterLocks
from case_engine.memory import MemoryStore
from case_engine.npc_graph import NpcAgent, Perception
from case_engine.scene_runner import SceneRunner
from case_engine.session_setup import create_session
from case_engine.stage import HeadlessStage
from persistence.db import Database
from persistence.repo import Repo
from settings import Settings


class FakeGateway:
    """Returns scripted outputs per purpose (falling back to the mock) and records every prompt."""

    provider = "fake"

    def __init__(self, scripted: dict[str, list[dict[str, Any]]] | None = None) -> None:
        self.scripted = {k: list(v) for k, v in (scripted or {}).items()}
        self.prompts: list[tuple[str, str, str]] = []
        self.mock = MockLLM()

    async def json(self, *, schema, system, user, purpose, mock_ctx, **_: Any):
        self.prompts.append((purpose, system, user))
        queue = self.scripted.get(purpose)
        out = queue.pop(0) if queue else self.mock.respond(purpose, mock_ctx)
        return schema.model_validate(out)


@pytest.fixture()
def world():
    case = load_case("vault_breach")
    repo = Repo(Database(":memory:"))
    clock = ManualClock()
    session = create_session(repo, case, clock)
    return case, repo, clock, session


def agent(world, gateway) -> NpcAgent:
    case, repo, clock, session = world
    return NpcAgent(case, repo, gateway, clock, MemoryStore(repo, case, session["id"]), session["id"])


async def test_leaking_reply_falls_back_to_safe_line(world) -> None:
    leak = {"segments": [{"text": "Fine, I took the chip and hid it in my flask.", "items": []}], "emotion": "nervous"}
    gw = FakeGateway({"npc_reply": [leak, leak]})
    result = await agent(world, gw).respond("nisha", "hero", "Did you take it?", Perception("accusation", ["flask"]),
                                            role="scene", conversation_label="test")
    text = " ".join(s.text for s in result.reply.segments).lower()
    assert "took the chip" not in text and "in my flask" not in text
    assert sum(1 for p in gw.prompts if p[0] == "npc_reply") == 2


async def test_unknown_ids_are_dropped_and_must_items_guaranteed(world) -> None:
    reply = {"segments": [{"text": "Fine. I stepped away for a bit.", "items": ["F_N_GUILT", "F_TOTALLY_FAKE"], "claims": ["L_N_LEFT"]}]}
    gw = FakeGateway({"npc_reply": [reply]})
    result = await agent(world, gw).respond("vikram", "kabir", "Your car sat in P2 with the engine running.",
                                            Perception("evidence", ["desk"], ["E_ANPR_VIKRAM"]), role="scene", conversation_label="t")
    items = [i for s in result.reply.segments for i in s.items]
    claims = [c for s in result.reply.segments for c in s.claims]
    assert "F_N_GUILT" not in items and "F_TOTALLY_FAKE" not in items and claims == []
    assert "F_V_NAP" in items
    assert result.broken_lies == ["L_V_DESK"]


async def test_suspect_lawyers_up_under_extreme_pressure(world) -> None:
    case, repo, clock, session = world
    repo.update_char_state(session["id"], "rahul", stress=94.0)
    npc = agent(world, FakeGateway())
    first = await npc.respond("rahul", "hero", "Talk now!", Perception("pressure"), role="scene", conversation_label="t")
    npc.commit_state(first)
    assert first.refused and first.lawyered_until
    second = await npc.respond("rahul", "hero", "Please?", Perception("empathy"), role="scene", conversation_label="t")
    assert second.refused and second.reply.segments[0].text == case.char("rahul").persona["refusal_line"]


async def test_prompts_only_contain_the_owners_knowledge(world) -> None:
    case, repo, clock, session = world
    sid = session["id"]
    gw = FakeGateway()
    memory = MemoryStore(repo, case, sid)
    npc = NpcAgent(case, repo, gw, clock, memory, sid)
    ctx = SessionContext(sid=sid, case=case, repo=repo, settings=Settings(_env_file=None), clock=clock, gateway=gw, memory=memory,
                         knowledge=KnowledgeStore(repo, case, sid), npc=npc, locks=CharacterLocks(), chief_name="DCP Sharma",
                         address="Sir", post=lambda _e: None)
    runner = SceneRunner(ctx, HeadlessStage(ctx))
    task = repo.create_task(sid, "meera", "interview", "lead", {"target": "rahul"}, "question Rahul")
    await runner.interview(task["id"], "meera", "rahul", {"kind": "interview", "target": "rahul", "focus_topics": ["badge", "saw"],
                                                          "tactic": "empathy"})

    gw.prompts.clear()
    await npc.respond("tara", "hero", "Where were you?", Perception("neutral", ["where"]), role="scene", conversation_label="t")
    tara_prompt = " ".join(p[1] + p[2] for p in gw.prompts)
    assert "pantry" not in tara_prompt.lower() and "Rahul Verma:" not in tara_prompt

    gw.prompts.clear()
    scene = repo.create_conversation(sid, "interrogation", "kabir", ["kabir", "nisha"], title="t")
    await runner.officer_question(scene, "kabir", "nisha", {"focus_topics": ["scarf"]}, [], [], [], 1, 4, True, "")
    officer_prompt = " ".join(p[1] + p[2] for p in gw.prompts)
    for secret in ("F_N_GUILT", "F_N_REENTRY", "F_N_TOOK_BADGE"):
        assert secret not in officer_prompt and case.items[secret].text not in officer_prompt
    assert "culprit" not in officer_prompt.lower()
