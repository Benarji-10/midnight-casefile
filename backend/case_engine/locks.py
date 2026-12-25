"""One officer per character at a time; a waiting officer gives up after a bounded wait (ARCHITECTURE.md §4.3)."""

from __future__ import annotations

import asyncio

FOREGROUND = "fg"


class CharacterLocks:
    def __init__(self) -> None:
        self._holders: dict[str, str] = {}
        self._preempt: set[str] = set()
        self._cond: asyncio.Condition | None = None

    def _condition(self) -> asyncio.Condition:
        if self._cond is None:
            self._cond = asyncio.Condition()
        return self._cond

    def holder(self, cid: str) -> str | None:
        return self._holders.get(cid)

    def try_acquire(self, cid: str, holder: str) -> bool:
        current = self._holders.get(cid)
        if current not in (None, holder):
            return False
        self._holders[cid] = holder
        return True

    async def acquire(self, cid: str, holder: str, timeout_real: float) -> bool:
        cond = self._condition()
        async with cond:
            try:
                await asyncio.wait_for(cond.wait_for(lambda: self._holders.get(cid) in (None, holder)), timeout_real)
            except asyncio.TimeoutError:
                return False
            self._holders[cid] = holder
            return True

    async def release(self, cid: str, holder: str) -> None:
        cond = self._condition()
        async with cond:
            if self._holders.get(cid) == holder:
                del self._holders[cid]
                self._preempt.discard(cid)
            cond.notify_all()

    async def release_all(self, holder: str) -> None:
        for cid in [c for c, h in self._holders.items() if h == holder]:
            await self.release(cid, holder)

    async def release_all_holders(self) -> None:
        cond = self._condition()
        async with cond:
            self._holders.clear()
            self._preempt.clear()
            cond.notify_all()

    def request_preempt(self, cid: str) -> None:
        self._preempt.add(cid)

    def preempt_requested(self, cid: str) -> bool:
        return cid in self._preempt
