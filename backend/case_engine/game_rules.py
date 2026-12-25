"""Deterministic game rules: archive vault, the Chief's SMS tip, investigation progress, verdict and score."""

from __future__ import annotations

from typing import Any

from case_engine.deps import SessionContext


class GameRules:
    def __init__(self, ctx: SessionContext) -> None:
        self.ctx = ctx
        self.case = ctx.case
        never = {r.item for c in self.case.characters.values() for r in c.knowledge if r.level == "never"}
        briefing = set(self.case.case.briefing.get("items", []))
        self.key_items = sorted(i.id for i in self.case.items.values() if i.importance >= 2 and i.id not in never and i.id not in briefing)

    def session(self) -> dict[str, Any]:
        return self.ctx.repo.get_session(self.ctx.sid) or {}

    # ---- vault (classic case only) ---------------------------------------------------------------
    def vault(self) -> dict[str, Any]:
        return dict(self.session().get("vault") or {})

    def refresh_vault_visibility(self) -> bool:
        if self.case.vault is None:
            return False
        vault = self.vault()
        known = self.ctx.knowledge.known("hero")
        if not vault.get("visible") and any(i in known for i in self.case.vault.discovered_by):
            vault["visible"] = True
            self.ctx.repo.update_session(self.ctx.sid, vault=vault)
            return True
        return False

    def unlock_vault(self) -> bool:
        if self.case.vault is None:
            return False
        vault = self.vault()
        if vault.get("unlocked"):
            return False
        vault.update(unlocked=True, visible=True)
        self.ctx.repo.update_session(self.ctx.sid, vault=vault)
        return True

    # ---- tip -------------------------------------------------------------------------------------
    def tip_due(self) -> bool:
        tip = self.case.variant.tip
        if tip is None or not self.ctx.settings.game_tip_enabled:
            return False
        session = self.session()
        if session.get("tip") or session.get("phase") != "investigation":
            return False
        trig = tip.trigger
        if trig.vault_unlocked and self.vault().get("unlocked"):
            return True
        if trig.hero_items_gte is not None:
            facts = [i for i in self.ctx.knowledge.team_known() if i in self.case.items]
            if len(facts) >= trig.hero_items_gte:
                return True
        if trig.elapsed_s_gte is not None:
            if self.ctx.clock.now() - (session.get("started_g") or self.ctx.clock.now()) >= trig.elapsed_s_gte:
                return True
        return False

    # ---- progress, verdict, score ------------------------------------------------------------------
    def progress(self) -> float:
        if not self.key_items:
            return 0.0
        known = self.ctx.knowledge.team_known()
        return round(sum(1 for i in self.key_items if i in known) / len(self.key_items), 3)

    def pillars(self) -> list[dict[str, Any]]:
        return self.ctx.knowledge.pillars()

    def verdict(self, accused: str) -> dict[str, Any]:
        pillars = self.pillars()
        established = sum(1 for p in pillars if p["established"])
        required = self.case.variant.required_pillars
        if accused == self.case.culprit:
            outcome = "correct_strong" if established >= required else "correct_weak"
        else:
            outcome = "wrong"
        return {"outcome": outcome, "accused_id": accused, "culprit_id": self.case.culprit, "pillars": pillars,
                "established": established, "required": required}

    def score(self, guess: dict[str, Any] | None) -> tuple[int, str, dict[str, Any]]:
        """The Chief's score: only a correct final call scores, and it scores more the earlier it was locked."""
        correct = bool(guess) and guess.get("suspect_id") == self.case.culprit
        if not correct:
            return 0, "D" if guess else "-", {"correct": 0, "early_bonus": 0, "before_closing": 0}
        progress = float(guess.get("progress", 1.0))
        parts = {"correct": 50, "early_bonus": round(40 * max(0.0, 1.0 - progress)),
                 "before_closing": 10 if guess.get("phase") == "investigation" else 0}
        total = sum(parts.values())
        rank = "S" if total >= 90 else "A" if total >= 75 else "B" if total >= 60 else "C"
        return total, rank, parts
