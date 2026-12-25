"""Live session registry: wires the per-session components and owns their asyncio tasks."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from fastapi import WebSocket

from case_engine.case_loader import load_any_case
from case_engine.clock import Clock
from case_engine.deps import SessionContext
from case_engine.events import Attach, Hangup, Inbox, Shutdown, UiCommand
from case_engine.knowledge import KnowledgeStore
from case_engine.llm.gateway import LLMGateway
from case_engine.locks import CharacterLocks
from case_engine.memory import MemoryStore
from case_engine.npc_graph import NpcAgent
from case_engine.show import Show
from persistence.repo import Repo
from settings import Settings

logger = logging.getLogger(__name__)


class UiHub:
    def __init__(self) -> None:
        self.clients: set[WebSocket] = set()

    def add(self, ws: WebSocket) -> None:
        self.clients.add(ws)

    def remove(self, ws: WebSocket) -> None:
        self.clients.discard(ws)

    async def broadcast(self, event: dict[str, Any]) -> None:
        data = json.dumps(event)
        for ws in list(self.clients):
            try:
                await ws.send_text(data)
            except Exception:
                self.clients.discard(ws)


def build_context(sid: str, repo: Repo, settings: Settings, gateway: LLMGateway, clock: Clock, post: Any) -> SessionContext:
    session = repo.get_session(sid)
    if session is None:
        raise KeyError(sid)
    case = load_any_case(session["case_id"], repo, session["variant_id"], seed=session["seed"],
                         randomize=settings.game_randomize_code, directory=settings.cases_dir)
    memory = MemoryStore(repo, case, sid, session["chief_name"])
    npc = NpcAgent(case, repo, gateway, clock, memory, sid)
    return SessionContext(
        sid=sid, case=case, repo=repo, settings=settings, clock=clock, gateway=gateway, memory=memory,
        knowledge=KnowledgeStore(repo, case, sid), npc=npc, locks=CharacterLocks(),
        chief_name=session["chief_name"], address=session["chief_address"], post=post,
    )


class SessionRuntime:
    def __init__(self, sid: str, repo: Repo, settings: Settings, gateway: LLMGateway, clock: Clock) -> None:
        self.sid = sid
        self.inbox = Inbox()
        self.ctx = build_context(sid, repo, settings, gateway, clock, self.inbox.put)
        self.ui = UiHub()
        self.show = Show(self.ctx, self.ui, self.inbox)
        self._task: asyncio.Task | None = None

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self.show.run(), name=f"show-{self.sid}")

    async def stop(self) -> None:
        if self._task is not None:
            self.inbox.put(Shutdown())
            try:
                await asyncio.wait_for(self._task, timeout=10)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                self._task.cancel()
            self._task = None

    def post(self, event: object) -> None:
        self.inbox.put(event)

    def attach(self, transport: Any) -> None:
        self.inbox.put(Attach(transport))

    def detach(self, transport: Any, reason: str = "hangup") -> None:
        self.inbox.put(Hangup(reason=reason, transport=transport))

    async def submit(self, payload: dict[str, Any], timeout: float = 60.0) -> dict[str, Any]:
        future: asyncio.Future = asyncio.get_running_loop().create_future()
        self.inbox.put(UiCommand(payload, future))
        return await asyncio.wait_for(future, timeout)

    def snapshot(self) -> dict[str, Any]:
        return self.show.projection.snapshot(self.show.runtime_info())


class Registry:
    def __init__(self, repo: Repo, settings: Settings, gateway: LLMGateway, clock: Clock) -> None:
        self.repo = repo
        self.settings = settings
        self.gateway = gateway
        self.clock = clock
        self.runtimes: dict[str, SessionRuntime] = {}

    def get(self, sid: str) -> SessionRuntime | None:
        runtime = self.runtimes.get(sid)
        if runtime is None:
            if self.repo.get_session(sid) is None:
                return None
            runtime = SessionRuntime(sid, self.repo, self.settings, self.gateway, self.clock)
            self.runtimes[sid] = runtime
            runtime.start()
        return runtime

    async def shutdown(self) -> None:
        for runtime in list(self.runtimes.values()):
            await runtime.stop()
        self.runtimes.clear()
        await self.gateway.aclose()
