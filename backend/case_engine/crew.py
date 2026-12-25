"""The squad at work (ARCHITECTURE.md §8.2): one worker per officer, a queue per officer, Chief orders first.

Each worker loops: wait until the show is running -> (Aryan: deliver partner reports) -> take the next queued
assignment, or ask the planner for one -> run it through the officer graph. A Chief order preempts the current
scene at its next turn boundary.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Callable

from case_engine.deps import SessionContext
from case_engine.llm.schemas import Debrief
from case_engine.officer_graph import OfficerGraph
from case_engine.planner import Planner
from case_engine.scene_runner import SceneRunner
from case_engine.stage import Stage
from persistence.repo import now_iso

logger = logging.getLogger(__name__)
IDLE_RECHECK_S = 8.0


class Crew:
    def __init__(self, ctx: SessionContext, stage: Stage, planner: Planner, runner: SceneRunner,
                 on_idle: Callable[[], None], on_vault: Callable[[], bool]) -> None:
        self.ctx = ctx
        self.case = ctx.case
        self.stage = stage
        self.planner = planner
        self.runner = runner
        self.on_idle = on_idle
        self.graph = OfficerGraph(ctx, stage, runner, self._on_report, on_vault)
        self.wake: dict[str, asyncio.Event] = {}
        self.current: dict[str, str] = {}
        self.preempt: set[str] = set()
        self.idle: set[str] = set()
        self.workers: dict[str, asyncio.Task] = {}
        self.stopping = False

    # ---- lifecycle --------------------------------------------------------------------------------
    def start(self) -> None:
        if self.workers:
            return
        for officer in self.case.officers:
            self.wake[officer.id] = asyncio.Event()
            self.workers[officer.id] = asyncio.create_task(self._worker(officer.id), name=f"officer-{self.ctx.sid}-{officer.id}")

    @property
    def started(self) -> bool:
        return bool(self.workers)

    async def stop(self) -> None:
        self.stopping = True
        for worker in self.workers.values():
            worker.cancel()
        for worker in list(self.workers.values()):
            try:
                await worker
            except (asyncio.CancelledError, Exception):
                pass
        self.workers.clear()
        await self.ctx.locks.release_all_holders()

    async def wait_quiet(self, timeout_real: float) -> None:
        """Wait (bounded) until no officer is in the middle of an assignment."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout_real
        while self.current and loop.time() < deadline:
            await asyncio.sleep(0.05)

    # ---- queries ----------------------------------------------------------------------------------
    def preempt_requested(self, officer: str) -> bool:
        return officer in self.preempt

    def current_task(self, officer: str) -> dict[str, Any] | None:
        tid = self.current.get(officer)
        return self.ctx.repo.task(tid) if tid else None

    def queued(self, officer: str) -> list[dict[str, Any]]:
        rows = self.ctx.repo.tasks(self.ctx.sid, officer_id=officer, statuses=["queued"])
        return sorted(rows, key=lambda t: (t["source"] != "chief", t["created_at"]))

    def all_idle(self) -> bool:
        ready = self.ctx.repo.reports(self.ctx.sid, statuses=["ready"])
        return (self.started and not self.current and not ready
                and all(o.id in self.idle for o in self.case.officers) and not self.ctx.repo.tasks(self.ctx.sid, statuses=["queued"]))

    # ---- commands ---------------------------------------------------------------------------------
    def order(self, officer: str, spec: dict[str, Any], instruction: str) -> dict[str, Any]:
        task = self.ctx.repo.create_task(self.ctx.sid, officer, spec.get("kind") or "chief", "chief", spec, instruction)
        if officer in self.current:
            self.preempt.add(officer)
        self.idle.discard(officer)
        self.poke(officer)
        return task

    def poke(self, officer: str | None = None) -> None:
        for oid, ev in self.wake.items():
            if officer is None or oid == officer:
                ev.set()

    def wind_down(self) -> None:
        for officer in self.current:
            self.preempt.add(officer)
        self.poke()

    # ---- workers ----------------------------------------------------------------------------------
    def _on_report(self, report: dict[str, Any]) -> None:
        self.poke("hero")

    def _next(self, officer: str) -> dict[str, Any] | None:
        queued = self.queued(officer)
        return queued[0] if queued else None

    async def _worker(self, officer: str) -> None:
        while not self.stopping:
            await self.stage.wait_running()
            if self.stage.winding_down():
                return
            if officer == "hero":
                await self.deliver_reports()
                if self.stage.winding_down():
                    return
            task = self._next(officer)
            if task is None:
                choice = await self.planner.choose(officer)
                if choice is not None and not self.stage.winding_down():
                    lead, line = choice
                    task = self.ctx.repo.create_task(self.ctx.sid, officer, lead.kind, "lead", {**lead.as_spec(), "line": line},
                                                     lead.objective)
            if task is None:
                self.idle.add(officer)
                self.on_idle()
                await self._sleep(officer, IDLE_RECHECK_S)
                continue
            self.idle.discard(officer)
            self.current[officer] = task["id"]
            self.ctx.repo.update_task(task["id"], status="running", started_at=now_iso())
            await self.stage.officer_changed(officer)
            try:
                await self.graph.run(self.ctx.repo.task(task["id"]) or task)
            except asyncio.CancelledError:
                self.ctx.repo.update_task(task["id"], status="cancelled", finished_at=now_iso())
                raise
            except Exception as exc:  # noqa: BLE001 - one failed scene must never stop the squad
                logger.exception("assignment %s for %s failed", task["id"], officer)
                self.ctx.repo.update_task(task["id"], status="failed", error=f"{type(exc).__name__}: {exc}"[:300], finished_at=now_iso())
            finally:
                await self.ctx.locks.release_all(task["id"])
                self.current.pop(officer, None)
                self.preempt.discard(officer)
                await self.stage.officer_changed(officer)

    async def _sleep(self, officer: str, game_seconds: float) -> None:
        ev = self.wake[officer]
        ev.clear()
        try:
            await asyncio.wait_for(ev.wait(), timeout=max(0.05, self.ctx.clock.real(game_seconds)))
        except asyncio.TimeoutError:
            pass

    async def deliver_reports(self) -> None:
        """Aryan takes his partners' radio reports between his own scenes."""
        for row in self.ctx.repo.reports(self.ctx.sid, statuses=["ready"]):
            await self.stage.wait_running()
            if self.stage.winding_down():
                return
            await deliver_report(self.ctx, self.runner, row)


async def deliver_report(ctx: SessionContext, runner: SceneRunner, row: dict[str, Any]) -> None:
    """A partner's radio report on Aryan's thread; Aryan learns what it contains."""
    ctx.repo.update_report(row["id"], status="delivering")
    partner = row["officer_id"]
    report = Debrief.model_validate(row["report"])
    scene = await runner.open_scene("report", "hero", [partner, "hero"], f"{ctx.first(partner)} reports in", row["task_id"])
    if report.spoken:
        await runner.say(scene, partner, "hero", "report", report.spoken, learners={"hero": "report"})
    await runner.say(scene, "hero", partner, "ack", [runner.report_ack(partner)])
    ctx.repo.update_report(row["id"], status="delivered", delivered_at=now_iso())
    await runner.close_scene(scene, report.headline)
