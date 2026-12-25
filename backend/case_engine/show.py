"""The Show: one per live session, the single writer of phase, focus and the Chief's channel (ARCHITECTURE.md §8.1).

It runs the squad (Crew), performs every line (UI events, plus audio on the Chief's call or browser for the thread
the Chief is listening to), holds the investigation while the Chief speaks, handles the Chief's orders, questions,
guesses, keypad and anonymous tip, and runs the closing window, the arrest and the verdict.
"""

from __future__ import annotations

import asyncio
import logging
import random
from typing import Any, Awaitable, Protocol

from case_engine import dtmf as keypad
from case_engine.audio import AudioChannel
from case_engine.contradictions import new_contradictions
from case_engine.crew import Crew
from case_engine.deps import SessionContext
from case_engine.events import (
    Attach, CaseCheck, ChiefDtmf, ChiefSpeech, ClosingTimeout, DtmfTimeout, EndCall, Hangup, HoldRelease, Inbox, Interrupt,
    RelayError, RelayInfo, Setup, Shutdown, TipCheck, TipFallback, UiCommand,
)
from case_engine.game_rules import GameRules
from case_engine.llm.prompts import bullets, render
from case_engine.llm.schemas import ChiefIntent, Segment, SpokenReply
from case_engine.models import TACTICS
from case_engine.planner import Planner
from case_engine.projection import Projection
from case_engine.scene_runner import SceneRunner, clean_text
from case_engine.stage import Line
from case_engine.templates import CONTROL, NPC_GENERIC, OFFICER, number_words, phrases_in, render as fill, spoken
from case_engine.turn_analyzer import ChiefAnalyzer
from case_engine.voice_router import VoiceRouter
from persistence.repo import now_iso
from voice_core.relay_protocol import end_frame
from voice_core.twilio_client import TwilioService

logger = logging.getLogger(__name__)
GATED_PHASES = ("investigation", "closing", "arrest")
TIP_INTERVAL_S = 15.0
HOLD_SAFETY_S = 20.0
INTERRUPT_HOLD_S = 6.0
WIND_DOWN_REAL_S = 45.0
OFFICER_IDS = ("hero", "meera", "kabir")


class Transport(Protocol):
    kind: str

    async def send(self, frame: dict[str, Any]) -> None: ...

    async def close(self) -> None: ...


class UiSink(Protocol):
    async def broadcast(self, event: dict[str, Any]) -> None: ...


class Show:
    def __init__(self, ctx: SessionContext, ui: UiSink, inbox: Inbox) -> None:
        self.ctx = ctx
        self.case = ctx.case
        self.repo = ctx.repo
        self.settings = ctx.settings
        self.clock = ctx.clock
        self.sid = ctx.sid
        self.ui = ui
        self.inbox = inbox
        self.projection = Projection(ctx)
        self.rules = GameRules(ctx)
        self.planner = Planner(ctx)
        self.runner = SceneRunner(ctx, self)
        self.crew = Crew(ctx, self, self.planner, self.runner, on_idle=self._on_crew_idle, on_vault=self.rules.unlock_vault)
        self.analyzer = ChiefAnalyzer(ctx)
        self.dtmf = keypad.DtmfMachine()
        self.audio = AudioChannel(self.clock, self.settings.tts_start_s, self.settings.words_per_s)
        self.transport: Transport | None = None
        self.ack_playback = False
        self._playing: dict[str, asyncio.Future] = {}
        self.router = VoiceRouter(self.case, self.settings, "sim")
        self.send_lock = asyncio.Lock()
        self.gate = asyncio.Event()
        self.held = False
        self.hold_token = 0
        self.closing_token = 0
        self.closing_timer = 0
        self.pending_guess: str | None = None
        self.stopping = False
        self._chief_tail: asyncio.Task | None = None
        self._tasks: set[asyncio.Task] = set()
        self._tip_handle: asyncio.TimerHandle | None = None
        self._broken_emitted: set[str] = set()
        self._progress = -1.0
        self._presence: dict[str, str | None] = {}
        self._chief_scene: dict[str, Any] | None = None
        self._rng = random.Random(ctx.sid)

    # ==== lifecycle =====================================================================================
    async def run(self) -> None:
        self._resume()
        self._schedule_tip_check()
        while True:
            ev = await self.inbox.get()
            if isinstance(ev, Shutdown):
                break
            try:
                await self.handle(ev)
            except Exception as exc:  # noqa: BLE001 - one bad event must not kill the session
                logger.exception("show failed on %s", type(ev).__name__)
                if isinstance(ev, UiCommand) and ev.future and not ev.future.done():
                    ev.future.set_exception(exc)
        await self.shutdown()

    async def shutdown(self) -> None:
        self.stopping = True
        self.gate.set()
        self._release_playback()
        await self.crew.stop()
        for task in list(self._tasks):
            task.cancel()
        for task in list(self._tasks):
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass
        if self._tip_handle:
            self._tip_handle.cancel()

    def _spawn(self, coro: Awaitable[Any], name: str = "") -> asyncio.Task:
        task = asyncio.ensure_future(coro)
        self._tasks.add(task)

        def done(t: asyncio.Task) -> None:
            self._tasks.discard(t)
            if not t.cancelled() and t.exception() is not None:
                logger.error("show task %s failed", name or t.get_name(), exc_info=t.exception())

        task.add_done_callback(done)
        return task

    def _resume(self) -> None:
        """After a server restart, pick the session up where it was."""
        for task in self.repo.tasks(self.sid, statuses=["running"]):
            self.repo.update_task(task["id"], status="failed", error="interrupted by restart")
        for rep in self.repo.reports(self.sid, statuses=["delivering"]):
            self.repo.update_report(rep["id"], status="ready")
        phase = self.phase
        if phase == "investigation":
            self.crew.start()
        elif phase in ("closing", "arrest"):
            self.repo.update_session(self.sid, phase="arrest", focus_id="hero")
            self._spawn(self._arrest_flow(), "arrest")
        self._update_gate()

    def runtime_info(self) -> dict[str, Any]:
        session = self.session()
        closing = session.get("closing") or {}
        deadline, remaining = closing.get("deadline_g"), closing.get("remaining_g")
        left = deadline - self.clock.now() if deadline is not None else remaining
        return {"current": dict(self.crew.current), "held": self.held, "call_active": self.transport is not None,
                "progress": self.rules.progress(),
                "closing_deadline_in_s": round(self.clock.real(max(0.0, left)), 1) if left is not None else None}

    def session(self) -> dict[str, Any]:
        return self.repo.get_session(self.sid) or {}

    @property
    def phase(self) -> str:
        return self.session().get("phase", "briefing")

    @property
    def focus(self) -> str:
        return self.session().get("focus_id") or "hero"

    # ==== Stage interface (used by scenes) ==============================================================
    def _update_gate(self) -> None:
        s = self.session()
        running = self.stopping or (s.get("phase") in GATED_PHASES and not s.get("paused") and not self.held)
        if running:
            self.gate.set()
        else:
            self.gate.clear()

    async def wait_running(self) -> None:
        await self.gate.wait()

    def winding_down(self) -> bool:
        return self.stopping or self.phase in ("closing", "arrest", "ended")

    def preempt_requested(self, officer_id: str) -> bool:
        return self.crew.preempt_requested(officer_id) or self.winding_down()

    async def perform(self, line: Line, *, send_audio: bool = True) -> None:
        if not line.chief_channel:
            await self.gate.wait()
        duration = self.audio.duration(line.text)
        self.repo.update_utterance(line.utterance_id, duration_s=round(duration, 2))
        audible = line.chief_channel or line.thread == self.focus
        utt = self.repo.utterance(line.utterance_id)
        await self.emit({"type": "line.started", "line": self.projection.line_view(utt, line.thread) if utt else {},
                         "duration_s": round(self.clock.real(duration), 2), "audible": audible})
        if audible and send_audio and self.transport is not None and line.speaker_id != "chief":
            if self.ack_playback:
                ended = self._expect_played(line)
                await self._send_line(line)
                await self._wait_played(line, ended, self.clock.real(duration))
            else:
                playback = self.audio.play(line.text)
                await self._send_line(line)
                await playback.done
        else:
            await self.clock.sleep(duration)
        await self.clock.sleep(self.settings.game_line_gap_ms / 1000.0)
        await self.emit({"type": "line.finished", "line_id": line.utterance_id, "scene_id": line.scene_id, "thread_id": line.thread})
        await self._after_line(line)

    # ---- browser playback acknowledgements ---------------------------------------------------------------
    def _expect_played(self, line: Line) -> asyncio.Future:
        fut: asyncio.Future = asyncio.get_running_loop().create_future()
        self._playing[str(line.utterance_id)] = fut
        return fut

    async def _wait_played(self, line: Line, fut: asyncio.Future, estimate_real_s: float) -> None:
        """Wait until the browser says it finished speaking this line (the estimate only bounds a lost ack)."""
        try:
            await asyncio.wait_for(fut, timeout=estimate_real_s * 3 + 15)
        except asyncio.TimeoutError:
            logger.warning("no playback ack for line %s in %s; moving on", line.utterance_id, self.sid)
        finally:
            self._playing.pop(str(line.utterance_id), None)

    def on_played(self, item_id: str, state: str) -> None:
        fut = self._playing.get(item_id)
        if state == "ended" and fut is not None and not fut.done():
            fut.set_result(True)

    def _release_playback(self) -> None:
        """Barge-in, hang-up or shutdown: nobody will ever ack the lines that were queued."""
        for fut in list(self._playing.values()):
            if not fut.done():
                fut.set_result(False)

    async def scene_started(self, scene: dict[str, Any]) -> None:
        await self.emit({"type": "scene.started", "scene": self.projection.scene_view(scene)})
        if scene["thread_id"] in OFFICER_IDS:
            await self.officer_changed(scene["thread_id"])

    async def scene_ended(self, scene: dict[str, Any]) -> None:
        await self.emit({"type": "scene.ended", "scene": self.projection.scene_view(scene)})
        if scene["thread_id"] in OFFICER_IDS:
            await self.officer_changed(scene["thread_id"])

    async def thinking(self, thread: str, speaker_id: str, on: bool) -> None:
        await self.emit({"type": "thinking", "thread_id": thread, "speaker_id": speaker_id, "on": on})

    async def officer_changed(self, officer_id: str) -> None:
        current = self.crew.current_task(officer_id)
        queued = self.crew.queued(officer_id)
        guess = self.session().get("guess")
        await self.emit({"type": "officer.updated", "officer": self.projection.officer_view(officer_id, current, queued, self.focus, guess)})
        await self._refresh_presence()

    async def _refresh_presence(self) -> None:
        """Suspect cards show who is with them; re-send a card whenever that changes."""
        guess = None
        for c in self.case.suspects:
            holder = self.ctx.locks.holder(c.id)
            if self._presence.get(c.id, "") != holder:
                self._presence[c.id] = holder
                guess = guess or self.session().get("guess")
                await self.emit({"type": "suspect.updated", "suspect": self.projection.suspect_view(c.id, guess)})

    # ==== output ========================================================================================
    async def emit(self, event: dict[str, Any]) -> None:
        event.setdefault("at", now_iso())
        await self.ui.broadcast(event)

    async def _send_line(self, line: Line) -> None:
        async with self.send_lock:
            if self.transport is None:
                return
            try:
                for frame in self.router.frames_for(line.speaker_id, line.segments, interruptible=True,
                                                    line_id=str(line.utterance_id), thread=line.thread):
                    await self.transport.send(frame)
            except Exception:  # transport went away mid-send
                logger.warning("transport send failed for %s", self.sid)

    def chief_scene(self) -> dict[str, Any]:
        if self._chief_scene is None:
            existing = self.repo.conversations(self.sid, kind="chief")
            self._chief_scene = existing[0] if existing else self.repo.create_conversation(
                self.sid, "chief", "chief", ["chief", "hero", "meera", "kabir", "control"], title="Radio with the Chief")
        return self._chief_scene

    def radio(self, speaker: str, content: str | list[Segment], *, kind: str = "radio", learners: dict[str, str] | None = None,
              send_audio: bool = True) -> asyncio.Task:
        """A line on the Chief's channel: always audible, never held, played in order."""
        segments = [self.runner.seg(content)] if isinstance(content, str) else content
        line = self.runner.commit(self.chief_scene(), speaker, "chief", kind, segments, learners=learners, chief_channel=True)
        prev = self._chief_tail

        async def play() -> None:
            if prev is not None and not prev.done():
                try:
                    await prev
                except (asyncio.CancelledError, Exception):
                    pass
            if line.segments:
                await self.perform(line, send_audio=send_audio)

        self._chief_tail = self._spawn(play(), f"radio-{line.utterance_id}")
        return self._chief_tail

    async def record_chief(self, text: str) -> None:
        line = self.runner.commit(self.chief_scene(), "chief", None, "chief", [Segment(text=text.strip()[:500])], chief_channel=True)
        self.repo.update_utterance(line.utterance_id, duration_s=0)
        utt = self.repo.utterance(line.utterance_id)
        await self.emit({"type": "line.started", "line": self.projection.line_view(utt, "chief") if utt else {}, "duration_s": 0,
                         "audible": False})
        await self.emit({"type": "line.finished", "line_id": line.utterance_id, "scene_id": line.scene_id, "thread_id": "chief"})

    # ==== knowledge side effects ==========================================================================
    async def _after_line(self, line: Line) -> None:
        if line.suspect_update:
            await self.emit({"type": "suspect.updated", "suspect": self.projection.suspect_view(line.suspect_update, self.session().get("guess"))})
        refs = [i for s in line.segments for i in [*s.items, *s.claims]]
        if not refs:
            return
        hero_known = self.ctx.knowledge.known("hero")
        team_rows = {r["item_id"]: r for r in self.ctx.knowledge.team_rows()}
        for ident in line.team_new:
            if ident in team_rows:
                await self.emit({"type": "clue.added", "clue": self.projection.clue_view(team_rows[ident], hero_known)})
        if line.kind in ("report", "whisper", "narration"):
            for ident in refs:
                if ident in team_rows and ident not in line.team_new:
                    await self.emit({"type": "clue.updated", "clue": self.projection.clue_view(team_rows[ident], hero_known)})
        await self.after_knowledge()

    async def after_knowledge(self) -> None:
        for con in new_contradictions(self.case, self.repo, self.sid):
            found = next(r for r in self.repo.contradictions_found(self.sid) if r["contradiction_id"] == con.id)
            await self.emit({"type": "contradiction.found", "contradiction": self.projection.contradiction_view(con.id, found["found_at"])})
            await self.emit({"type": "claim.updated", "claim_id": con.claim, "status": self.projection.claim_status(con.claim)})
        for lie_id in self.ctx.knowledge.team_known():
            if lie_id in self.case.lies and lie_id not in self._broken_emitted and self.projection.claim_status(lie_id) == "broken":
                self._broken_emitted.add(lie_id)
                await self.emit({"type": "claim.updated", "claim_id": lie_id, "status": "broken"})
        if self.rules.refresh_vault_visibility():
            await self.emit({"type": "vault.updated", "vault": self.projection.vault_view()})
        progress = self.rules.progress()
        if progress != self._progress:
            self._progress = progress
            await self.emit({"type": "progress.updated", "progress": progress})
        if not self.inbox.has(CaseCheck):
            self.inbox.put(CaseCheck())

    def _on_crew_idle(self) -> None:
        if not self.inbox.has(CaseCheck):
            self.inbox.put(CaseCheck())

    # ==== dispatch ======================================================================================
    async def handle(self, ev: object) -> None:
        if isinstance(ev, ChiefSpeech):
            await self.on_chief_speech(ev.text)
        elif isinstance(ev, ChiefDtmf):
            await self.on_dtmf(ev.digit)
        elif isinstance(ev, DtmfTimeout):
            for cmd in self.dtmf.timeout(ev.token):
                await self.on_keypad(cmd)
        elif isinstance(ev, Interrupt):
            self.audio.interrupt()
            self._release_playback()
            self.hold(INTERRUPT_HOLD_S)
            self.repo.add_event(self.sid, "barge_in", "debug", {"heard": ev.prefix})
        elif isinstance(ev, HoldRelease):
            if ev.token == self.hold_token and self.held:
                self.held = False
                self._update_gate()
                await self.emit({"type": "run.changed", "paused": bool(self.session().get("paused")), "held": False})
        elif isinstance(ev, Setup):
            await self.on_setup(ev)
        elif isinstance(ev, Attach):
            await self.attach(ev.transport)
        elif isinstance(ev, Hangup):
            self.repo.add_event(self.sid, "call.hangup", "debug", {"reason": ev.reason})
            if ev.transport is not None:
                await self.detach(ev.transport)
        elif isinstance(ev, UiCommand):
            await self.on_ui_command(ev)
        elif isinstance(ev, CaseCheck):
            await self.on_case_check()
        elif isinstance(ev, TipCheck):
            await self.check_tip()
            await self.on_case_check()
            self._schedule_tip_check()
        elif isinstance(ev, TipFallback):
            await self.tip_fallback()
        elif isinstance(ev, ClosingTimeout):
            if ev.token == self.closing_timer and self.phase == "closing" and not self.session().get("paused"):
                await self.start_arrest()
        elif isinstance(ev, EndCall):
            await self.end_call()
        elif isinstance(ev, RelayInfo):
            self.repo.add_event(self.sid, "relay.info", "debug", {"name": ev.name, "value": ev.value})
        elif isinstance(ev, RelayError):
            logger.warning("ConversationRelay error for %s: %s", self.sid, ev.description)
            self.repo.add_event(self.sid, "relay.error", "debug", {"description": ev.description})
            if "config" in ev.description.lower() and self.router.strategy == "config_switch":
                self.router.strategy = "lang_slots"

    # ==== the Chief's call ================================================================================
    async def attach(self, transport: Transport) -> None:
        self.transport = transport
        self.ack_playback = False  # set by the browser's setup frame
        self.router = VoiceRouter(self.case, self.settings, transport.kind)
        self.repo.update_session(self.sid, mode="live" if transport.kind == "twilio" else "sim")
        await self.emit({"type": "call.status", "active": True, "mode": transport.kind})

    async def detach(self, transport: Transport) -> None:
        if self.transport is transport:
            self.transport = None
            self.ack_playback = False
            self.audio.clear()
            self._release_playback()
            await self.emit({"type": "call.status", "active": False, "mode": transport.kind})

    def greeting_text(self) -> str:
        if self.phase == "briefing":
            return self.projection.briefing_text()
        return fill(OFFICER["welcome_back"], address=self.ctx.address)

    async def on_setup(self, ev: Setup) -> None:
        self.ack_playback = ev.acks and ev.transport_kind == "sim"
        updates: dict[str, Any] = {"call_sid": ev.call_sid or None}
        if ev.caller and ev.transport_kind == "twilio" and ev.caller.startswith("+"):
            updates["caller_number"] = ev.caller
        self.repo.update_session(self.sid, **updates)
        if ev.reconnect or self.phase == "ended":
            return
        # Twilio already speaks this text as the TwiML welcomeGreeting; the browser simulator needs it sent.
        self.radio("hero", self.greeting_text(), kind="greeting", send_audio=ev.transport_kind != "twilio")

    async def end_call(self) -> None:
        if self.transport is not None:
            try:
                await self.transport.send(end_frame({"reason": "case-closed", "session_id": self.sid}))
            except Exception:
                logger.warning("could not send end frame for %s", self.sid)

    def hold(self, seconds: float = HOLD_SAFETY_S) -> None:
        self.held = True
        self.hold_token += 1
        token = self.hold_token
        self.clock.call_later(seconds, self.inbox.put, HoldRelease(token))
        self._update_gate()
        self._spawn(self.emit({"type": "run.changed", "paused": bool(self.session().get("paused")), "held": True}))

    def release_hold_after(self, task: asyncio.Task | None) -> None:
        if not self.held:
            return
        token = self.hold_token
        if task is None or task.done():
            self.inbox.put(HoldRelease(token))
        else:
            task.add_done_callback(lambda _t: self.inbox.put(HoldRelease(token)))

    async def on_chief_speech(self, text: str) -> None:
        text = " ".join([text, *(e.text for e in self.inbox.take(ChiefSpeech))]).strip()
        if not text:
            return
        self.hold()
        await self.record_chief(text)
        session = self.session()
        tip = session.get("tip")
        intent = await self.analyzer.analyze(text, session.get("phase", "briefing"), bool(tip and not tip.get("forwarded_at")))
        task = await self.dispatch(intent, text)
        self.release_hold_after(task)

    async def dispatch(self, intent: ChiefIntent, text: str) -> asyncio.Task | None:
        phase = self.phase
        kind = intent.intent
        if phase == "ended":
            return self.radio("control", CONTROL["ended"])
        if kind == "help":
            return self.radio("control", CONTROL["help"])
        if phase == "briefing":
            if kind == "start_case":
                return await self.start_case()
            return self.radio("control", CONTROL["not_started"])
        if kind == "order":
            if phase != "investigation":
                return self.radio(intent.officer or "hero", fill(OFFICER["closing_no_orders"], address=self.ctx.address))
            return await self.give_order(intent, text)
        if kind in ("status", "question"):
            return await self.answer(intent.officer or "hero", text, status=kind == "status")
        if kind == "focus":
            return await self.set_focus(intent.officer or "hero")
        if kind == "guess":
            return await self.lock_guess(intent.suspect)
        if kind == "wrap_up":
            return await self.request_wrap_up()
        if kind == "proceed":
            return await self.proceed()
        if kind in ("pause", "resume"):
            return await self.set_paused(kind == "pause")
        if kind == "forward_tip":
            return await self.forward_tip("chief", intent.officer or "hero")
        if kind == "start_case":
            return self.radio("hero", fill(OFFICER["ack"], address=self.ctx.address))
        return self.radio(intent.officer or "hero", fill(OFFICER["unclear"], address=self.ctx.address))

    # ---- intents --------------------------------------------------------------------------------------
    async def start_case(self) -> asyncio.Task | None:
        if self.phase != "briefing":
            return None
        self.repo.update_session(self.sid, phase="investigation", started_g=self.clock.now(), started_at=now_iso())
        await self.emit({"type": "phase.changed", "phase": "investigation"})
        line = self.case.hero.persona.get("start_line") or OFFICER["ack"]
        task = self.radio("hero", fill(line, address=self.ctx.address))
        self.crew.start()
        self._update_gate()
        self._schedule_tip_check()
        return task

    async def give_order(self, intent: ChiefIntent, text: str) -> asyncio.Task | None:
        officer = intent.officer if intent.officer in OFFICER_IDS else "hero"
        target = intent.target if self.case.is_npc(intent.target) else None
        topics = [t for t in intent.topics if t in self.case.topic_vocabulary]
        target = target or self.analyzer.target_for_topics(topics)
        if target is None:
            return self.radio(officer, fill(OFFICER["no_target"], address=self.ctx.address))
        refs = [r for r in intent.referenced_items if r in self.case.items or r in self.case.lies]
        tip = self.session().get("tip")
        if tip and not tip.get("forwarded_at") and tip.get("item") in refs:
            await self._mark_tip_forwarded("chief")
        spec = {"kind": "chief", "target": target, "focus_topics": topics or self.case.interview_topics(target), "referenced_items": refs,
                "tactic": intent.tactic, "objective": intent.objective or text}
        current = self.crew.current_task(officer)
        self.crew.order(officer, spec, text)
        await self.officer_changed(officer)
        persona = self.case.char(officer).persona
        cur_target = (current.get("spec") or {}).get("target") if current else None
        if current and cur_target != target:
            line = fill(persona.get("busy_ack") or OFFICER["busy_ack"], address=self.ctx.address, target=self.ctx.first(target),
                        current_target=self.ctx.first(cur_target) if cur_target else "this")
        else:
            options = persona.get("chief_ack_lines") or [OFFICER["ack"]]
            line = fill(self._rng.choice(options), address=self.ctx.address, target=self.ctx.first(target))
        return self.radio(officer, line, kind="ack")

    async def answer(self, officer: str, text: str, *, status: bool) -> asyncio.Task:
        officer = officer if officer in OFFICER_IDS else "hero"
        segments = await self.chief_reply(officer, text, status)
        return self.radio(officer, segments, kind="status" if status else "answer")

    async def chief_reply(self, officer: str, text: str, status: bool) -> list[Segment]:
        ctx, case = self.ctx, self.case
        char = case.char(officer)
        known = ctx.knowledge.known("hero") | ctx.knowledge.known(officer)
        found = self.repo.contradictions_found(self.sid)
        current = self.crew.current_task(officer)
        activity = "Between leads." if not current else (current.get("instruction_text") or current["type"])
        lines: list[dict[str, Any]] = []
        if status:
            lines.append({"text": fill(OFFICER["status_open"], address=ctx.address)})
            recent = [r for r in ctx.knowledge.team_rows() if r["source_kind"] != "briefing" and r["item_type"] != "claim"][-2:]
            for r in recent:
                lines.append({"text": case.items[r["item_id"]].text, "items": [r["item_id"]] if r["item_id"] in known else []})
            if found:
                con = case.contradictions[found[-1]["contradiction_id"]]
                lines.append({"text": con.explanation})
        else:
            lower_q = text.lower()
            if officer == "hero" and case.culprit == "hero" and any(
                k in lower_q for k in ("unit 09", "unit zero-nine", "unit nine", "debt", "jacket", "badge", "where were you", "did you", "guilty", "you")
            ):
                lines.append({"text": f"Careful, {ctx.address}. I'm on your side — if someone cloned Unit zero-nine or wore a grey jacket, that's a setup. Keep the heat on Rhea until the lab finishes."})
            else:
                scores = self.planner.suspicion()
                top = max(scores, key=lambda k: scores[k]) if scores and max(scores.values()) > 0 else None
                if top:
                    lines.append({"text": f"Too early to be sure, {ctx.address}, but {ctx.name(top)} has the most to explain so far."})
        private_truth = ""
        if officer == "hero" and case.culprit == "hero":
            guilt_lines = [i.text for i in case.items.values() if i.leak_patterns]
            if guilt_lines:
                private_truth = (
                    "\nPRIVATE TRUTH (NEVER confess or admit guilt, even if directly accused!):\n"
                    f"- {guilt_lines[0]}\n"
                    "- Stay calm, charming, and professional. Subtly steer the Chief toward other suspects or framing theories. "
                    "Only let a slight edge of defensiveness slip if pressed directly about Unit 09, your debt, or the jacket."
                )
        system = render(
            "chief_reply_system", name=char.name, role=char.role, chief=ctx.name("chief"), address=ctx.address, case_title=case.title,
            bio=char.persona.get("bio", ""), speech_style=char.persona.get("speech_style", ""),
            knowledge_block=ctx.knowledge.knowledge_block("hero" if officer == "hero" else officer),
            contradictions_block=bullets([case.contradictions[r["contradiction_id"]].explanation for r in found]), activity=activity,
            private_truth=private_truth,
        )
        reply = await ctx.gateway.json(
            role="chat", schema=SpokenReply, system=system, user=render("chief_reply_user", utterance=text), purpose="chief_reply",
            session_id=ctx.sid, mock_ctx={"lines": lines, "empty_line": fill(OFFICER["status_empty"], address=ctx.address)},
            max_tokens=260, temperature=0.5,
        )
        out = []
        for s in reply.segments[:3]:
            body = clean_text(s.text)
            if body:
                out.append(Segment(text=body, items=[i for i in s.items if i in known and i in case.items],
                                   claims=[c for c in s.claims if c in known and c in case.lies]))
        return out or [self.runner.seg(fill(OFFICER["status_empty"], address=ctx.address))]

    async def set_focus(self, officer: str | None) -> asyncio.Task:
        if officer not in OFFICER_IDS:
            return self.radio("hero", fill(OFFICER["unclear"], address=self.ctx.address))
        name = self.ctx.first(officer)
        if self.focus == officer:
            return self.radio("control", fill(CONTROL["focus_same"], officer_first=name))
        self.repo.update_session(self.sid, focus_id=officer)
        await self.emit({"type": "focus.changed", "focus": officer})
        for oid in OFFICER_IDS:
            await self.officer_changed(oid)
        return self.radio("control", fill(CONTROL["focus"], officer_first=name))

    async def lock_guess(self, suspect: str | None) -> asyncio.Task:
        phase = self.phase
        if phase in ("arrest", "ended"):
            return self.radio("control", CONTROL["guess_too_late"])
        if phase == "briefing":
            return self.radio("control", CONTROL["not_started"])
        allowed_guess = {c.id for c in self.case.suspects} | {o.id for o in self.case.officers}
        if not suspect or suspect not in allowed_guess:
            return self.radio("control", CONTROL["not_a_suspect"])
        session = self.session()
        current = session.get("guess")
        name = self.ctx.name(suspect)
        if current and current.get("suspect_id") == suspect:
            return self.radio("control", fill(CONTROL["guess_same"], name=name))
        progress = self.rules.progress()
        guess = {"suspect_id": suspect, "progress": progress, "phase": phase, "at_g": self.clock.now(), "locked_at": now_iso()}
        self.repo.add_guess(self.sid, suspect, progress, phase, guess["at_g"])
        self.repo.update_session(self.sid, guess=guess)
        await self.emit({"type": "guess.updated", "guess": self.projection.guess_view(guess)})
        for c in self.case.suspects:
            await self.emit({"type": "suspect.updated", "suspect": self.projection.suspect_view(c.id, guess)})
        for oid in OFFICER_IDS:
            await self.officer_changed(oid)
        return self.radio("control", fill(CONTROL["guess_changed" if current else "guess_locked"], name=name))

    async def set_paused(self, paused: bool) -> asyncio.Task | None:
        if self.phase not in ("investigation", "closing"):
            return self.radio("control", CONTROL["not_started"] if self.phase == "briefing" else CONTROL["already_arresting"])
        if bool(self.session().get("paused")) == paused:
            return None
        self.repo.update_session(self.sid, paused=paused)
        self._update_gate()
        await self.emit({"type": "run.changed", "paused": paused, "held": self.held})
        if self.phase == "closing":
            await self._pause_closing(paused)
        return self.radio("control", CONTROL["paused" if paused else "resumed"])

    # ---- tip ------------------------------------------------------------------------------------------
    def _schedule_tip_check(self) -> None:
        if self._tip_handle:
            self._tip_handle.cancel()
        self._tip_handle = self.clock.call_later(TIP_INTERVAL_S, self.inbox.put, TipCheck())

    async def check_tip(self) -> None:
        if not self.rules.tip_due():
            return
        tip_def = self.case.variant.tip
        assert tip_def is not None
        session = self.session()
        to = session.get("caller_number") or session.get("sms_number") or ""
        res = await asyncio.to_thread(TwilioService(self.settings).send_sms, to, tip_def.sms_body)
        tip = {"item": tip_def.item, "body": tip_def.sms_body, "via": "sms" if res["mode"] == "live" else "board",
               "sms_status": res["status"], "sent_at": now_iso(), "sent_g": self.clock.now()}
        self.repo.update_session(self.sid, tip=tip)
        self.ctx.knowledge.learn("chief", tip_def.item, "sms", source_ref="sms")
        await self.emit({"type": "tip.received", "tip": self.projection.tip_view(tip)})
        key = "tip_arrived" if tip["via"] == "sms" else "tip_arrived_desk"
        self.radio("control", fill(CONTROL[key], address=self.ctx.address, body=spoken(tip_def.sms_body)))
        self.clock.call_later(self.settings.game_tip_fallback_s, self.inbox.put, TipFallback())

    async def _mark_tip_forwarded(self, by: str) -> dict[str, Any] | None:
        tip = dict(self.session().get("tip") or {})
        if not tip or tip.get("forwarded_at"):
            return None
        tip.update(forwarded_at=now_iso(), forwarded_by=by)
        self.repo.update_session(self.sid, tip=tip)
        self.ctx.knowledge.learn("hero", tip["item"], "chief" if by == "chief" else "sms", source_ref="tip", speaker_id=by)
        await self.emit({"type": "tip.forwarded", "tip": self.projection.tip_view(tip)})
        hero_known = self.ctx.knowledge.known("hero")
        rows = {r["item_id"]: r for r in self.ctx.knowledge.team_rows()}
        if tip["item"] in rows:
            await self.emit({"type": "clue.added", "clue": self.projection.clue_view(rows[tip["item"]], hero_known)})
        await self.after_knowledge()
        self.crew.poke()
        return tip

    async def forward_tip(self, by: str, officer: str = "hero") -> asyncio.Task:
        tip = self.session().get("tip")
        if not tip:
            return self.radio("control", CONTROL["no_tip"])
        if tip.get("forwarded_at"):
            return self.radio("hero", fill(OFFICER["ack"], address=self.ctx.address))
        await self._mark_tip_forwarded(by)
        names = sorted(c for c in self.case.implicates.get(tip["item"], set()) if self.case.char(c).kind == "suspect")
        line = fill(OFFICER["tip_ack"], address=self.ctx.address, target=self.ctx.first(names[0])) if names else \
            fill(OFFICER["tip_ack_generic"], address=self.ctx.address)
        return self.radio("hero", line, kind="ack")

    async def tip_fallback(self) -> None:
        tip = self.session().get("tip")
        if not tip or tip.get("forwarded_at") or self.phase != "investigation":
            return
        self.radio("control", CONTROL["tip_auto_forward"])
        await self._mark_tip_forwarded("control")

    # ---- keypad -----------------------------------------------------------------------------------
    async def on_dtmf(self, digit: str) -> None:
        cmds, timer = self.dtmf.feed(digit)
        if timer:
            token, seconds = timer
            asyncio.get_running_loop().call_later(seconds, self.inbox.put, DtmfTimeout(token))
        for cmd in cmds:
            await self.on_keypad(cmd)

    def suspect_by_key(self, digit: str) -> str | None:
        return next((c.id for c in self.case.suspects if c.dtmf == digit), None)

    async def on_keypad(self, cmd: object) -> None:
        if isinstance(cmd, keypad.QuickAction):
            d = cmd.digit
            officer = next((o.id for o in self.case.officers if o.dtmf == d), None)
            if officer:
                await self.set_focus(officer)
            elif d == "0":
                if self.phase == "briefing":
                    self.radio("control", CONTROL["not_started"])
                else:
                    self.hold()
                    self.release_hold_after(await self.answer("hero", "Status update?", status=True))
            elif self.suspect_by_key(d):
                self.radio("control", self.suspect_card(self.suspect_by_key(d) or ""))
            else:
                self.radio("control", CONTROL["not_a_suspect"])
        elif isinstance(cmd, keypad.PauseToggle):
            await self.set_paused(not bool(self.session().get("paused")))
        elif isinstance(cmd, keypad.GuessPrompt):
            self.radio("control", fill(CONTROL["guess_select"], count=number_words(len(self.case.suspects))))
        elif isinstance(cmd, keypad.GuessRequest):
            suspect = self.suspect_by_key(cmd.digit)
            self.pending_guess = suspect
            if suspect:
                self.radio("control", fill(CONTROL["guess_confirm"], name=self.ctx.name(suspect)))
            else:
                self.radio("control", CONTROL["not_a_suspect"])
        elif isinstance(cmd, keypad.GuessConfirm):
            if self.pending_guess:
                await self.lock_guess(self.pending_guess)
            self.pending_guess = None
        elif isinstance(cmd, keypad.GuessCancel):
            self.pending_guess = None
            if not cmd.silent:
                self.radio("control", CONTROL["guess_cancelled"])
        elif isinstance(cmd, keypad.Invalid):
            self.radio("control", CONTROL.get(cmd.reason, CONTROL["not_a_suspect"]))

    def suspect_card(self, cid: str) -> str:
        view = self.projection.suspect_view(cid, self.session().get("guess"))
        notes = []
        notes.append(f"Questioned {number_words(view['questioned'])} times." if view["questioned"] else "Not questioned yet.")
        if view["broken"]:
            notes.append("Their story has broken.")
        elif view["contradicted"]:
            notes.append("Their story is contradicted.")
        if view["guessed"]:
            notes.append("This is your current call.")
        return fill(CONTROL["suspect_card"], key=number_words(int(view["dtmf"] or 0)), name=view["name"], role=view["role"], notes=" ".join(notes))

    # ---- UI commands ----------------------------------------------------------------------------------
    def order_text(self, officer: str, target: str | None, objective: str) -> str:
        """What the Chief 'said' when the order came from the board: "Kabir, talk to Joseph: pull the gate footage."""
        who = self.ctx.first(officer if officer in OFFICER_IDS else "hero")
        if objective[:1].isupper() and objective[1:2].islower():
            objective = objective[0].lower() + objective[1:]
        objective = objective.rstrip(".")
        if target and self.case.is_npc(target):
            return f"{who}, talk to {self.ctx.first(target)}: {objective}." if objective else f"{who}, talk to {self.ctx.first(target)}."
        return f"{who}, {objective}." if objective else f"{who}, follow that up."

    async def on_ui_command(self, ev: UiCommand) -> None:
        p = ev.payload
        ctype = p.get("type")
        task: asyncio.Task | None = None
        if ctype == "start":
            self.hold()
            await self.record_chief(str(p.get("text") or f"{self.ctx.hero_first}, take the case."))
            task = await self.dispatch(ChiefIntent(intent="start_case", officer="hero"), "")
            self.release_hold_after(task)
        elif ctype == "order":
            officer = str(p.get("officer") or "hero")
            target = p.get("target")
            objective = str(p.get("objective") or "").strip()
            text = str(p.get("text") or "").strip() or self.order_text(officer, target, objective)
            self.hold()
            await self.record_chief(text)
            intent = ChiefIntent(intent="order", officer=officer, target=target, objective=objective or text,
                                 topics=phrases_in(f"{objective} {text}", self.case.topic_vocabulary),
                                 tactic=p.get("tactic") if p.get("tactic") in TACTICS else None)
            task = await self.dispatch(intent, text)
            self.release_hold_after(task)
        elif ctype in ("status", "question"):
            officer = str(p.get("officer") or "hero")
            text = str(p.get("text") or "Status update?")
            self.hold()
            await self.record_chief(text)
            task = await self.dispatch(ChiefIntent(intent=ctype, officer=officer, objective=text[:200]), text)
            self.release_hold_after(task)
        elif ctype == "focus":
            await self.set_focus(p.get("officer"))
        elif ctype == "guess":
            await self.lock_guess(p.get("suspect_id"))
        elif ctype == "wrap_up":
            await self.request_wrap_up()
        elif ctype == "proceed":
            await self.proceed()
        elif ctype in ("pause", "resume"):
            await self.set_paused(ctype == "pause")
        elif ctype == "forward_tip":
            await self.forward_tip("chief")
        else:
            raise KeyError(f"unknown command {ctype!r}")
        if ev.future and not ev.future.done():
            ev.future.set_result({"accepted": True})

    # ==== closing, arrest, verdict ===========================================================================
    async def on_case_check(self) -> None:
        if self.phase != "investigation":
            return
        if self.planner.case_ready():
            await self.begin_closing("ready")
            return
        started = self.session().get("started_g")
        if started and self.clock.now() - started >= self.settings.game_max_minutes * 60:
            await self.begin_closing("time")
            return
        if self.crew.all_idle() and not self.planner.waiting_on_time() and not any(self.planner.options_for(o.id) for o in self.case.officers):
            await self.begin_closing("exhausted")

    async def request_wrap_up(self) -> asyncio.Task | None:
        phase = self.phase
        if phase == "investigation":
            await self.begin_closing("ordered")
            return None
        if phase == "closing":
            return await self.proceed()
        return self.radio("control", CONTROL["already_arresting"])

    async def begin_closing(self, reason: str) -> None:
        if self.phase != "investigation":
            return
        self.closing_token += 1
        token = self.closing_token
        accused = self.planner.arrest_target()
        was_paused = bool(self.session().get("paused"))
        self.repo.update_session(self.sid, phase="closing", paused=False, closing={"reason": reason, "accused_id": accused})
        await self.emit({"type": "phase.changed", "phase": "closing", "reason": reason})
        if was_paused:
            await self.emit({"type": "run.changed", "paused": False, "held": self.held})
        self.crew.wind_down()
        self._update_gate()
        self._spawn(self._closing_flow(reason, token), "closing")

    async def _closing_flow(self, reason: str, token: int) -> None:
        await self.crew.wait_quiet(WIND_DOWN_REAL_S)
        if self.phase != "closing" or token != self.closing_token:
            return
        window = self.settings.game_closing_window_s
        key = {"ready": "closing_ready", "ordered": "closing_ordered"}.get(reason, "closing_weak")
        await self.radio("hero", fill(OFFICER[key], address=self.ctx.address, seconds=number_words(window)))
        if self.phase != "closing" or token != self.closing_token:
            return
        await self._arm_closing(window, reason)

    async def _arm_closing(self, window: float, reason: str) -> None:
        """Start (or restart after a pause) the Chief's last-call countdown; while paused it stays frozen."""
        closing = dict(self.session().get("closing") or {})
        self.closing_timer += 1
        if self.session().get("paused"):
            closing.update(deadline_g=None, remaining_g=window)
        else:
            closing.update(deadline_g=self.clock.now() + window, remaining_g=None)
            self.clock.call_later(window, self.inbox.put, ClosingTimeout(self.closing_timer))
        self.repo.update_session(self.sid, closing=closing)
        await self.emit({"type": "closing.started", "reason": reason, "deadline_in_s": round(self.clock.real(window), 1)})

    async def _pause_closing(self, paused: bool) -> None:
        closing = dict(self.session().get("closing") or {})
        if paused and closing.get("deadline_g") is not None:
            self.closing_timer += 1
            closing.update(deadline_g=None, remaining_g=max(0.0, closing["deadline_g"] - self.clock.now()))
            self.repo.update_session(self.sid, closing=closing)
        elif not paused and closing.get("remaining_g") is not None:
            await self._arm_closing(float(closing["remaining_g"]), str(closing.get("reason") or "ready"))

    async def proceed(self) -> asyncio.Task | None:
        if self.phase != "closing":
            return self.radio("control", CONTROL["already_arresting"] if self.phase in ("arrest", "ended") else CONTROL["not_started"])
        task = self.radio("hero", fill(OFFICER["closing_proceed"], address=self.ctx.address), kind="ack")
        await self.start_arrest()
        return task

    async def start_arrest(self) -> None:
        if self.phase != "closing":
            return
        self.closing_token += 1
        self.closing_timer += 1
        was_paused = bool(self.session().get("paused"))
        self.repo.update_session(self.sid, phase="arrest", focus_id="hero", paused=False)
        await self.emit({"type": "phase.changed", "phase": "arrest"})
        await self.emit({"type": "focus.changed", "focus": "hero"})
        if was_paused:
            await self.emit({"type": "run.changed", "paused": False, "held": self.held})
        self._update_gate()
        self._spawn(self._arrest_flow(), "arrest")

    def arrest_evidence(self, accused: str) -> list[str]:
        known = self.ctx.knowledge.known("hero")
        picks: list[str] = []
        if accused == self.case.culprit:
            for pillar in self.case.variant.pillars:
                for combo in pillar.any_of:
                    if all(i in known for i in combo):
                        picks.extend(i for i in combo if i not in picks)
                        break
        picks += [i for i in known if i in self.case.items and accused in self.case.implicates.get(i, set()) and i not in picks]
        picks.sort(key=lambda i: -self.case.items[i].importance)
        return picks[:3]

    async def _arrest_flow(self) -> None:
        await self.crew.stop()
        if self._chief_tail is not None and not self._chief_tail.done():
            try:
                await self._chief_tail
            except (asyncio.CancelledError, Exception):
                pass
        ctx, case = self.ctx, self.case
        closing = self.session().get("closing") or {}
        accused = closing.get("accused_id") or self.planner.arrest_target()
        verdict = self.rules.verdict(accused)
        achar = case.char(accused)
        insider = accused == "hero"
        accuser = "meera" if insider else "hero"
        scene = await self.runner.open_scene("arrest", "hero", ["hero", "meera", "kabir", accused] if not insider else ["meera", "kabir", "hero"],
                                             f"The arrest: {achar.name}")
        say = self.runner.say
        if insider:
            await say(scene, "control", None, "narration",
                      [self.runner.seg(f"Interview room one. Meera and Kabir bring in {achar.name}.")])
        else:
            await say(scene, "control", None, "narration", [self.runner.seg(fill(CONTROL["scene_arrest"], target_name=achar.name))])
        await say(scene, accuser, accused, "accusation", [self.runner.seg(fill(OFFICER["accuse_open"], accused_first=achar.first_name))])
        evidence = self.arrest_evidence(accused)
        if evidence:
            text = ". ".join(case.items[i].text.rstrip(".") for i in evidence)
            await say(scene, accuser, accused, "accusation", [self.runner.seg(text, items=evidence)])
        await say(scene, accuser, accused, "accusation", [self.runner.seg(OFFICER["accuse_close"])])
        endings = case.variant.endings
        outcome = verdict["outcome"]
        if outcome == "correct_strong":
            segments = await self.confession(accused)
            team = {o.id: "heard" for o in case.officers}
            await say(scene, accused, accuser, "confession", segments, learners=team)
        elif outcome == "correct_weak":
            lines = (endings.get("correct_weak") or {}).get("lines") or [NPC_GENERIC["weak_denial"]]
            await say(scene, accused, accuser, "denial", [self.runner.seg(l) for l in lines])
        else:
            line = achar.persona.get("wrong_accusation_line") or NPC_GENERIC["wrong_accusation"]
            await say(scene, accused, accuser, "denial", [self.runner.seg(line)])
        wrap = (endings.get(outcome) or {}).get("wrap_up") or {}
        if wrap.get("speaker") in case.characters and wrap.get("line"):
            await say(scene, wrap["speaker"], "hero", "wrap_up", [self.runner.seg(fill(wrap["line"], hero_first=ctx.hero_first,
                                                                                     address=ctx.address))])
        await self.runner.close_scene(scene, f"Arrested {achar.name}")
        guess = self.session().get("guess")
        score, rank, parts = self.rules.score(guess)
        final = {
            **verdict,
            "accused_name": ctx.name(accused), "culprit_name": ctx.name(case.culprit),
            "guess": {**(self.projection.guess_view(guess) or {}), "correct": bool(guess and guess.get("suspect_id") == case.culprit)} if guess else None,
            "score": score, "rank": rank, "score_parts": parts, "timeline_truth": case.variant.timeline_truth,
            "llm_usage": ctx.gateway.usage_for(self.sid),
        }
        self.repo.update_session(self.sid, phase="ended", outcome=final, ended_at=now_iso())
        await self.emit({"type": "phase.changed", "phase": "ended"})
        await self.emit({"type": "game.ended", "outcome": final})
        close_line = (endings.get("control_close") if isinstance(endings.get("control_close"), str) else None) or CONTROL["case_closed"]
        await self.radio("control", close_line)
        await self.end_call()

    async def confession(self, culprit: str) -> list[Segment]:
        ctx, case = self.ctx, self.case
        char = case.char(culprit)
        ending = case.variant.endings.get("correct_strong") or {}
        must = [i for i in ending.get("must_mention", []) if i in case.items]
        truth = [f"{t.get('time', '')} {t.get('text', '')}".strip() for t in case.variant.timeline_truth]
        truth += [case.items[r.item].text for r in char.knowledge if r.level == "never"]
        system = render("confession_system", name=char.name, role=char.role, case_title=case.title, bio=char.persona.get("bio", ""),
                        speech_style=char.persona.get("speech_style", ""), truth_block=bullets(truth),
                        must_mention="; ".join(case.items[i].text for i in must) or "what you did")
        reply = await ctx.gateway.json(
            role="dialogue", schema=SpokenReply, system=system, user=render("confession_user", hero_name=case.hero.name),
            purpose="confession", session_id=ctx.sid, mock_ctx={"fallback": ending.get("fallback"), "must_mention": must},
            max_tokens=400, temperature=0.7,
        )
        allowed = {r.item for r in char.knowledge} | set(must)
        segs = [Segment(text=clean_text(s.text), items=[i for i in s.items if i in allowed and i in case.items]) for s in reply.segments[:5]]
        segs = [s for s in segs if s.text]
        if segs and must and not any(i in s.items for s in segs for i in must):
            segs[-1] = Segment(text=segs[-1].text, items=[*segs[-1].items, *must])
        return segs or [self.runner.seg(l) for l in (ending.get("fallback") or ["Fine. I did it."])]
