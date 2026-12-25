"""Injectable game clock. `scale < 1` speeds up every timer (tests use GAME_TIME_SCALE=0.01)."""

from __future__ import annotations

import asyncio
import time
from typing import Any, Callable


class Clock:
    def __init__(self, scale: float = 1.0) -> None:
        self.scale = max(float(scale), 1e-6)

    def now(self) -> float:
        """Game seconds (real seconds divided by the scale)."""
        return time.time() / self.scale

    def real(self, game_seconds: float) -> float:
        return max(0.0, game_seconds) * self.scale

    async def sleep(self, game_seconds: float) -> None:
        await asyncio.sleep(self.real(game_seconds))

    def call_later(self, game_seconds: float, callback: Callable[..., Any], *args: Any) -> asyncio.TimerHandle:
        return asyncio.get_running_loop().call_later(self.real(game_seconds), callback, *args)


class ManualClock(Clock):
    """Game time that only moves when someone sleeps: headless investigations run in milliseconds."""

    def __init__(self, start: float = 1_000_000.0) -> None:
        super().__init__(1.0)
        self._now = start

    def now(self) -> float:
        return self._now

    def real(self, game_seconds: float) -> float:
        return 0.0

    async def sleep(self, game_seconds: float) -> None:
        self._now += max(0.0, game_seconds)
        await asyncio.sleep(0)

    def call_later(self, game_seconds: float, callback: Callable[..., Any], *args: Any) -> asyncio.TimerHandle:
        return asyncio.get_running_loop().call_later(0, callback, *args)
