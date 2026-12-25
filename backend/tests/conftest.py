"""Shared fixtures: isolated settings/DB, a TestClient app, a simulator call driver and a UI event feed."""

from __future__ import annotations

import json
import queue
import threading
import time
from typing import Any, Callable

import pytest
from fastapi.testclient import TestClient

from settings import Settings, get_settings

BASE_ENV = {
    "LLM_PROVIDER": "mock",
    "LLM_API_KEY": "",
    "GAME_TIME_SCALE": "0.01",
    "GAME_CLOSING_WINDOW_S": "30",
    "GAME_TIP_ENABLED": "true",
    "GAME_WHISPERS": "true",
    "GAME_RANDOMIZE_CODE": "false",
    "CASEGEN_SIMULATE": "true",
    "TWILIO_ACCOUNT_SID": "",
    "TWILIO_AUTH_TOKEN": "",
    "TWILIO_PHONE_NUMBER": "",
    "TWILIO_API_KEY": "",
    "TWILIO_API_SECRET": "",
    "TWILIO_TWIML_APP_SID": "",
    "TWILIO_VALIDATE_SIGNATURE": "false",
    "VOICE_STRATEGY": "config_switch",
    "SESSION_TOKEN_SECRET": "test-secret",
    "PUBLIC_BASE_URL": "http://localhost:8000",
    "APP_ENV": "test",
}


def configure(monkeypatch: pytest.MonkeyPatch, tmp_path, **overrides: str) -> Settings:
    monkeypatch.setattr(Settings, "model_config", {**Settings.model_config, "env_file": None})
    env = {**BASE_ENV, "DB_PATH": str(tmp_path / "test.db"), **overrides}
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    get_settings.cache_clear()
    return get_settings()


@pytest.fixture()
def app_settings(monkeypatch: pytest.MonkeyPatch, tmp_path) -> Settings:
    settings = configure(monkeypatch, tmp_path)
    yield settings
    get_settings.cache_clear()


def make_client(settings: Settings) -> TestClient:
    from main import create_app

    return TestClient(create_app(settings))


@pytest.fixture()
def client(app_settings: Settings):
    with make_client(app_settings) as c:
        yield c


class Feed:
    """Collects JSON messages from a TestClient WebSocket on a daemon thread."""

    def __init__(self, ws) -> None:
        self.ws = ws
        self.items: list[dict[str, Any]] = []
        self._q: queue.Queue = queue.Queue()
        self._lock = threading.Lock()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        while True:
            try:
                msg = json.loads(self.ws.receive_text())
            except Exception:
                return
            with self._lock:
                self.items.append(msg)
            self._q.put(msg)

    def expect(self, pred: Callable[[dict[str, Any]], bool], timeout: float = 15.0) -> dict[str, Any]:
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise AssertionError(f"timed out waiting for message; last seen: {self.items[-5:]}")
            try:
                msg = self._q.get(timeout=remaining)
            except queue.Empty:
                continue
            if pred(msg):
                return msg

    def all(self) -> list[dict[str, Any]]:
        with self._lock:
            return list(self.items)


class Session:
    def __init__(self, client: TestClient, case_id: str = "vault_breach", chief_name: str = "DCP Sharma", address: str = "Sir",
                 seed: int = 1) -> None:
        self.client = client
        res = client.post("/api/sessions", json={"case_id": case_id, "chief_name": chief_name, "address": address, "seed": seed})
        assert res.status_code == 200, res.text
        data = res.json()
        self.sid: str = data["session_id"]
        self.token: str = data["ui_token"]
        self.join_code: str = data["join_code"]
        self.created_snapshot: dict[str, Any] = data["snapshot"]
        self._cms: list[Any] = []
        self.sim: Feed | None = None
        self.ui: Feed | None = None

    @property
    def auth(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"}

    @property
    def repo(self):
        return self.client.app.state.repo

    def snapshot(self) -> dict[str, Any]:
        res = self.client.get(f"/api/sessions/{self.sid}/snapshot", headers=self.auth)
        assert res.status_code == 200, res.text
        return res.json()

    def command(self, **payload: Any) -> dict[str, Any]:
        res = self.client.post(f"/api/sessions/{self.sid}/commands", headers=self.auth, json=payload)
        assert res.status_code == 200, res.text
        return res.json()

    def open_ui(self) -> Feed:
        cm = self.client.websocket_connect(f"/ws/ui/{self.sid}?token={self.token}")
        self._cms.append(cm)
        self.ui = Feed(cm.__enter__())
        self.ui.expect(lambda m: m["type"] == "snapshot")
        return self.ui

    def open_sim(self) -> Feed:
        cm = self.client.websocket_connect(f"/ws/sim/{self.sid}?token={self.token}")
        self._cms.append(cm)
        self.sim = Feed(cm.__enter__())
        return self.sim

    def send(self, **frame: Any) -> None:
        assert self.sim is not None
        self.sim.ws.send_text(json.dumps(frame))

    def setup(self) -> dict[str, Any]:
        self.send(type="setup", callSid="SIM-TEST")
        return self.expect_speech("hero")

    def say(self, text: str) -> None:
        self.send(type="prompt", voicePrompt=text, last=True)

    def dtmf(self, digits: str) -> None:
        for d in digits:
            self.send(type="dtmf", digit=d)

    def start(self) -> dict[str, Any]:
        self.say("Aryan, take this case.")
        self.expect_speech("hero", contains="let's move")
        return self.wait_until(lambda s: s["session"]["phase"] == "investigation", what="investigation")

    def expect_speech(self, speaker: str, contains: str | None = None, timeout: float = 15.0, thread: str | None = None) -> dict[str, Any]:
        assert self.sim is not None
        return self.sim.expect(
            lambda f: f.get("type") == "text" and f.get("speaker") == speaker and (contains is None or contains.lower() in f["token"].lower())
            and (thread is None or f.get("thread") == thread),
            timeout,
        )

    def wait_until(self, pred: Callable[[dict[str, Any]], Any], timeout: float = 20.0, what: str = "condition") -> dict[str, Any]:
        deadline = time.monotonic() + timeout
        snap: dict[str, Any] = {}
        while time.monotonic() < deadline:
            snap = self.snapshot()
            if pred(snap):
                return snap
            time.sleep(0.05)
        raise AssertionError(f"timed out waiting for {what}; phase={snap.get('session', {}).get('phase')} "
                             f"clues={[c['id'] for c in snap.get('clues', [])]}")

    def close(self) -> None:
        for cm in reversed(self._cms):
            try:
                cm.__exit__(None, None, None)
            except Exception:
                pass
        self._cms.clear()


def clue(snap: dict[str, Any], ident: str) -> dict[str, Any] | None:
    return next((c for c in snap["clues"] if c["id"] == ident), None)


def lines_of(snap: dict[str, Any]) -> list[dict[str, Any]]:
    return [l for s in snap["scenes"] for l in s["lines"]]


def make_ctx(case: Any = None) -> Any:
    """An in-memory session context (mock LLM, real clock) for unit tests of engine pieces."""
    from case_engine.case_loader import load_case
    from case_engine.clock import Clock
    from case_engine.deps import SessionContext
    from case_engine.knowledge import KnowledgeStore
    from case_engine.llm.gateway import LLMGateway
    from case_engine.locks import CharacterLocks
    from case_engine.memory import MemoryStore
    from case_engine.npc_graph import NpcAgent
    from case_engine.session_setup import create_session
    from persistence.db import Database
    from persistence.repo import Repo

    case = case or load_case("vault_breach")
    repo = Repo(Database(":memory:"))
    clock = Clock(1.0)
    sid = create_session(repo, case, clock)["id"]
    settings = Settings(_env_file=None, llm_provider="mock")
    gateway = LLMGateway(settings)
    memory = MemoryStore(repo, case, sid)
    return SessionContext(sid=sid, case=case, repo=repo, settings=settings, clock=clock, gateway=gateway, memory=memory,
                          knowledge=KnowledgeStore(repo, case, sid), npc=NpcAgent(case, repo, gateway, clock, memory, sid),
                          locks=CharacterLocks(), chief_name="DCP Sharma", address="Sir", post=lambda _e: None)


@pytest.fixture()
def session(client: TestClient):
    s = Session(client)
    yield s
    s.close()
