"""Per-session dependency bundle shared by the Show, agents and officer workers."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from case_engine.clock import Clock
from case_engine.knowledge import KnowledgeStore
from case_engine.llm.gateway import LLMGateway
from case_engine.locks import CharacterLocks
from case_engine.memory import MemoryStore
from case_engine.models import LoadedCase
from case_engine.npc_graph import NpcAgent
from persistence.repo import Repo
from settings import Settings


@dataclass
class SessionContext:
    sid: str
    case: LoadedCase
    repo: Repo
    settings: Settings
    clock: Clock
    gateway: LLMGateway
    memory: MemoryStore
    knowledge: KnowledgeStore
    npc: NpcAgent
    locks: CharacterLocks
    chief_name: str
    address: str
    post: Callable[[object], None]

    @property
    def hero_name(self) -> str:
        return self.case.hero.name

    @property
    def hero_first(self) -> str:
        return self.case.hero.first_name

    def name(self, cid: str) -> str:
        return self.case.name_of(cid, self.chief_name)

    def first(self, cid: str) -> str:
        return self.case.first_of(cid, self.chief_name)
