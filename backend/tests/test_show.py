"""The live show over the simulator socket: briefing, orders, focus, holds, guesses, the tip and the arrest."""

from __future__ import annotations

import json
import time

import pytest

from tests.conftest import Session, clue, configure, lines_of, make_client
from voice_core.relay_protocol import validate_outbound


def test_the_show_waits_for_the_browser_to_finish_speaking(session: Session) -> None:
    ui = session.open_ui()
    session.open_sim()
    session.send(type="setup", callSid="SIM-ACK", playbackAcks=True)
    greeting = session.expect_speech("hero")
    line_id = greeting["item_id"]
    ui.expect(lambda m: m["type"] == "line.started" and str(m["line"]["id"]) == line_id)
    time.sleep(1.0)  # the estimate is ~10 ms at this time scale: only the missing ack can be holding the line open
    assert not [m for m in ui.all() if m["type"] == "line.finished" and str(m["line_id"]) == line_id]
    session.send(type="played", item_id=line_id, state="started")
    session.send(type="played", item_id=line_id, state="ended")
    ui.expect(lambda m: m["type"] == "line.finished" and str(m["line_id"]) == line_id, timeout=5)


def test_a_barge_in_releases_lines_waiting_for_the_browser(session: Session) -> None:
    ui = session.open_ui()
    session.open_sim()
    session.send(type="setup", callSid="SIM-ACK", playbackAcks=True)
    line_id = session.expect_speech("hero")["item_id"]
    ui.expect(lambda m: m["type"] == "line.started" and str(m["line"]["id"]) == line_id)
    session.send(type="interrupt", utteranceUntilInterrupt="Sir,", durationUntilInterruptMs=300)
    ui.expect(lambda m: m["type"] == "line.finished" and str(m["line_id"]) == line_id, timeout=5)


def test_the_squad_waits_for_the_chief_then_investigates_on_its_own(session: Session) -> None:
    ui = session.open_ui()
    session.open_sim()
    greeting = session.setup()
    assert "Helix Labs" in greeting["token"] and greeting["token"].startswith("Sir,")
    time.sleep(0.3)
    snap = session.snapshot()
    assert snap["session"]["phase"] == "briefing" and snap["scenes"] == []
    session.command(type="guess", suspect_id="nisha")
    session.expect_speech("control", contains="waiting for your word")
    assert session.snapshot()["guess"] is None
    session.command(type="order", officer="kabir", target="joseph", objective="Pull the gate camera footage.")
    session.expect_speech("control", contains="waiting for your word")
    assert session.repo.tasks(session.sid) == []
    session.start()
    snap = session.wait_until(lambda s: {sc["thread_id"] for sc in s["scenes"]} >= {"hero", "meera", "kabir"}, what="all three at work")
    assert all(o["status"] in ("busy", "idle") for o in snap["officers"])
    ui.expect(lambda m: m["type"] == "line.started" and m["line"]["thread_id"] in ("meera", "kabir"))
    ui.expect(lambda m: m["type"] == "clue.added")


def test_a_chief_order_jumps_the_queue(session: Session) -> None:
    session.open_sim()
    session.setup()
    session.start()
    session.say("Meera, talk to Tara about the cameras. Go easy on her.")
    ack = session.expect_speech("meera", thread="chief")
    assert "Tara" in ack["token"] and "Sir" in ack["token"]
    snap = session.wait_until(lambda s: any(sc["thread_id"] == "meera" and "tara" in sc["participants"] for sc in s["scenes"]),
                              what="Meera's scene with Tara")
    order = next(t for t in session.repo.tasks(session.sid, officer_id="meera") if t["source"] == "chief")
    assert order["spec"]["target"] == "tara" and order["spec"]["tactic"] == "empathy"
    assert order["instruction_text"].startswith("Meera, talk to Tara")
    radio = [l["text"] for l in snap["radio"]]
    assert any("talk to Tara" in t for t in radio)


def test_suspect_cards_follow_who_is_questioning_them(session: Session) -> None:
    ui = session.open_ui()
    session.open_sim()
    session.setup()
    session.start()
    taken = ui.expect(lambda m: m["type"] == "suspect.updated" and m["suspect"]["with_officer"], timeout=20)
    who = taken["suspect"]["id"]
    ui.expect(lambda m: m["type"] == "suspect.updated" and m["suspect"]["id"] == who and m["suspect"]["with_officer"] is None, timeout=40)


def test_listening_follows_the_chosen_officer(session: Session) -> None:
    session.open_sim()
    session.setup()
    session.start()
    session.dtmf("7")
    session.expect_speech("control", contains="Patching you into Meera")
    assert session.snapshot()["session"]["focus"] == "meera"
    mark = len(session.sim.all())
    session.wait_until(lambda s: len(lines_of(s)) > 30, what="more lines")
    threads = {f.get("thread") for f in session.sim.all()[mark:] if f.get("type") == "text"}
    assert threads and threads <= {"meera", "chief"}


def test_status_pause_and_resume(session: Session) -> None:
    session.open_sim()
    session.setup()
    session.start()
    session.say("Status?")
    session.expect_speech("hero", contains="where we stand")
    session.dtmf("#")
    session.expect_speech("control", contains="paused")
    snap = session.wait_until(lambda s: s["session"]["paused"], what="paused")
    time.sleep(0.4)
    before = len(lines_of(session.snapshot()))
    time.sleep(0.6)
    assert len(lines_of(session.snapshot())) <= before + 3  # lines already started may finish; nothing new begins
    session.dtmf("#")
    session.expect_speech("control", contains="Resuming")
    session.wait_until(lambda s: len(lines_of(s)) > before + 6, what="investigation resumed")


def test_guesses_can_change_until_the_arrest(session: Session) -> None:
    ui = session.open_ui()
    session.open_sim()
    session.setup()
    session.start()
    session.dtmf("*")
    session.expect_speech("control", contains="Press one to four")
    session.dtmf("1")
    session.expect_speech("control", contains="Vikram Shetty")
    session.dtmf("#")
    session.expect_speech("control", contains="Your call is locked: Vikram Shetty")
    session.say("My money's on Nisha.")
    session.expect_speech("control", contains="Your call is now Dr. Nisha Kapoor")
    guess = ui.expect(lambda m: m["type"] == "guess.updated" and m["guess"]["suspect_id"] == "nisha")["guess"]
    assert 0 <= guess["progress"] < 1 and guess["phase"] == "investigation"
    assert [g["suspect_id"] for g in session.repo.guesses(session.sid)] == ["vikram", "nisha"]
    snap = session.snapshot()
    assert [s["id"] for s in snap["suspects"] if s["guessed"]] == ["nisha"]


@pytest.mark.skip(reason="uses disabled /api/cases/generate endpoint")
def test_the_tip_lands_on_the_chiefs_phone_and_can_be_passed_on(client) -> None:
    job = client.post("/api/cases/generate", json={"theme": "a wedding"}).json()
    deadline = time.monotonic() + 15
    while client.get(f"/api/cases/jobs/{job['job_id']}").json()["status"] == "running" and time.monotonic() < deadline:
        time.sleep(0.05)
    case_id = client.get(f"/api/cases/jobs/{job['job_id']}").json()["case_id"]
    s = Session(client, case_id=case_id)
    try:
        s.open_sim()
        s.setup()
        s.start()
        snap = s.wait_until(lambda x: x["tip"] is not None, what="the anonymous tip")
        assert "jewel dealer" in snap["tip"]["body"] and snap["tip"]["via"] == "board"
        s.expect_speech("control", contains="anonymous tip just came in at the desk")
        tip_item = s.client.app.state.repo.get_session(s.sid)["tip"]["item"]
        if not snap["tip"]["forwarded_at"]:
            s.say("Pass the tip to Aryan.")
            s.expect_speech("hero", contains="Ritu")
        snap = s.wait_until(lambda x: x["tip"]["forwarded_by"] in ("chief", "control"), what="tip forwarded")
        assert s.repo.knows(s.sid, "hero", tip_item)
        assert clue(snap, tip_item) is not None
    finally:
        s.close()


def test_wrap_up_closing_and_arrest(session: Session) -> None:
    ui = session.open_ui()
    session.open_sim()
    session.setup()
    session.start()
    session.wait_until(lambda s: len(s["clues"]) >= 6, what="some evidence")
    session.say("Wrap it up, make the arrest.")
    session.expect_speech("hero", contains="lock in your call", timeout=30)
    closing = ui.expect(lambda m: m["type"] == "closing.started")
    assert closing["reason"] in ("ordered", "ready") and closing["deadline_in_s"] > 0
    session.say("Go ahead.")
    session.sim.expect(lambda f: f.get("type") == "end", timeout=30)
    ended = ui.expect(lambda m: m["type"] == "game.ended")["outcome"]
    assert ended["outcome"] in ("correct_strong", "correct_weak", "wrong") and ended["accused_id"]
    assert ended["guess"] is None and ended["score"] == 0
    snap = session.snapshot()
    assert snap["session"]["phase"] == "ended" and snap["outcome"]["culprit_id"] == "nisha"
    arrest = next(sc for sc in snap["scenes"] if sc["kind"] == "arrest")
    assert set(arrest["participants"]) >= {"hero", "meera", "kabir", ended["accused_id"]}


def test_pausing_freezes_the_arrest_countdown(monkeypatch, tmp_path) -> None:
    settings = configure(monkeypatch, tmp_path, GAME_CLOSING_WINDOW_S="100")  # one real second at time scale 0.01
    with make_client(settings) as client:
        s = Session(client)
        try:
            ui = s.open_ui()
            s.open_sim()
            s.setup()
            s.start()
            s.wait_until(lambda x: len(x["clues"]) >= 5, what="some evidence")
            s.command(type="wrap_up")
            ui.expect(lambda m: m["type"] == "closing.started", timeout=30)
            s.command(type="pause")
            frozen = s.wait_until(lambda x: x["session"]["paused"], what="paused")["session"]["closing"]["deadline_in_s"]
            time.sleep(1.5)
            snap = s.snapshot()
            assert snap["session"]["phase"] == "closing" and snap["session"]["closing"]["deadline_in_s"] == frozen
            s.command(type="resume")
            resumed = ui.expect(lambda m: m["type"] == "closing.started")
            assert 0 < resumed["deadline_in_s"] <= frozen
            s.wait_until(lambda x: x["session"]["phase"] in ("arrest", "ended") and not x["session"]["paused"], what="the arrest")
        finally:
            s.close()


def test_the_twilio_call_gets_only_documented_frames(monkeypatch, tmp_path) -> None:
    settings = configure(monkeypatch, tmp_path)
    with make_client(settings) as client:
        s = Session(client)
        cm = client.websocket_connect(f"/ws/relay/{s.sid}")
        from tests.conftest import Feed

        feed = Feed(cm.__enter__())
        try:
            feed.ws.send_text(json.dumps({"type": "setup", "callSid": "CA-TEST", "from": "+15550001111"}))
            time.sleep(0.2)
            assert not any(f.get("type") == "text" for f in feed.all())  # Twilio speaks the briefing itself
            feed.ws.send_text(json.dumps({"type": "prompt", "voicePrompt": "Aryan, take the case.", "last": True}))
            first = feed.expect(lambda f: f["type"] == "text")
            feed.expect(lambda f: f["type"] == "config", timeout=20)
            for frame in feed.all():
                validate_outbound(frame)
            assert "let's move" in first["token"]
            assert client.app.state.repo.get_session(s.sid)["caller_number"] == "+15550001111"
        finally:
            try:
                cm.__exit__(None, None, None)
            except Exception:
                pass
            s.close()
