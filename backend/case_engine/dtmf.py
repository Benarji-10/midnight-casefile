"""Keypad grammar for the Chief (ARCHITECTURE.md §8.1). Timers are scheduled by the Show.

IDLE: a digit is an immediate quick action (7/8/9 listen to Meera/Kabir/Aryan, 0 status, 1-4 suspect card);
`*` starts a guess (then a suspect key, then `#` to lock it, `*` to cancel); `#` pauses or resumes.
"""

from __future__ import annotations

from dataclasses import dataclass

SELECT_TIMEOUT_S = 8.0
CONFIRM_TIMEOUT_S = 10.0


@dataclass
class QuickAction:
    digit: str


@dataclass
class PauseToggle:
    pass


@dataclass
class GuessPrompt:
    pass


@dataclass
class GuessRequest:
    digit: str


@dataclass
class GuessConfirm:
    pass


@dataclass
class GuessCancel:
    silent: bool = False


@dataclass
class Invalid:
    reason: str


Command = QuickAction | PauseToggle | GuessPrompt | GuessRequest | GuessConfirm | GuessCancel | Invalid
Timer = tuple[int, float]


class DtmfMachine:
    def __init__(self) -> None:
        self.state = "IDLE"
        self.choice = ""
        self.token = 0

    def _timer(self, seconds: float) -> Timer:
        self.token += 1
        return (self.token, seconds)

    def _reset(self) -> None:
        self.state, self.choice = "IDLE", ""
        self.token += 1

    def feed(self, digit: str) -> tuple[list[Command], Timer | None]:
        d = digit.strip()[:1]
        if not d:
            return [], None
        if self.state == "IDLE":
            if d.isdigit():
                return [QuickAction(d)], None
            if d == "*":
                self.state = "GUESS_SELECT"
                return [GuessPrompt()], self._timer(SELECT_TIMEOUT_S)
            if d == "#":
                return [PauseToggle()], None
            return [], None
        if self.state == "GUESS_SELECT":
            if d in "1234" and d.isdigit():
                self.state, self.choice = "GUESS_CONFIRM", d
                return [GuessRequest(d)], self._timer(CONFIRM_TIMEOUT_S)
            if d == "*":
                self._reset()
                return [GuessCancel()], None
            return [Invalid("not_a_suspect")], self._timer(SELECT_TIMEOUT_S)
        if self.state == "GUESS_CONFIRM":
            if d == "#":
                self._reset()
                return [GuessConfirm()], None
            if d == "*":
                self._reset()
                return [GuessCancel()], None
            return [], self._timer(CONFIRM_TIMEOUT_S)
        return [], None

    def timeout(self, token: int) -> list[Command]:
        if token != self.token:
            return []
        state = self.state
        self._reset()
        if state == "GUESS_SELECT":
            return [GuessCancel(silent=True)]
        if state == "GUESS_CONFIRM":
            return [GuessCancel()]
        return []
