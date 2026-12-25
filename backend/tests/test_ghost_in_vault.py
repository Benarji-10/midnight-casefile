"""Tests for the offline insider-culprit case (ghost_in_vault) and disabled casegen routes."""

from __future__ import annotations

import asyncio

from fastapi.testclient import TestClient

from case_engine.case_loader import load_case, read_case_file_path, read_squad
from case_engine.case_validator import validate_case
from case_engine.casegen.simulate import simulate_case
from case_engine.clock import Clock
from case_engine.deps import SessionContext
from case_engine.knowledge import KnowledgeStore
from case_engine.llm.gateway import LLMGateway
from case_engine.locks import CharacterLocks
from case_engine.memory import MemoryStore
from case_engine.npc_graph import NpcAgent
from case_engine.turn_analyzer import ChiefAnalyzer
from persistence.db import Database
from persistence.repo import Repo
from settings import Settings


def test_ghost_in_vault_validates_and_solves_headlessly() -> None:
    case = read_case_file_path("cases/ghost_in_vault.json")
    squad = read_squad()
    report = validate_case(case, squad, case.variants[0])
    assert report.ok, report.errors
    assert case.variants[0].culprit == "hero"
    assert sum(1 for c in case.characters if c.kind in ("suspect", "precinct")) >= 4
    result = asyncio.run(simulate_case(case, squad, Settings()))
    assert result["solved"], result
    assert result["established"] >= result["required"]


def test_chief_can_guess_hero_by_voice_and_command(client: TestClient) -> None:
    # casegen endpoint is disabled (commented out)
    assert client.post("/api/cases/generate", json={"theme": "test"}).status_code in (404, 405)

    library = client.get("/api/cases").json()
    assert [c["id"] for c in library["classic"]] == ["ghost_in_vault"]
    assert library["generated"] == []

    created = client.post("/api/sessions", json={"case_id": "ghost_in_vault", "chief_name": "DCP Rao", "address": "Chief"}).json()
    sid, token = created["session_id"], created["ui_token"]
    headers = {"Authorization": f"Bearer {token}"}

    # Nothing secret leaks in the opening snapshot
    snap_text = str(created["snapshot"]).lower()
    assert "f_aryan_guilt" not in snap_text
    assert "culprit_id" not in snap_text

    # Start investigation and accuse Aryan Sen ("hero")
    assert client.post(f"/api/sessions/{sid}/commands", headers=headers, json={"type": "start"}).status_code == 200
    assert client.post(f"/api/sessions/{sid}/commands", headers=headers, json={"type": "guess", "suspect_id": "hero"}).status_code == 200
    snap = client.get(f"/api/sessions/{sid}/snapshot", headers=headers).json()
    assert snap["guess"]["suspect_id"] == "hero"
    hero_card = next(o for o in snap["officers"] if o["id"] == "hero")
    assert hero_card["guessed"] is True


def test_turn_analyzer_parses_guessing_aryan() -> None:
    db = Database(":memory:")
    repo = Repo(db)
    loaded = load_case("ghost_in_vault")
    clock = Clock(0.01)
    from case_engine.session_setup import create_session

    session = create_session(repo, loaded, clock)
    sid = session["id"]
    gw = LLMGateway(Settings(_env_file=None, llm_provider="mock"))
    mem = MemoryStore(repo, loaded, sid, "Chief")
    ctx = SessionContext(
        sid=sid, case=loaded, repo=repo, settings=Settings(_env_file=None, llm_provider="mock"), clock=clock, gateway=gw, memory=mem,
        knowledge=KnowledgeStore(repo, loaded, sid), npc=NpcAgent(loaded, repo, gw, clock, mem, sid),
        locks=CharacterLocks(), chief_name="Chief", address="Chief", post=lambda _e: None,
    )
    intent = ChiefAnalyzer(ctx).fast_path("I think it's Aryan", "investigation", False)
    assert intent is not None
    assert intent.intent == "guess" and intent.suspect == "hero"
    db.close()
