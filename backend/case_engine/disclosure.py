"""Deterministic disclosure policy: rules decide WHAT an NPC may say (ARCHITECTURE.md §8.6)."""

from __future__ import annotations

from dataclasses import dataclass, field

from pydantic import BaseModel

from case_engine.models import LoadedCase
from case_engine.psych import PsychDelta

MAX_ALLOWED = 2


class DisclosurePolicy(BaseModel):
    must: list[str] = []
    allowed: list[str] = []
    repeatable: list[str] = []
    assert_lies: list[str] = []
    broken_now: list[str] = []
    doubled_down: list[str] = []
    confronted: list[str] = []
    evasive_topics: list[str] = []
    pending: list[str] = []
    secrets: list[str] = []

    @property
    def speakable(self) -> set[str]:
        return {*self.must, *self.allowed, *self.repeatable}


@dataclass
class PolicyDecision:
    policy: DisclosurePolicy
    extra_delta: PsychDelta
    active_lies: list[str]
    broken_lies: list[str]
    trace: dict = field(default_factory=dict)


def confronted_lies(case: LoadedCase, active_lies: list[str], referenced_items: list[str]) -> dict[str, list[str]]:
    refs = set(referenced_items)
    out: dict[str, list[str]] = {}
    for lie_id in active_lies:
        hit = refs & set(case.lies[lie_id].broken_by)
        if hit:
            out[lie_id] = sorted(hit)
    return out


def decide(
    case: LoadedCase,
    npc_id: str,
    *,
    stress: float,
    trust: float,
    active_lies: list[str],
    broken_lies: list[str],
    topics: list[str],
    referenced_items: list[str],
    disclosed_to_speaker: set[str],
    disclosed_any: set[str],
    elapsed_s: float,
) -> PolicyDecision:
    active = list(active_lies)
    broken = list(broken_lies)
    extra = PsychDelta()
    must: list[str] = []
    broken_now: list[str] = []
    doubled: list[str] = []

    # 1-3: confrontations and lie breaks (thresholds use post-spike stress/trust)
    confronted = confronted_lies(case, active, referenced_items)
    for lie_id in confronted:
        lie = case.lies[lie_id]
        cond = lie.break_condition
        if cond.never:
            doubled.append(lie_id)
            continue
        no_thresholds = cond.trust_gte is None and cond.stress_gte is None
        met = no_thresholds or (cond.trust_gte is not None and trust >= cond.trust_gte) or (
            cond.stress_gte is not None and stress >= cond.stress_gte
        )
        if not met:
            doubled.append(lie_id)
            continue
        broken_now.append(lie_id)
        extra = extra + PsychDelta(lie.on_break.stress, lie.on_break.trust)
        for item in lie.on_break.reveals:
            if item not in must:
                must.append(item)
        active.remove(lie_id)
        broken.append(lie_id)
        if lie.fallback_lie and lie.fallback_lie not in active and lie.fallback_lie not in broken:
            active.append(lie.fallback_lie)

    stress_after = stress + extra.stress
    trust_after = trust + extra.trust
    covered = {i for lie_id in active for i in case.lies[lie_id].covers}
    query_topics = set(topics)
    for ref in referenced_items:
        query_topics |= case.topics_of(ref)

    allowed: list[tuple[int, int, str]] = []
    repeatable: list[str] = []
    evasive: list[str] = []
    pending: list[str] = []
    secrets: list[str] = []
    char = case.char(npc_id)
    for rule in char.knowledge:
        item = rule.item
        if rule.level == "never":
            secrets.append(item)
            continue
        if item in must:
            continue
        rule_topics = case.rule_topics(npc_id, item)
        overlap = len(rule_topics & query_topics)
        relevant = overlap > 0
        if rule.available_after_s is not None and elapsed_s < rule.available_after_s:
            if relevant:
                pending.append(item)
            continue
        if any(l not in broken for l in rule.requires_broken):
            continue
        if item in covered:
            if relevant:
                evasive.extend(sorted(rule_topics & query_topics))
            continue
        if not relevant:
            continue
        if item in disclosed_to_speaker:
            repeatable.append(item)
            continue
        level = "free" if item in disclosed_any else rule.level
        if level == "free":
            ok = True
        else:
            ok = not rule.has_thresholds or (
                (rule.trust_gte is not None and trust_after >= rule.trust_gte)
                or (rule.stress_gte is not None and stress_after >= rule.stress_gte)
            )
        if ok:
            allowed.append((case.items[item].importance, overlap, item))
        else:
            evasive.extend(sorted(rule_topics & query_topics))

    allowed.sort(key=lambda t: (-t[0], -t[1]))
    allowed_ids = [i for _, _, i in allowed[:MAX_ALLOWED]]
    assert_lies = [l for l in active if case.topics_of(l) & query_topics]
    for lie_id in doubled:
        if lie_id in active and lie_id not in assert_lies:
            assert_lies.append(lie_id)
    for lie_id in broken_now:
        fb = case.lies[lie_id].fallback_lie
        if fb and fb in active and fb not in assert_lies:
            assert_lies.append(fb)

    policy = DisclosurePolicy(
        must=must,
        allowed=allowed_ids,
        repeatable=repeatable,
        assert_lies=assert_lies,
        broken_now=broken_now,
        doubled_down=doubled,
        confronted=sorted(confronted),
        evasive_topics=sorted(set(evasive)),
        pending=pending,
        secrets=secrets,
    )
    return PolicyDecision(policy=policy, extra_delta=extra, active_lies=active, broken_lies=broken)
