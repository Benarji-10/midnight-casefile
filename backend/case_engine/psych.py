"""Stress/trust model (ARCHITECTURE.md §8.6)."""

from __future__ import annotations

from dataclasses import dataclass

from case_engine.models import Psych

BASE_STRESS = {"neutral": 1, "empathy": -4, "rapport": -3, "pressure": 10, "evidence": 6, "accusation": 15, "small_talk": -2}
BASE_TRUST = {"neutral": 0, "empathy": 7, "rapport": 6, "pressure": -5, "evidence": 0, "accusation": -8, "small_talk": 2}
DECAY_PER_MINUTE = 3.0
LAWYER_SECONDS = 90.0


@dataclass
class PsychDelta:
    stress: float = 0.0
    trust: float = 0.0

    def __add__(self, other: "PsychDelta") -> "PsychDelta":
        return PsychDelta(self.stress + other.stress, self.trust + other.trust)


def clamp(value: float) -> float:
    return max(0.0, min(100.0, value))


def tactic_delta(psych: Psych, tactic: str, speaker_style: dict[str, float] | None) -> PsychDelta:
    t = tactic if tactic in BASE_STRESS else "neutral"
    npc_mult = psych.susceptibility.get(t, 1.0)
    spk_mult = (speaker_style or {}).get(t, 1.0)
    ds = BASE_STRESS[t] * npc_mult * spk_mult
    if ds > 0:
        ds *= 1 - 0.5 * psych.composure
    dt = BASE_TRUST[t] * npc_mult * spk_mult
    return PsychDelta(stress=ds, trust=dt)


def confrontation_spike(psych: Psych) -> float:
    return 18 * (1 - 0.3 * psych.composure)


def decayed_stress(stress: float, baseline: float, idle_seconds: float) -> float:
    """Move stress toward its initial value by 3 points per idle minute."""
    if idle_seconds <= 0:
        return stress
    step = DECAY_PER_MINUTE * idle_seconds / 60.0
    if stress > baseline:
        return max(baseline, stress - step)
    return min(baseline, stress + step)


def emotion_hint(stress: float, persona: dict) -> str:
    if stress >= 90:
        return "panicked"
    if stress >= 70:
        return "nervous"
    if stress >= 40:
        return "irritated" if "irritated" in persona.get("speech_style", "").lower() else "guarded"
    return "calm"
