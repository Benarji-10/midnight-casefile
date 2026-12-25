"""Seeded variant selection, variant overrides and optional code randomization (ARCHITECTURE.md §5)."""

from __future__ import annotations

import random
import re
import secrets

from case_engine.models import CaseFile, VariantDef

_DIGIT_WORDS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"]


def new_seed() -> int:
    return secrets.randbelow(2**31)


def pick_variant(case: CaseFile, seed: int, variant_id: str | None = None) -> VariantDef:
    if variant_id:
        for variant in case.variants:
            if variant.id == variant_id:
                return variant
        raise KeyError(f"unknown variant {variant_id!r} for case {case.id!r}")
    return random.Random(seed).choice(case.variants)


def apply_overrides(case: CaseFile, variant: VariantDef) -> CaseFile:
    """Return a copy of `case` with the variant's overrides applied by ID."""
    ov = variant.overrides or {}
    if not ov:
        return case
    data = case.model_dump()
    remove = set(ov.get("remove", []))

    def merge(rows: list[dict], updates: list[dict], key: str = "id") -> list[dict]:
        by_id = {r[key]: r for r in rows if r[key] not in remove}
        for upd in updates:
            by_id[upd[key]] = upd
        return list(by_id.values())

    data["items"] = merge(data["items"], ov.get("items", []))
    data["lies"] = merge(data["lies"], ov.get("lies", []))
    data["contradictions"] = merge(data["contradictions"], ov.get("contradictions", []))
    knowledge_ov: dict[str, list[dict]] = ov.get("knowledge", {})
    char_ov: dict[str, dict] = {c["id"]: c for c in ov.get("characters", [])}
    for char in data["characters"]:
        rules = {r["item"]: r for r in char["knowledge"] if r["item"] not in remove}
        for rule in knowledge_ov.get(char["id"], []):
            rules[rule["item"]] = rule
        char["knowledge"] = list(rules.values())
        if char["id"] in char_ov:
            patch = dict(char_ov[char["id"]])
            persona_patch = patch.pop("persona", None)
            char.update({k: v for k, v in patch.items() if k != "id"})
            if persona_patch:
                char["persona"] = {**char.get("persona", {}), **persona_patch}
    if "vault" in ov:
        data["vault"] = {**data["vault"], **ov["vault"]}
    return CaseFile.model_validate(data)


def randomize_code(case: CaseFile, variant: VariantDef, seed: int) -> tuple[CaseFile, str]:
    """Replace the two code halves (`F_CODE_A`, `F_CODE_B`) with seeded random digits."""
    rng = random.Random(seed ^ 0x5EED)
    old_code = variant.vault_code or case.vault.code
    new_code = "".join(str(rng.randint(0, 9)) for _ in range(4))
    halves = {"F_CODE_A": (old_code[:2], new_code[:2]), "F_CODE_B": (old_code[2:], new_code[2:])}
    data = case.model_dump()

    def rewrite(text: str | None, old: str, new: str) -> str | None:
        if text is None:
            return None
        text = text.replace(f"{old[0]}-{old[1]}", f"{new[0]}-{new[1]}").replace(old, new)
        old_words = f"{_DIGIT_WORDS[int(old[0])]} {_DIGIT_WORDS[int(old[1])]}"
        new_words = f"{_DIGIT_WORDS[int(new[0])]} {_DIGIT_WORDS[int(new[1])]}"
        return re.sub(re.escape(old_words), new_words, text)

    for item in data["items"]:
        if item["id"] in halves:
            old, new = halves[item["id"]]
            item["text"] = rewrite(item["text"], old, new)
            item["board_title"] = rewrite(item["board_title"], old, new)
    for char in data["characters"]:
        for rule in char["knowledge"]:
            if rule["item"] in halves:
                old, new = halves[rule["item"]]
                rule["spoken"] = rewrite(rule.get("spoken"), old, new)
    data["vault"]["code"] = new_code
    return CaseFile.model_validate(data), new_code
