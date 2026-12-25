"""One officer assignment as a LangGraph agent (ARCHITECTURE.md §8.4).

brief -> acquire -> act -> debrief -> END   (a vault assignment skips `acquire`; a busy target ends early)
"""

from __future__ import annotations

import logging
import random
from typing import Any, Callable, TypedDict

from langgraph.graph import END, START, StateGraph

from case_engine.deps import SessionContext
from case_engine.scene_runner import SceneResult, SceneRunner
from case_engine.stage import Stage
from case_engine.templates import OFFICER, digits_words, render as fill
from persistence.repo import now_iso

logger = logging.getLogger(__name__)
ACQUIRE_WAIT_S = 30.0


class AssignmentState(TypedDict, total=False):
    task: dict[str, Any]
    officer: str
    spec: dict[str, Any]
    acquired: bool
    result: SceneResult | None
    trace: list[dict[str, Any]]


class OfficerGraph:
    def __init__(self, ctx: SessionContext, stage: Stage, runner: SceneRunner, on_report: Callable[[dict[str, Any]], None],
                 on_vault: Callable[[], bool]) -> None:
        self.ctx = ctx
        self.case = ctx.case
        self.stage = stage
        self.runner = runner
        self.on_report = on_report
        self.on_vault = on_vault
        self._rng = random.Random(ctx.sid + "-take")
        g = StateGraph(AssignmentState)
        g.add_node("brief", self._brief)
        g.add_node("acquire", self._acquire)
        g.add_node("act", self._act)
        g.add_node("debrief", self._debrief)
        g.add_edge(START, "brief")
        g.add_conditional_edges("brief", lambda s: "act" if s["spec"].get("kind") == "vault" else "acquire",
                                {"act": "act", "acquire": "acquire"})
        g.add_conditional_edges("acquire", lambda s: "act" if s.get("acquired") else "end", {"act": "act", "end": END})
        g.add_edge("act", "debrief")
        g.add_edge("debrief", END)
        self.graph = g.compile()

    async def run(self, task: dict[str, Any]) -> AssignmentState:
        return await self.graph.ainvoke(
            {"task": task, "officer": task["officer_id"], "spec": dict(task.get("spec") or {}), "acquired": False, "result": None,
             "trace": []},
            config={"recursion_limit": 20},
        )

    # ---- nodes ---------------------------------------------------------------------------------------
    async def _brief(self, state: AssignmentState) -> dict[str, Any]:
        ctx, task, officer, spec = self.ctx, state["task"], state["officer"], state["spec"]
        refs = [r for r in spec.get("referenced_items", []) if r in self.case.items or r in self.case.lies]
        if task["source"] == "chief":
            for ref in refs:
                ctx.knowledge.learn(officer, ref, "chief", speaker_id="chief")
        elif officer == "hero":
            line = spec.get("line") or ""
            if line:
                scene = await self.runner.open_scene("plan", "hero", ["hero", "chief"], "Aryan's next move", task["id"])
                await self.runner.say(scene, "hero", "chief", "aside", [self.runner.seg(line)])
                await self.runner.close_scene(scene)
        else:
            target = spec.get("target")
            instruction = spec.get("line") or task.get("instruction_text") or "take the next lead."
            if not instruction.lower().startswith(ctx.first(officer).lower()):
                instruction = fill(OFFICER["assign"], partner_first=ctx.first(officer), instruction=instruction)
            title = f"Aryan briefs {ctx.first(officer)}" + (f" on {ctx.first(target)}" if target else "")
            scene = await self.runner.open_scene("radio", officer, ["hero", officer], title, task["id"])
            await self.runner.say(scene, "hero", officer, "assign", [self.runner.seg(instruction, items=[r for r in refs if r in self.case.items])],
                                  learners={officer: "assignment"})
            takes = self.case.char(officer).persona.get("take_lines") or [OFFICER["take"]]
            await self.runner.say(scene, officer, "hero", "ack", [self.runner.seg(self._rng.choice(takes))])
            await self.runner.close_scene(scene)
        return {"trace": [*state["trace"], {"node": "brief", "source": task["source"]}]}

    async def _acquire(self, state: AssignmentState) -> dict[str, Any]:
        ctx, task, target = self.ctx, state["task"], state["spec"].get("target")
        if not target or not self.case.is_npc(target):
            ctx.repo.update_task(task["id"], status="skipped", error="no target", finished_at=now_iso())
            return {"acquired": False}
        ok = ctx.locks.try_acquire(target, task["id"]) or await ctx.locks.acquire(target, task["id"], timeout_real=ctx.clock.real(ACQUIRE_WAIT_S))
        if not ok:
            ctx.repo.update_task(task["id"], status="skipped", error=f"{target} was busy", finished_at=now_iso())
        return {"acquired": ok, "trace": [*state["trace"], {"node": "acquire", "target": target, "ok": ok}]}

    async def _act(self, state: AssignmentState) -> dict[str, Any]:
        ctx, task, officer, spec = self.ctx, state["task"], state["officer"], state["spec"]
        if spec.get("kind") == "vault":
            await self._open_vault(officer, task)
            return {"result": None, "trace": [*state["trace"], {"node": "act", "vault": True}]}
        target = spec["target"]
        try:
            chief_order = task.get("instruction_text", "") if task["source"] == "chief" else ""
            result = await self.runner.interview(task["id"], officer, target, spec, chief_order=chief_order)
        finally:
            await ctx.locks.release(target, task["id"])
        return {"result": result, "trace": [*state["trace"], {"node": "act", "turns": result.turns, "ended": result.ended}]}

    async def _debrief(self, state: AssignmentState) -> dict[str, Any]:
        ctx, task, officer, result = self.ctx, state["task"], state["officer"], state.get("result")
        findings = result.findings if result else []
        if officer != "hero" and findings:
            target = state["spec"].get("target")
            label = f"questioning {ctx.name(target)}" if target else "following a lead"
            report = await self.runner.debrief(officer, "hero", label, findings, ctx.first(target) if target else "them")
            row = ctx.repo.create_report(ctx.sid, task["id"], officer, report.model_dump())
            self.on_report(row)
        ctx.repo.update_task(task["id"], status="done", finished_at=now_iso(), result={
            "findings": [f.id for f in findings], "turns": result.turns if result else 0, "ended": result.ended if result else "",
            "scene_id": result.scene_id if result else None})
        return {"trace": [*state["trace"], {"node": "debrief", "findings": len(findings)}]}

    async def _open_vault(self, officer: str, task: dict[str, Any]) -> None:
        vault = self.case.vault
        if vault is None:
            return
        scene = await self.runner.open_scene("vault", officer, [officer, "control"], vault.label.capitalize(), task["id"])
        await self.runner.say(scene, officer, None, "action",
                              [self.runner.seg(fill(OFFICER["vault_try"], code_words=digits_words(self.case.vault_code or "")))])
        if self.on_vault():
            await self.runner.say(scene, "control", officer, "narration", [self.runner.seg(vault.success_line, items=list(vault.unlocks))],
                                  learners={officer: "vault", "hero": "vault"})
        await self.runner.close_scene(scene, vault.label)
