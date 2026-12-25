"""Show inbox events and the inbox itself (single consumer, peekable for merged speech)."""

from __future__ import annotations

import asyncio
from collections import deque
from dataclasses import dataclass
from typing import Any


@dataclass
class Setup:
    transport_kind: str
    call_sid: str = ""
    caller: str = ""
    reconnect: bool = False
    acks: bool = False  # the browser simulator reports when each line is actually spoken


@dataclass
class ChiefSpeech:
    text: str


@dataclass
class ChiefDtmf:
    digit: str


@dataclass
class Interrupt:
    prefix: str | None
    duration_ms: int | None = None


@dataclass
class RelayInfo:
    name: str
    value: Any


@dataclass
class RelayError:
    description: str


@dataclass
class Hangup:
    reason: str = "hangup"
    transport: Any = None


@dataclass
class Attach:
    transport: Any


@dataclass
class UiCommand:
    payload: dict[str, Any]
    future: asyncio.Future | None = None


@dataclass
class DtmfTimeout:
    token: int


@dataclass
class HoldRelease:
    token: int


@dataclass
class TipCheck:
    pass


@dataclass
class TipFallback:
    pass


@dataclass
class CaseCheck:
    """Posted after knowledge changes or an idle crew: is it time for Aryan to wrap up?"""


@dataclass
class ClosingTimeout:
    token: int


@dataclass
class EndCall:
    pass


@dataclass
class Shutdown:
    pass


class Inbox:
    def __init__(self) -> None:
        self._items: deque[object] = deque()
        self._event: asyncio.Event | None = None

    def _ev(self) -> asyncio.Event:
        if self._event is None:
            self._event = asyncio.Event()
        return self._event

    def put(self, item: object) -> None:
        self._items.append(item)
        self._ev().set()

    async def get(self) -> object:
        while not self._items:
            ev = self._ev()
            ev.clear()
            await ev.wait()
        return self._items.popleft()

    def has(self, kind: type) -> bool:
        return any(isinstance(i, kind) for i in self._items)

    def take(self, kind: type) -> list[Any]:
        taken = [i for i in self._items if isinstance(i, kind)]
        if taken:
            self._items = deque(i for i in self._items if not isinstance(i, kind))
        return taken
