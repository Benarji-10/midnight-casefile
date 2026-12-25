"""The audible channel: line-by-line playback estimates for the Chief's call or browser speaker.

Twilio (and the browser simulator) play text frames in the order they arrive, so the channel keeps one
cursor: each line starts when the previous one is estimated to end. `play()` returns an awaitable that
resolves when the line has finished playing, or immediately when the Chief barges in.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field

from case_engine.clock import Clock


def estimate_seconds(text: str, words_per_s: float, start_s: float = 0.0) -> float:
    return start_s + max(1, len(text.split())) / max(0.5, words_per_s)


@dataclass
class Playback:
    start: float
    end: float
    done: asyncio.Future = field(repr=False)
    handle: asyncio.TimerHandle | None = field(default=None, repr=False)
    interrupted: bool = False


class AudioChannel:
    def __init__(self, clock: Clock, tts_start_s: float, words_per_s: float) -> None:
        self.clock = clock
        self.tts_start_s = tts_start_s
        self.words_per_s = max(0.5, words_per_s)
        self.cursor_end = 0.0
        self._pending: list[Playback] = []

    def duration(self, text: str) -> float:
        return estimate_seconds(text, self.words_per_s)

    def play(self, text: str) -> Playback:
        now = self.clock.now()
        start = max(now + self.tts_start_s, self.cursor_end)
        end = start + self.duration(text)
        self.cursor_end = end
        fut: asyncio.Future = asyncio.get_running_loop().create_future()
        pb = Playback(start=start, end=end, done=fut)
        pb.handle = self.clock.call_later(end - now, self._finish, pb, False)
        self._pending.append(pb)
        return pb

    def _finish(self, pb: Playback, interrupted: bool) -> None:
        if pb.handle:
            pb.handle.cancel()
        pb.interrupted = interrupted
        if not pb.done.done():
            pb.done.set_result(interrupted)
        if pb in self._pending:
            self._pending.remove(pb)

    def interrupt(self) -> int:
        """The Chief spoke over the audio: everything queued on the call is cut."""
        cut = list(self._pending)
        for pb in cut:
            self._finish(pb, True)
        self.cursor_end = self.clock.now()
        return len(cut)

    def idle(self, gap: float = 0.0) -> bool:
        return not self._pending and self.clock.now() >= self.cursor_end + gap

    def clear(self) -> None:
        self.interrupt()
        self.cursor_end = 0.0
