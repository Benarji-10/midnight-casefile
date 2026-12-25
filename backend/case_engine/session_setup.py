"""Create a new game session: IDs, join code, NPC state and briefing knowledge for the squad."""

from __future__ import annotations

import random
import string
from typing import Any

from case_engine.clock import Clock
from case_engine.models import LoadedCase
from persistence.repo import Repo

ADDRESS_FORMS = ("Chief", "Sir", "Ma'am")


def _unique(make: Any, exists: Any) -> str:
    for _ in range(50):
        value = make()
        if not exists(value):
            return value
    raise RuntimeError("could not allocate a unique identifier")


def clean_address(address: str) -> str:
    value = " ".join(address.split())[:24]
    return value or "Chief"


def create_session(
    repo: Repo,
    case: LoadedCase,
    clock: Clock,
    *,
    chief_name: str = "",
    address: str = "Chief",
    seed: int = 0,
    sms_number: str = "",
    settings: dict[str, Any] | None = None,
) -> dict[str, Any]:
    rng = random.SystemRandom()
    sid = _unique(lambda: "S-" + "".join(rng.choice(string.ascii_uppercase + string.digits) for _ in range(4)),
                  lambda v: repo.get_session(v) is not None)
    join_code = _unique(lambda: f"{rng.randint(0, 9999):04d}", lambda v: repo.session_by_join_code(v) is not None)
    repo.create_session(
        id=sid,
        join_code=join_code,
        case_id=case.id,
        variant_id=case.variant.id,
        seed=seed,
        chief_name=" ".join(chief_name.split())[:60] or "DCP Sharma",
        chief_address=clean_address(address),
        phase="briefing",
        focus_id="hero",
        paused=False,
        mode="sim",
        sms_number=sms_number.strip() or None,
        settings=settings or {},
    )
    for char in case.characters.values():
        if char.kind not in ("suspect", "precinct"):
            continue
        psych = char.psych
        repo.create_char_state(
            sid,
            char.id,
            stress=psych.stress if psych else 10.0,
            trust=psych.trust if psych else 80.0,
            active_lies=case.initial_active_lies(char.id),
            broken_lies=[],
        )
    for officer in case.officers:
        for item in case.case.briefing.get("items", []):
            repo.learn(sid, officer.id, item, case.item_type(item), "briefing")
    return repo.get_session(sid)  # type: ignore[return-value]
