"""LLM case generation: the compiler's guarantees, the generator's repair/fallback, and the API job flow."""

from __future__ import annotations

import json
import time
from typing import Any

import pytest

from case_engine.case_loader import read_case_file, read_squad
from case_engine.casegen.blueprint import Blueprint
from case_engine.casegen.compiler import CompileError, compile_blueprint
from case_engine.casegen.generator import CaseGenerator, sample_blueprint
from case_engine.casegen.simulate import simulate_case
from case_engine.llm.mock import MockLLM
from case_engine.models import LoadedCase
from persistence.db import Database
from persistence.repo import Repo
from settings import Settings
from tests.conftest import Session

SQUAD = read_squad()


def sample_dict() -> dict[str, Any]:
    return sample_blueprint(0).model_dump()


def test_sample_blueprint_compiles_to_a_valid_case() -> None:
    case = compile_blueprint(sample_blueprint(0), SQUAD, "gen-aaaaaa", "a wedding")
    loaded = LoadedCase(case, SQUAD, case.variants[0])
    assert case.source == "generated" and case.theme == "a wedding" and case.vault is None
    assert sorted(c.dtmf for c in loaded.suspects) == ["1", "2", "3", "4"]
    culprit = loaded.char(loaded.culprit)
    assert any(r.level == "never" for r in culprit.knowledge)
    assert loaded.variant.required_pillars == 3 and loaded.variant.tip is not None
    assert "{address}" in case.briefing["greeting"]


def test_keypad_order_does_not_give_the_culprit_away() -> None:
    keys = set()
    for n in range(8):
        case = compile_blueprint(sample_blueprint(0), SQUAD, f"gen-{n:06d}")
        keys.add(next(c.dtmf for c in case.characters if c.id == case.variants[0].culprit))
    assert len(keys) > 1


def test_compiler_connects_lies_to_the_clues_that_break_them() -> None:
    data = sample_dict()
    k4 = next(c for c in data["clues"] if c["key"] == "K4")
    k4["text"] = "The basement camera shows someone entering the staff card room at 23:25."
    k4["topics"] = ["basement camera", "staff room"]
    case = compile_blueprint(Blueprint.model_validate(data), SQUAD, "gen-bbbbbb")
    loaded = LoadedCase(case, SQUAD, case.variants[0])
    lie = next(l for l in loaded.lies.values() if l.speaker == "kunal")
    evidence = loaded.items[lie.broken_by[0]]
    assert "kunal" in loaded.implicates[evidence.id]
    assert set(lie.topics) & set(evidence.topics)


@pytest.mark.parametrize("mutate, message", [
    (lambda d: d.update(suspects=d["suspects"][:2]), "3 or 4 suspects"),
    (lambda d: d.update(culprit="S9"), "not one of the suspects"),
    (lambda d: d.update(lies=[l for l in d["lies"] if l["speaker"] != "S2"]), "needs a lie"),
    (lambda d: [c.update(pillar=None) for c in d["clues"]], "pillar"),
])
def test_compiler_rejects_unsolvable_blueprints(mutate, message) -> None:
    data = sample_dict()
    mutate(data)
    with pytest.raises(CompileError) as exc:
        compile_blueprint(Blueprint.model_validate(data), SQUAD, "gen-cccccc")
    assert message in str(exc.value)


async def test_squad_solves_the_generated_and_classic_cases_headlessly() -> None:
    settings = Settings(_env_file=None)
    generated = await simulate_case(compile_blueprint(sample_blueprint(0), SQUAD, "gen-dddddd"), SQUAD, settings)
    classic = await simulate_case(read_case_file("vault_breach"), SQUAD, settings)
    for result in (generated, classic):
        assert result["solved"] and result["established"] >= result["required"], result
        assert result["scenes"] <= 20


class ScriptedGateway:
    provider = "gemini"

    def __init__(self, outputs: list[Any]) -> None:
        self.outputs = list(outputs)
        self.users: list[str] = []
        self.mock = MockLLM()

    def model_for(self, role: str) -> str:
        return "gemini-4-hydrogen"

    async def json(self, *, schema, user, strict=False, **_: Any):
        self.users.append(user)
        out = self.outputs.pop(0)
        if isinstance(out, Exception):
            raise out
        return schema.model_validate(out)


async def test_generator_repairs_with_feedback_then_succeeds() -> None:
    broken = sample_dict()
    broken["culprit"] = "S9"
    gw = ScriptedGateway([broken, sample_dict()])
    gen = CaseGenerator(Settings(_env_file=None), gw, Repo(Database(":memory:")))  # type: ignore[arg-type]
    stages: list[str] = []
    result = await gen.generate("a wedding", 4, stages.append)
    assert result.meta["fallback"] is None and result.meta["attempts"] == 2 and result.meta["solved"]
    assert "not one of the suspects" in gw.users[1]
    assert stages == ["Writing the case file", "Fixing the case file", "Test-running the investigation"]


async def test_generator_falls_back_to_the_offline_sample() -> None:
    gw = ScriptedGateway([RuntimeError("timeout"), RuntimeError("timeout")])
    repo = Repo(Database(":memory:"))
    gen = CaseGenerator(Settings(_env_file=None), gw, repo)  # type: ignore[arg-type]
    result = await gen.generate("a heist", 3, lambda _s: None)
    assert result.meta["fallback"] == "sample" and len(result.meta["errors"]) == 2
    gen.store(result)
    row = repo.case_file(result.case.id)
    assert row and row["source"] == "generated" and row["case"]["id"] == result.case.id


def test_generate_job_creates_a_playable_case(client) -> None:
    job = client.post("/api/cases/generate", json={"theme": "a palace wedding", "suspects": 4}).json()
    assert job["status"] == "running"
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        job = client.get(f"/api/cases/jobs/{job['job_id']}").json()
        if job["status"] != "running":
            break
        time.sleep(0.05)
    assert job["status"] == "done" and job["case_id"].startswith("gen-") and job["fallback"] == "sample"
    library = client.get("/api/cases").json()
    assert any(c["id"] == job["case_id"] for c in library["generated"])
    session = Session(client, case_id=job["case_id"])
    snap = session.created_snapshot
    assert snap["session"]["source"] == "generated" and snap["session"]["theme"] == "a palace wedding"
    assert len(snap["suspects"]) == 4 and snap["vault"] is None
    assert "culprit" not in json.dumps(snap).lower()
    assert client.get("/api/cases/jobs/J-nope").status_code == 404
