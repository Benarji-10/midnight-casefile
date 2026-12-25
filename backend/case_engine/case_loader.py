"""Load squad + case JSON (classic files or generated cases stored in the DB), apply the variant, validate, cache."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from case_engine.case_generator import apply_overrides, pick_variant, randomize_code
from case_engine.case_validator import CaseValidationError, validate_case
from case_engine.models import CaseFile, LoadedCase, Squad
from settings import get_settings

_CACHE: dict[tuple[str, str, str, str], LoadedCase] = {}


def cases_dir(directory: str | Path | None = None) -> Path:
    return Path(directory or get_settings().cases_dir)


def read_squad(directory: str | Path | None = None) -> Squad:
    path = cases_dir(directory) / "squad.json"
    return Squad.model_validate(json.loads(path.read_text(encoding="utf-8")))


def read_case_file_path(path: str | Path) -> CaseFile:
    return CaseFile.model_validate(json.loads(Path(path).read_text(encoding="utf-8")))


def read_case_file(case_id: str, directory: str | Path | None = None) -> CaseFile:
    path = cases_dir(directory) / f"{case_id}.json"
    if not path.exists():
        raise KeyError(f"unknown case {case_id!r}")
    return read_case_file_path(path)


def list_case_ids(directory: str | Path | None = None) -> list[str]:
    return sorted(p.stem for p in cases_dir(directory).glob("*.json") if p.name != "squad.json")


def load_raw_case(raw: CaseFile, variant_id: str | None = None, seed: int = 0, randomize: bool = False,
                  directory: str | Path | None = None) -> LoadedCase:
    directory = str(cases_dir(directory))
    variant = pick_variant(raw, seed, variant_id)
    randomize = randomize and raw.vault is not None
    key = (directory, raw.id, variant.id, str(seed) if randomize else "fixed")
    if key in _CACHE:
        return _CACHE[key]
    case = apply_overrides(raw, variant)
    if randomize:
        case, code = randomize_code(case, variant, seed)
        variant = variant.model_copy(update={"vault_code": code})
    squad = read_squad(directory)
    report = validate_case(case, squad, variant)
    if not report.ok:
        raise CaseValidationError(report)
    loaded = LoadedCase(case, squad, variant)
    _CACHE[key] = loaded
    return loaded


def load_case(case_id: str, variant_id: str | None = None, seed: int = 0, randomize: bool = False,
              directory: str | Path | None = None) -> LoadedCase:
    return load_raw_case(read_case_file(case_id, directory), variant_id, seed, randomize, directory)


def load_any_case(case_id: str, repo: Any, variant_id: str | None = None, seed: int = 0, randomize: bool = False,
                  directory: str | Path | None = None) -> LoadedCase:
    """A classic case from the cases folder, or a generated case stored in the database."""
    if case_id in list_case_ids(directory):
        return load_case(case_id, variant_id, seed, randomize, directory)
    row = repo.case_file(case_id) if repo is not None else None
    if row is None:
        raise KeyError(f"unknown case {case_id!r}")
    return load_raw_case(CaseFile.model_validate(row["case"]), variant_id, seed, randomize, directory)


PRIMARY_CASE_ID = "ghost_in_vault"


def case_summaries(directory: str | Path | None = None) -> list[dict]:
    ids = list_case_ids(directory)
    # Single offline story mode: expose the primary story when present (keep vault_breach.json on disk for tests).
    ordered = [PRIMARY_CASE_ID] if PRIMARY_CASE_ID in ids else ids
    out = []
    for case_id in ordered:
        raw = read_case_file(case_id, directory)
        out.append({"id": raw.id, "title": raw.title, "tagline": raw.tagline, "source": raw.source,
                    "suspects": sum(1 for c in raw.characters if c.kind == "suspect"), "theme": raw.theme})
    return out
