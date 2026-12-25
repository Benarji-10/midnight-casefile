"""Contradiction detection for the Hero and whisper candidates for listening partners."""

from __future__ import annotations

from case_engine.models import ContradictionDef, LoadedCase
from persistence.repo import Repo


def new_contradictions(case: LoadedCase, repo: Repo, sid: str) -> list[ContradictionDef]:
    """Contradictions whose claim AND at least one refuting item are now known to the Hero."""
    known = repo.known_ids(sid, "hero")
    found = {r["contradiction_id"] for r in repo.contradictions_found(sid)}
    out = []
    for con in case.contradictions.values():
        if con.id in found or con.claim not in known:
            continue
        if any(i in known for i in con.refuted_by) and repo.add_contradiction_found(sid, con.id):
            out.append(con)
    return out


def whisper_candidate(
    case: LoadedCase, repo: Repo, sid: str, partner_id: str, claims: list[str]
) -> tuple[ContradictionDef, str] | None:
    """A refuting item the partner knows but the Hero doesn't, for a claim just asserted."""
    if not claims:
        return None
    partner_known = repo.known_ids(sid, partner_id)
    hero_known = repo.known_ids(sid, "hero")
    for con in case.contradictions.values():
        if con.claim not in claims:
            continue
        for item in con.refuted_by:
            if item in partner_known and item not in hero_known:
                return con, item
    return None
