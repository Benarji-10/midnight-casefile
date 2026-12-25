"""REST, TwiML, signatures and tokens."""

from __future__ import annotations

import json

from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from twilio.request_validator import RequestValidator

from tests.conftest import Session, configure, make_client


def test_health_reports_the_llm_setup(client: TestClient) -> None:
    health = client.get("/api/health").json()
    assert health["ok"] and health["live_ready"] is False
    assert health["llm"]["provider"] == "mock" and "ghost_in_vault" in health["cases"]


def test_case_library_lists_classic_and_generated(client: TestClient) -> None:
    library = client.get("/api/cases").json()
    assert library["classic"][0]["id"] == "ghost_in_vault" and library["classic"][0]["suspects"] == 3
    assert library["generated"] == []


def test_session_snapshot_is_observer_safe(session: Session) -> None:
    snap = session.created_snapshot
    assert snap["session"]["phase"] == "briefing" and snap["session"]["focus"] == "hero"
    assert snap["session"]["chief_name"] == "DCP Sharma" and snap["session"]["address"] == "Sir"
    assert snap["session"]["briefing"].startswith("Sir, Inspector Aryan Sen.")
    assert [o["id"] for o in snap["officers"]] == ["hero", "meera", "kabir"]
    assert [s["dtmf"] for s in snap["suspects"]] == ["1", "2", "3", "4"]
    assert [e["id"] for e in snap["experts"]] == ["farah", "joseph"]
    assert {c["id"] for c in snap["clues"]} == {"F_THEFT", "E_VAULT_LOG", "F_BADGE412_OWNER"}
    blob = json.dumps(snap)
    assert "culprit" not in blob and "F_N_GUILT" not in blob and "4829" not in blob and "pillar" not in blob
    assert snap["outcome"] is None and snap["guess"] is None and snap["tip"] is None


def test_session_endpoints_require_a_token(client: TestClient, session: Session) -> None:
    assert client.get(f"/api/sessions/{session.sid}/snapshot").status_code == 401
    assert client.get(f"/api/sessions/{session.sid}/snapshot", headers={"Authorization": "Bearer nope"}).status_code == 401
    assert client.get(f"/api/sessions/{session.sid}/directors-cut", headers=session.auth).status_code == 403
    assert client.post(f"/api/sessions/{session.sid}/commands", headers=session.auth, json={"type": "explode"}).status_code == 400
    assert client.post("/api/sessions", json={"case_id": "gen-missing"}).status_code == 404
    try:
        with client.websocket_connect(f"/ws/ui/{session.sid}?token=nope") as ws:
            ws.receive_text()
        raise AssertionError("socket should have been closed")
    except WebSocketDisconnect:
        pass


def test_twiml_greets_the_chief_and_supports_dial_in(client: TestClient, session: Session) -> None:
    xml = client.post("/twiml/browser", data={"sessionId": session.sid}).text
    assert "<ConversationRelay" in xml and f"/ws/relay/{session.sid}" in xml
    assert "Sir, Inspector Aryan Sen. Helix Labs" in xml and 'dtmfDetection="true"' in xml
    assert "Meera" in xml.split('hints="')[1]
    assert "<Hangup/>" in client.post("/twiml/browser", data={}).text
    assert "<Gather" in client.post("/twiml/inbound").text
    joined = client.post("/twiml/inbound/join?attempt=1", data={"Digits": session.join_code}).text
    assert f"/ws/relay/{session.sid}" in joined
    wrong = "0000" if session.join_code != "0000" else "1111"
    assert "<Gather" in client.post("/twiml/inbound/join?attempt=1", data={"Digits": wrong}).text
    assert "<Hangup/>" in client.post("/twiml/inbound/join?attempt=3", data={"Digits": wrong}).text


def test_twilio_signatures_are_enforced(monkeypatch, tmp_path) -> None:
    token = "test_auth_token_1234567890"
    settings = configure(monkeypatch, tmp_path, TWILIO_VALIDATE_SIGNATURE="true", TWILIO_AUTH_TOKEN=token,
                         PUBLIC_BASE_URL="https://testserver")
    with make_client(settings) as client:
        s = Session(client)
        params = {"sessionId": s.sid}
        assert client.post("/twiml/browser", data=params).status_code == 403
        sig = RequestValidator(token).compute_signature("https://testserver/twiml/browser", params)
        ok = client.post("/twiml/browser", data=params, headers={"X-Twilio-Signature": sig, "X-Forwarded-Proto": "https"})
        assert ok.status_code == 200 and "<ConversationRelay" in ok.text
        try:
            with client.websocket_connect(f"/ws/relay/{s.sid}") as ws:
                ws.receive_text()
            raise AssertionError("unsigned relay socket should be rejected")
        except WebSocketDisconnect:
            pass
        ws_sig = RequestValidator(token).compute_signature(f"wss://testserver/ws/relay/{s.sid}", {})
        with client.websocket_connect(f"/ws/relay/{s.sid}", headers={"X-Twilio-Signature": ws_sig}) as ws:
            ws.send_text(json.dumps({"type": "setup", "callSid": "CA1"}))
        s.close()


def test_voice_sdk_token_and_call_me(client: TestClient, session: Session) -> None:
    token = client.get(f"/api/twilio/token?sid={session.sid}", headers=session.auth).json()
    assert token["identity"] == f"chief-{session.sid}"
    call = client.post(f"/api/sessions/{session.sid}/call", headers=session.auth, json={"to_number": "+15550002222"}).json()
    assert call["mode"] == "simulated"
    assert session.repo.get_session(session.sid)["sms_number"] == "+15550002222"
