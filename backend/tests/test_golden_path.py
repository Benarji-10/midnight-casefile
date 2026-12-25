"""ARCHITECTURE.md §15: the classic case from briefing to verdict, played as the commanding officer."""

from __future__ import annotations

import json

from fastapi.testclient import TestClient

from tests.conftest import Session, clue, configure, lines_of, make_client

NEVER = ("F_N_GUILT", "F_N_REENTRY", "F_N_TOOK_BADGE")


def test_golden_path(monkeypatch, tmp_path) -> None:
    settings = configure(monkeypatch, tmp_path, GAME_TIME_SCALE="0.02", GAME_CLOSING_WINDOW_S="1500", GAME_TIP_FALLBACK_S="100000")
    with make_client(settings) as client:
        s = Session(client, chief_name="DCP Anand", address="Chief")
        try:
            play(client, s)
        finally:
            s.close()


def play(client: TestClient, s: Session) -> None:
    ui = s.open_ui()
    s.open_sim()

    # 1. Aryan reads the briefing; nothing moves until the Chief gives the word
    greeting = s.setup()
    assert greeting["token"].startswith("Chief, Inspector Aryan Sen") and "Helix Labs" in greeting["token"]
    s.start()

    # 2. the Chief sends Kabir after the gate camera and parking logs
    s.say("Kabir, get the gate camera and parking logs from Joseph.")
    ack = s.expect_speech("kabir", thread="chief")
    assert "Joseph" in ack["token"] and "Chief" in ack["token"]
    s.wait_until(lambda x: any(c["id"] in ("E_ANPR_NISHA", "E_GATE_CAM_NISHA") for c in x["clues"]), what="Joseph's footage")

    # 3. the squad works in parallel and finds contradictions on its own
    snap = s.wait_until(lambda x: len(x["contradictions"]) >= 1, what="a contradiction")
    assert {sc["thread_id"] for sc in snap["scenes"]} >= {"hero", "meera", "kabir"}
    assert any(sc["kind"] == "report" for sc in snap["scenes"]) or any(sc["kind"] == "radio" for sc in snap["scenes"])

    # 4. the Chief locks an early call
    s.say("I think it's Nisha.")
    s.expect_speech("control", contains="Your call is locked: Dr. Nisha Kapoor")
    early = s.snapshot()["guess"]
    assert early["suspect_id"] == "nisha" and early["progress"] < 1

    # 5. the anonymous tip reaches the Chief's phone and the Chief passes it on
    snap = s.wait_until(lambda x: x["tip"] is not None or x["session"]["phase"] != "investigation", what="tip or closing")
    if snap["tip"]:
        s.say("Pass the tip to Aryan.")
        s.expect_speech("hero", contains="Nisha", thread="chief")
        assert s.snapshot()["tip"]["forwarded_by"] == "chief"

    # 6. Aryan has enough: the closing window, then the arrest
    closing = ui.expect(lambda m: m["type"] == "closing.started", timeout=90)
    assert closing["reason"] == "ready"
    s.say("Go ahead.")
    s.expect_speech("hero", contains="Going in now, Chief", thread="chief")
    s.expect_speech("nisha", contains="loading dock", timeout=30)
    s.sim.expect(lambda f: f.get("type") == "end", timeout=30)

    # 7. verdict and score
    ended = ui.expect(lambda m: m["type"] == "game.ended")["outcome"]
    assert ended["outcome"] == "correct_strong" and ended["accused_id"] == ended["culprit_id"] == "nisha"
    assert ended["established"] >= 3 and ended["guess"]["correct"] and ended["guess"]["suspect_id"] == "nisha"
    assert ended["score"] >= 60 and ended["rank"] in ("S", "A", "B") and ended["timeline_truth"]
    snap = s.snapshot()
    assert snap["session"]["phase"] == "ended" and clue(snap, "F_N_GUILT") is not None

    # nothing secret reached the browser before the confession
    confession_at = next(i for i, m in enumerate(ui.all()) if m["type"] == "line.started" and m["line"]["kind"] == "confession")
    before = json.dumps(ui.all()[:confession_at])
    assert not any(secret in before for secret in NEVER)
    assert "culprit" not in before

    # the Director's Cut opens after the case
    cut = client.get(f"/api/sessions/{s.sid}/directors-cut", headers=s.auth).json()
    assert cut["culprit_id"] == "nisha" and cut["scenes"] and cut["guesses"][0]["suspect_id"] == "nisha"
    performed = [l for sc in cut["scenes"] for l in sc["lines"] if l["duration_s"] is not None]
    assert len(performed) == len(lines_of(snap)) + len(snap["radio"])
