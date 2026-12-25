"""Presentation interface between the investigation (scenes) and whoever shows it.

`Show` implements it for live play (UI events, audio, pacing, the Chief's hold/pause). `HeadlessStage`
implements it for simulations: no UI, no audio, every line simply takes its estimated time on the clock.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

from case_engine.audio import estimate_seconds
from case_engine.deps import SessionContext
from case_engine.events import CaseCheck
from case_engine.llm.schemas import Segment


@dataclass
class Line:
    utterance_id: int
    scene_id: str
    thread: str
    speaker_id: str
    addressee_id: str | None
    kind: str
    segments: list[Segment]
    team_new: list[str] = field(default_factory=list)
    suspect_update: str | None = None
    chief_channel: bool = False

    @property
    def text(self) -> str:
        return " ".join(s.text for s in self.segments)


class Stage(Protocol):
    async def perform(self, line: Line) -> None: ...

    async def scene_started(self, scene: dict[str, Any]) -> None: ...

    async def scene_ended(self, scene: dict[str, Any]) -> None: ...

    async def thinking(self, thread: str, speaker_id: str, on: bool) -> None: ...

    async def officer_changed(self, officer_id: str) -> None: ...

    async def wait_running(self) -> None: ...

    def preempt_requested(self, officer_id: str) -> bool: ...

    def winding_down(self) -> bool: ...


class HeadlessStage:
    """Runs scenes with no UI or audio; used to check that generated cases are solvable."""

    def __init__(self, ctx: SessionContext) -> None:
        self.ctx = ctx
        self.lines = 0
        self.preempt: set[str] = set()
        self.stop = False

    async def perform(self, line: Line) -> None:
        self.lines += 1
        await self.ctx.clock.sleep(estimate_seconds(line.text, self.ctx.settings.words_per_s, self.ctx.settings.tts_start_s))
        if line.team_new:
            self.ctx.post(CaseCheck())

    async def scene_started(self, scene: dict[str, Any]) -> None:
        return None

    async def scene_ended(self, scene: dict[str, Any]) -> None:
        return None

    async def thinking(self, thread: str, speaker_id: str, on: bool) -> None:
        return None

    async def officer_changed(self, officer_id: str) -> None:
        return None

    async def wait_running(self) -> None:
        return None

    def preempt_requested(self, officer_id: str) -> bool:
        return self.stop or officer_id in self.preempt

    def winding_down(self) -> bool:
        return self.stop
