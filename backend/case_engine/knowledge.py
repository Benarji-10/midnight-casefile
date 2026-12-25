"""KnowledgeStore: who knows which items and claims, with provenance (ARCHITECTURE.md §7.1).

Holders are characters (officers learn in scenes) plus the pseudo-holder `chief` (the player's phone tip).
The *team* is the three officers; the board shows everything the team has learned.
"""

from __future__ import annotations

from typing import Any

from case_engine.models import LoadedCase
from persistence.repo import Repo

SOURCE_LABELS = {
    "briefing": "case briefing",
    "heard": "heard from {speaker}",
    "report": "{speaker} reported it",
    "whisper": "{speaker} radioed it in",
    "assignment": "Aryan briefed you",
    "chief": "the Chief passed it on",
    "sms": "anonymous tip",
    "vault": "DVR archive",
}


class KnowledgeStore:
    def __init__(self, repo: Repo, case: LoadedCase, sid: str) -> None:
        self.repo = repo
        self.case = case
        self.sid = sid
        self.team = [o.id for o in case.officers]

    def learn(
        self, holder: str, ident: str, source_kind: str, source_ref: str | None = None, speaker_id: str | None = None
    ) -> bool:
        return self.repo.learn(self.sid, holder, ident, self.case.item_type(ident), source_kind, source_ref, speaker_id)

    def knows(self, holder: str, ident: str) -> bool:
        return self.repo.knows(self.sid, holder, ident)

    def known(self, holder: str) -> set[str]:
        return self.repo.known_ids(self.sid, holder)

    def rows(self, holder: str) -> list[dict[str, Any]]:
        return self.repo.knowledge(self.sid, holder)

    def team_rows(self) -> list[dict[str, Any]]:
        """The first time any officer learned each item, in discovery order."""
        first: dict[str, dict[str, Any]] = {}
        for row in self.repo.knowledge_of(self.sid, self.team):
            first.setdefault(row["item_id"], row)
        return sorted(first.values(), key=lambda r: r["seq"])

    def team_known(self) -> set[str]:
        return {r["item_id"] for r in self.repo.knowledge_of(self.sid, self.team)}

    def source_label(self, row: dict[str, Any]) -> str:
        template = SOURCE_LABELS.get(row["source_kind"], row["source_kind"])
        speaker = row.get("speaker_id")
        name = self.case.name_of(speaker) if speaker else "someone"
        return template.format(speaker=name)

    def knowledge_block(self, holder: str, only: set[str] | None = None) -> str:
        lines = []
        for row in self.rows(holder):
            ident = row["item_id"]
            if only is not None and ident not in only:
                continue
            label = self.case.label(ident)
            if row["item_type"] == "claim":
                label = f"STATEMENT (may be false): {label}"
            lines.append(f"- {ident}: {label} ({self.source_label(row)})")
        return "\n".join(lines) or "- (none)"

    def pillars(self) -> list[dict[str, Any]]:
        """Aryan's case file against the culprit (evaluated on the lead investigator's knowledge)."""
        known = self.known("hero")
        out = []
        for pillar in self.case.variant.pillars:
            established = any(all(i in known for i in combo) for combo in pillar.any_of)
            out.append({"id": pillar.id, "label": pillar.label, "established": established})
        return out
