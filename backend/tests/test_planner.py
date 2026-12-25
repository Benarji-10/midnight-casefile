"""Aryan's planner: which lead comes first, whom it is put to, and whom he arrests."""

from __future__ import annotations

from case_engine.contradictions import new_contradictions
from case_engine.planner import Planner
from tests.conftest import make_ctx


def learn(ctx, holder: str, *idents: str, speaker: str | None = None) -> None:
    for ident in idents:
        ctx.knowledge.learn(holder, ident, "heard", speaker_id=speaker)


def test_first_moves_cover_people_and_named_facts() -> None:
    ctx = make_ctx()
    leads = Planner(ctx).leads()
    kinds = {(l.kind, l.target) for l in leads}
    assert ("implicate", "rahul") in kinds  # the briefing names Rahul's badge
    assert {("interview", s) for s in ("vikram", "nisha", "tara")} <= kinds
    assert {("consult", "farah"), ("consult", "joseph")} <= kinds
    assert leads[0].kind == "implicate" and leads[0].refs == ["F_BADGE412_OWNER"]


def test_a_standing_contradiction_outranks_everything_else() -> None:
    ctx = make_ctx()
    learn(ctx, "hero", "L_V_DESK", speaker="vikram")
    learn(ctx, "hero", "E_ANPR_VIKRAM", speaker="joseph")
    ctx.repo.add_disclosure(ctx.sid, "joseph", "E_ANPR_VIKRAM", "kabir")
    assert [c.id for c in new_contradictions(ctx.case, ctx.repo, ctx.sid)] == ["C_DESK"]
    top = Planner(ctx).leads()[0]
    assert (top.kind, top.target, top.refs) == ("confront", "vikram", ["E_ANPR_VIKRAM"])


def test_facts_are_not_put_back_to_the_person_who_said_them() -> None:
    ctx = make_ctx()
    learn(ctx, "meera", "F_V_TARA_CAM", speaker="vikram")
    ctx.repo.add_disclosure(ctx.sid, "vikram", "F_V_TARA_CAM", "meera")
    learn(ctx, "hero", "F_V_TARA_CAM", speaker="meera")
    keys = {l.key for l in Planner(ctx).leads()}
    assert "implicate:tara:F_V_TARA_CAM" in keys
    assert "implicate:vikram:F_V_TARA_CAM" not in keys


def test_officers_get_leads_that_fit_them_and_never_share_a_target() -> None:
    ctx = make_ctx()
    planner = Planner(ctx)
    hero_first = planner.options_for("hero")[0]
    assert (hero_first.kind, hero_first.target) == ("implicate", "rahul")
    ctx.repo.create_task(ctx.sid, "hero", hero_first.kind, "lead", hero_first.as_spec(), hero_first.objective)
    assert all(o.target != "rahul" for o in planner.options_for("meera"))
    assert planner.options_for("kabir")[0].kind == "consult"


def test_arrest_target_follows_the_evidence() -> None:
    ctx = make_ctx()
    planner = Planner(ctx)
    learn(ctx, "hero", "E_ANPR_NISHA", "E_FIBERS", "E_GATE_CAM_NISHA", speaker="joseph")
    assert planner.established() == 2 and planner.arrest_target() == "nisha"
    weak = make_ctx()
    learn(weak, "hero", "L_V_DESK", "E_ANPR_VIKRAM", "F_R_DESK_EMPTY", speaker="joseph")
    new_contradictions(weak.case, weak.repo, weak.sid)
    assert Planner(weak).arrest_target() == "vikram"
