"""Case loading, validation and seeded variants."""

from case_engine.case_generator import apply_overrides, pick_variant
from case_engine.case_loader import load_case, read_case_file, read_squad
from case_engine.case_validator import validate_case
from case_engine.models import CaseFile, Squad


def _raw():
    return read_case_file("vault_breach"), read_squad()


def test_classic_case_validates_with_the_squad() -> None:
    case, squad = _raw()
    for variant in case.variants:
        report = validate_case(apply_overrides(case, variant), squad, variant)
        assert report.ok, report.errors
    loaded = load_case("vault_breach")
    assert [o.id for o in loaded.officers] == ["hero", "meera", "kabir"]
    assert loaded.hero.kind == "lead" and loaded.hero.dtmf == "9"


def test_validator_rejects_broken_references_and_rules() -> None:
    case, squad = _raw()
    variant = case.variants[0]
    data = case.model_dump()
    data["characters"][0]["knowledge"].append({"item": "F_DOES_NOT_EXIST", "level": "free"})
    errors = validate_case(CaseFile.model_validate(data), squad, variant).errors
    assert any("F_DOES_NOT_EXIST" in e for e in errors)

    bad_variant = variant.model_copy(deep=True)
    bad_variant.pillars[0].any_of.append(["F_N_GUILT"])
    errors = validate_case(case, squad, bad_variant).errors
    assert any("never item F_N_GUILT" in e for e in errors)

    data = case.model_dump()
    data["characters"][1]["dtmf"] = "1"
    errors = validate_case(CaseFile.model_validate(data), squad, variant).errors
    assert any("dtmf" in e for e in errors)

    data = case.model_dump()
    for item in data["items"]:
        if item["id"] == "F_N_GUILT":
            item["leak_patterns"] = []
    errors = validate_case(CaseFile.model_validate(data), squad, variant).errors
    assert any("leak_patterns" in e for e in errors)


def test_validator_needs_a_lead_officer() -> None:
    case, squad = _raw()
    no_lead = Squad(characters=[c for c in squad.characters if c.id != "hero"])
    errors = validate_case(case, no_lead, case.variants[0]).errors
    assert any("lead officer" in e for e in errors)


def test_validator_rejects_unreachable_pillar_item() -> None:
    case, squad = _raw()
    variant = case.variants[0]
    data = case.model_dump()
    for char in data["characters"]:
        char["knowledge"] = [r for r in char["knowledge"] if r["item"] != "E_ANPR_NISHA"]
    errors = validate_case(CaseFile.model_validate(data), squad, variant).errors
    assert any("E_ANPR_NISHA is unreachable" in e for e in errors)


def test_cases_without_vault_or_tip_still_validate() -> None:
    case, squad = _raw()
    data = case.model_dump()
    data["vault"] = None
    variant = case.variants[0].model_copy(update={"tip": None})
    report = validate_case(CaseFile.model_validate(data), squad, variant)
    # Only the pillar paths that relied on the archive or the tip become unreachable; nothing crashes.
    assert report.errors and all("unreachable" in e for e in report.errors)


def test_variant_choice_is_seeded() -> None:
    case, _ = _raw()
    assert pick_variant(case, 42).id == pick_variant(case, 42).id
    assert pick_variant(case, 7, "A").id == "A"


def test_randomized_code_stays_consistent() -> None:
    loaded = load_case("vault_breach", seed=1234, randomize=True)
    halves = loaded.items["F_CODE_A"].board_title[-2:] + loaded.items["F_CODE_B"].board_title[-2:]
    assert halves == loaded.vault_code
    assert loaded.rules[("vikram", "F_CODE_A")].spoken.endswith(".")
