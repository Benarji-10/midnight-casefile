"""Case consistency and solvability checks (ARCHITECTURE.md §5).

CLI: uv run python -m case_engine.case_validator cases/vault_breach.json
"""

from __future__ import annotations

from dataclasses import dataclass, field
import re
import sys

from case_engine.models import CaseFile, Squad, VariantDef


@dataclass
class ValidationReport:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


class CaseValidationError(ValueError):
    def __init__(self, report: ValidationReport) -> None:
        super().__init__("; ".join(report.errors))
        self.report = report


def validate_case(case: CaseFile, squad: Squad, variant: VariantDef) -> ValidationReport:
    rep = ValidationReport()
    err, warn = rep.errors.append, rep.warnings.append
    chars = {c.id: c for c in [*squad.characters, *case.characters]}
    items = {i.id: i for i in case.items}
    lies = {l.id: l for l in case.lies}
    contras = {c.id: c for c in case.contradictions}

    # 1. unique IDs
    all_ids = [c.id for c in [*squad.characters, *case.characters]] + list(i.id for i in case.items)
    all_ids += [l.id for l in case.lies] + [c.id for c in case.contradictions]
    seen: set[str] = set()
    for ident in all_ids:
        if ident in seen:
            err(f"duplicate id {ident}")
        seen.add(ident)

    # 2. references exist
    def need_item(ident: str, where: str) -> None:
        if ident not in items:
            err(f"{where}: unknown item {ident}")

    def need_lie(ident: str, where: str) -> None:
        if ident not in lies:
            err(f"{where}: unknown lie {ident}")

    for c in chars.values():
        for r in c.knowledge:
            need_item(r.item, f"{c.id}.knowledge")
            for lie_id in r.requires_broken:
                need_lie(lie_id, f"{c.id}.knowledge[{r.item}].requires_broken")
    for lie in lies.values():
        if lie.speaker not in chars:
            err(f"{lie.id}: unknown speaker {lie.speaker}")
        for i in lie.covers:
            need_item(i, f"{lie.id}.covers")
        for i in lie.broken_by:
            need_item(i, f"{lie.id}.broken_by")
        for i in lie.on_break.reveals:
            need_item(i, f"{lie.id}.on_break.reveals")
        if lie.fallback_lie:
            need_lie(lie.fallback_lie, f"{lie.id}.fallback_lie")
    for con in contras.values():
        need_lie(con.claim, f"{con.id}.claim")
        for i in con.refuted_by:
            need_item(i, f"{con.id}.refuted_by")
    if case.vault:
        for i in case.vault.unlocks:
            need_item(i, "vault.unlocks")
        for i in case.vault.discovered_by:
            need_item(i, "vault.discovered_by")
    for i in case.briefing.get("items", []):
        need_item(i, "briefing.items")
    if variant.culprit not in chars or chars[variant.culprit].kind not in ("suspect", "lead"):
        err(f"variant {variant.id}: culprit {variant.culprit} is not a suspect or lead officer")
    for p in variant.pillars:
        for combo in p.any_of:
            for i in combo:
                need_item(i, f"pillar {p.id}")
    if variant.tip:
        need_item(variant.tip.item, "tip.item")
    for name, ending in variant.endings.items():
        if isinstance(ending, dict):
            for i in ending.get("must_mention", []):
                need_item(i, f"endings.{name}.must_mention")
    if rep.errors:
        return rep

    # 3. lie speakers know covered + revealed items; fallback lies start inactive
    for lie in lies.values():
        speaker = chars[lie.speaker]
        known = {r.item for r in speaker.knowledge}
        for i in [*lie.covers, *lie.on_break.reveals]:
            if i not in known:
                err(f"{lie.id}: speaker {lie.speaker} has no knowledge rule for {i}")
        if lie.fallback_lie and lies[lie.fallback_lie].starts_active:
            err(f"{lie.fallback_lie}: fallback lie must have starts_active=false")

    # 4/5. reachability and redundancy
    never_items = {r.item for c in chars.values() for r in c.knowledge if r.level == "never"}
    sources: dict[str, set[str]] = {}

    def add_source(item_id: str, src: str) -> None:
        sources.setdefault(item_id, set()).add(src)

    for i in case.briefing.get("items", []):
        add_source(i, "briefing")
    for c in chars.values():
        for r in c.knowledge:
            if r.level != "never":
                add_source(r.item, f"char:{c.id}")
    if case.vault:
        for i in case.vault.unlocks:
            add_source(i, "vault")
    if variant.tip:
        add_source(variant.tip.item, "tip")
    for lie in lies.values():
        if not lie.break_condition.never:
            for i in lie.on_break.reveals:
                add_source(i, f"lie:{lie.id}")
    if not variant.pillars:
        err(f"variant {variant.id} has no pillars")
    if not 1 <= variant.required_pillars <= max(1, len(variant.pillars)):
        err(f"variant {variant.id}: required_pillars {variant.required_pillars} must be between 1 and {len(variant.pillars)}")
    for p in variant.pillars:
        if not p.any_of or any(not combo for combo in p.any_of):
            err(f"pillar {p.id} needs at least one non-empty evidence combination")
        for combo in p.any_of:
            for i in combo:
                if not sources.get(i):
                    err(f"pillar {p.id}: item {i} is unreachable")
        if len(p.any_of) < 2 and any(len(sources.get(i, ())) < 2 for combo in p.any_of for i in combo):
            warn(f"pillar {p.id} has a single path with single-source items")

    # 6. vault code halves (classic cases only)
    if case.vault:
        code = variant.vault_code or case.vault.code
        if not re.fullmatch(r"\d{4}", code):
            err(f"vault code {code!r} must be 4 digits")
        halves = sorted(i for i in items if i.startswith("F_CODE_"))
        if halves:
            digits = "".join("".join(re.findall(r"\d", items[h].board_title.split(":")[-1])) for h in halves)
            if digits != code:
                err(f"code halves {halves} spell {digits!r}, expected {code!r}")
            for h in halves:
                if not any(src.startswith("char:") for src in sources.get(h, ())):
                    err(f"code half {h} cannot be disclosed by any character")

    # 7. pillars never use `never` items
    for p in variant.pillars:
        for combo in p.any_of:
            for i in combo:
                if i in never_items:
                    err(f"pillar {p.id} uses never item {i}")

    # 8. precinct and officer constraints
    for c in chars.values():
        if c.kind == "precinct":
            if any(l.speaker == c.id for l in lies.values()) or any(r.level == "never" for r in c.knowledge):
                err(f"precinct {c.id} must not lie or hold never items")
        if c.kind in ("lead", "partner") and c.knowledge:
            err(f"officer {c.id} must not have knowledge rules")
    leads = [c.id for c in chars.values() if c.kind == "lead"]
    if leads != ["hero"]:
        err(f"the squad needs exactly one lead officer with id 'hero', found {leads}")

    # 9. keypad numbers: suspects 1-4, Meera 7, Kabir 8, Aryan 9
    suspect_keys = [c.dtmf for c in chars.values() if c.kind == "suspect"]
    if not 2 <= len(suspect_keys) <= 4:
        err(f"a case needs 2 to 4 suspects, found {len(suspect_keys)}")
    if len(set(suspect_keys)) != len(suspect_keys) or not all(k in {"1", "2", "3", "4"} for k in suspect_keys):
        err(f"suspect dtmf keys must be unique within 1-4: {suspect_keys}")
    partner_keys = sorted(c.dtmf or "" for c in chars.values() if c.kind == "partner")
    if partner_keys and partner_keys != ["7", "8"][: len(partner_keys)]:
        err(f"partner dtmf keys must be 7 and 8: {partner_keys}")
    if "hero" in chars and chars["hero"].dtmf != "9":
        err("the lead officer must use dtmf key 9")

    # 10. lowercase topics and aliases
    for i in items.values():
        if any(t != t.lower() for t in i.topics):
            err(f"{i.id}: topics must be lowercase")
    for c in chars.values():
        if any(a != a.lower() for a in c.aliases):
            err(f"{c.id}: aliases must be lowercase")

    # 11. culprit secrets (for an insider lead-officer culprit, secrets live on the case's leak-patterned items)
    culprit = chars[variant.culprit]
    culprit_never = {r.item for r in culprit.knowledge if r.level == "never"}
    culprit_known = {r.item for r in culprit.knowledge}
    if culprit.kind == "lead":
        guilt_items = {i.id for i in items.values() if i.leak_patterns}
        culprit_never |= guilt_items
        culprit_known |= guilt_items
    if not culprit_never:
        err(f"culprit {culprit.id} has no never items")
    for name, ending in variant.endings.items():
        if isinstance(ending, dict):
            for i in ending.get("must_mention", []):
                if i not in culprit_known:
                    err(f"endings.{name}: culprit does not know {i}")

    # 12. leak patterns for never items
    all_never = set(never_items) | (culprit_never if culprit.kind == "lead" else set())
    for i in sorted(all_never):
        if not items[i].leak_patterns:
            err(f"never item {i} needs leak_patterns")
        for pattern in items[i].leak_patterns:
            try:
                re.compile(pattern)
            except re.error as exc:
                err(f"{i}: invalid leak pattern {pattern!r}: {exc}")
    return rep


def main(argv: list[str]) -> int:
    from case_engine.case_loader import read_case_file_path, read_squad
    from case_engine.case_generator import apply_overrides

    if len(argv) != 2:
        print("usage: python -m case_engine.case_validator <case.json>")
        return 2
    case = read_case_file_path(argv[1])
    squad = read_squad()
    failed = False
    for variant in case.variants:
        rep = validate_case(apply_overrides(case, variant), squad, variant)
        for w in rep.warnings:
            print(f"[{variant.id}] WARNING: {w}")
        for e in rep.errors:
            print(f"[{variant.id}] ERROR: {e}")
        failed = failed or not rep.ok
    print("FAILED" if failed else "OK")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
