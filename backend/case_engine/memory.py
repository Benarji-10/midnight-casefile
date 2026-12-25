"""MemoryStore: each character's private narrative log used to build prompts (ARCHITECTURE.md §8.6)."""

from __future__ import annotations

from case_engine.models import LoadedCase
from persistence.repo import Repo


class MemoryStore:
    def __init__(self, repo: Repo, case: LoadedCase, sid: str, chief_name: str = "") -> None:
        self.repo = repo
        self.case = case
        self.sid = sid
        self.chief_name = chief_name

    def add(
        self,
        owner: str,
        kind: str,
        content: str,
        *,
        counterpart: str | None = None,
        conversation_id: str | None = None,
        utterance_id: int | None = None,
    ) -> None:
        if owner not in self.case.characters or self.case.char(owner).kind == "control":
            return
        self.repo.add_memory(
            self.sid, owner, kind, content, counterpart_id=counterpart, conversation_id=conversation_id, utterance_id=utterance_id
        )

    def render(self, owner: str, limit: int = 14) -> str:
        rows = self.repo.memories(self.sid, owner, limit)
        lines = []
        for row in rows:
            who = row.get("counterpart_id")
            prefix = f"[with {self.case.name_of(who, self.chief_name)}] " if who else ""
            lines.append(f"- {prefix}{row['content']}")
        return "\n".join(lines) or "- (nothing yet)"
