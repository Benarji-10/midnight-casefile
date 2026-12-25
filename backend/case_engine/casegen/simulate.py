"""Headless investigation: the real planner, scenes and NPC rules with the offline mock, on a manual clock.

Used to reject generated cases the squad cannot solve, and by tests. Officers take turns (no concurrency), the
Chief forwards the tip as soon as it would arrive, and the run stops when Aryan's case file holds.
"""

from __future__ import annotations

from typing import Any

from case_engine.clock import ManualClock
from case_engine.crew import deliver_report
from case_engine.deps import SessionContext
from case_engine.game_rules import GameRules
from case_engine.knowledge import KnowledgeStore
from case_engine.llm.gateway import LLMGateway
from case_engine.locks import CharacterLocks
from case_engine.memory import MemoryStore
from case_engine.models import CaseFile, LoadedCase, Squad
from case_engine.npc_graph import NpcAgent
from case_engine.officer_graph import OfficerGraph
from case_engine.planner import Planner
from case_engine.scene_runner import SceneRunner
from case_engine.session_setup import create_session
from case_engine.stage import HeadlessStage
from persistence.db import Database
from persistence.repo import Repo, now_iso
from settings import Settings

MAX_SCENES = 45


async def simulate_case(case: CaseFile, squad: Squad, settings: Settings, max_scenes: int = MAX_SCENES) -> dict[str, Any]:
    sim_settings = settings.model_copy(update={"llm_provider": "mock", "llm_api_key": "", "game_whispers": True})
    db = Database(":memory:")
    try:
        repo = Repo(db)
        clock = ManualClock()
        loaded = LoadedCase(case, squad, case.variants[0])
        session = create_session(repo, loaded, clock, chief_name="Simulation", address="Chief")
        sid = session["id"]
        repo.update_session(sid, phase="investigation", started_g=clock.now(), started_at=now_iso())
        gateway = LLMGateway(sim_settings)
        memory = MemoryStore(repo, loaded, sid, "Simulation")
        ctx = SessionContext(sid=sid, case=loaded, repo=repo, settings=sim_settings, clock=clock, gateway=gateway, memory=memory,
                             knowledge=KnowledgeStore(repo, loaded, sid), npc=NpcAgent(loaded, repo, gateway, clock, memory, sid),
                             locks=CharacterLocks(), chief_name="Simulation", address="Chief", post=lambda _ev: None)
        stage = HeadlessStage(ctx)
        runner = SceneRunner(ctx, stage)
        planner = Planner(ctx)
        rules = GameRules(ctx)
        graph = OfficerGraph(ctx, stage, runner, on_report=lambda _row: None, on_vault=rules.unlock_vault)
        scenes = 0
        trail: list[str] = []
        while scenes < max_scenes and not planner.case_ready():
            progressed = False
            for officer in [o.id for o in loaded.officers]:
                if planner.case_ready() or scenes >= max_scenes:
                    break
                if rules.tip_due() and loaded.variant.tip:
                    repo.update_session(sid, tip={"item": loaded.variant.tip.item, "sent_g": clock.now(), "forwarded_by": "chief"})
                    ctx.knowledge.learn("hero", loaded.variant.tip.item, "chief", speaker_id="chief")
                rules.refresh_vault_visibility()
                choice = await planner.choose(officer)
                if choice is None:
                    continue
                lead, line = choice
                task = repo.create_task(sid, officer, lead.kind, "lead", {**lead.as_spec(), "line": line}, lead.objective)
                repo.update_task(task["id"], status="running", started_at=now_iso())
                await graph.run(repo.task(task["id"]) or task)
                await locks_free(ctx, task["id"])
                scenes += 1
                progressed = True
                trail.append(f"{officer}:{lead.key}")
                for row in repo.reports(sid, statuses=["ready"]):
                    await deliver_report(ctx, runner, row)
                _detect(ctx)
            if not progressed:
                if planner.waiting_on_time():
                    await clock.sleep(30)
                    continue
                break
        established = planner.established()
        return {"solved": planner.case_ready(), "scenes": scenes, "established": established,
                "required": loaded.variant.required_pillars, "lines": stage.lines, "trail": trail[-60:]}
    finally:
        db.close()


async def locks_free(ctx: SessionContext, holder: str) -> None:
    await ctx.locks.release_all(holder)


def _detect(ctx: SessionContext) -> None:
    from case_engine.contradictions import new_contradictions

    new_contradictions(ctx.case, ctx.repo, ctx.sid)
