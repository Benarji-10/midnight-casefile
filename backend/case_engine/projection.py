"""Player-safe projection: the only path from server state to the browser (ARCHITECTURE.md §7.4, §12.4).

The Chief watches the investigation, so every scene line is visible. What stays hidden until the case closes:
the culprit, pillars, secrets nobody has said aloud, and the true timeline.
"""

from __future__ import annotations

from typing import Any

from case_engine.deps import SessionContext

PALETTE = ["#d4a24c", "#b98ef0", "#7fc97f", "#f08a5d", "#e0c45c", "#6fb7d6", "#4fc1b0", "#c9b458", "#e27d9b"]
OFFICER_COLORS = {"hero": "#e8e1d3", "meera": "#e58fb1", "kabir": "#58b4e0", "control": "#9aa3ad", "chief": "#f2c14e"}
ACTIVITY = {"interview": "Interviewing", "implicate": "Questioning", "confront": "Confronting", "consult": "Consulting",
            "revisit": "Checking back with", "soften": "Working on", "probe": "Following up with", "chief": "On your order:",
            "vault": "Opening the archive"}


def _time_key(story_time: str | None) -> float:
    if not story_time:
        return 99.0
    try:
        h, m = (int(x) for x in story_time.split(":")[:2])
    except ValueError:
        return 99.0
    return (h if h >= 12 else h + 24) + m / 60


class Projection:
    def __init__(self, ctx: SessionContext) -> None:
        self.ctx = ctx
        self.case = ctx.case
        self.repo = ctx.repo
        npcs = [c.id for c in [*self.case.suspects, *self.case.precinct]]
        self.colors = {**OFFICER_COLORS, **{cid: PALETTE[i % len(PALETTE)] for i, cid in enumerate(npcs)}}

    # ---- views ---------------------------------------------------------------------------------
    def cast_view(self) -> list[dict[str, Any]]:
        out = [{"id": "chief", "name": self.ctx.chief_name, "first_name": self.ctx.chief_name, "role": "Commanding officer (you)",
                "kind": "chief", "dtmf": None, "color": self.colors["chief"], "public": "You.", "voice": None}]
        for c in self.case.characters.values():
            out.append({"id": c.id, "name": c.name, "first_name": c.first_name, "role": c.role, "kind": c.kind, "dtmf": c.dtmf,
                        "color": self.colors.get(c.id, "#cccccc"), "public": c.persona.get("public", c.role),
                        "voice": c.voice.sim.model_dump()})
        return out

    def scene_view(self, conv: dict[str, Any]) -> dict[str, Any]:
        return {"id": conv["id"], "kind": conv["kind"], "thread_id": conv["thread_id"], "title": conv.get("title") or "",
                "participants": conv["participants"], "participant_names": [self.ctx.name(p) for p in conv["participants"]],
                "status": conv["status"], "summary": conv.get("summary"), "task_id": conv.get("task_id"),
                "started_at": conv["started_at"], "ended_at": conv.get("ended_at")}

    def line_view(self, u: dict[str, Any], thread_id: str | None = None) -> dict[str, Any]:
        meta = u.get("meta") or {}
        ids = [i for s in (u.get("segments") or []) for i in [*s.get("items", []), *s.get("claims", [])]]
        if thread_id is None:
            conv = self.repo.conversation(u["conversation_id"]) or {}
            thread_id = conv.get("thread_id", "")
        return {"id": u["id"], "scene_id": u["conversation_id"], "thread_id": thread_id, "speaker_id": u["speaker_id"],
                "speaker_name": self.ctx.name(u["speaker_id"]), "addressee_id": u.get("addressee_id"), "kind": u["kind"],
                "text": u["text_full"], "tactic": u.get("tactic"), "emotion": meta.get("emotion"), "refs": ids,
                "duration_s": u.get("duration_s"), "created_at": u["created_at"]}

    def officer_view(self, officer_id: str, current: dict[str, Any] | None, queued: list[dict[str, Any]], focus: str,
                     guess: dict[str, Any] | None = None) -> dict[str, Any]:
        c = self.case.char(officer_id)
        activity, target = "Standing by", None
        if current:
            spec = current.get("spec") or {}
            target = spec.get("target")
            verb = ACTIVITY.get(spec.get("kind") or current["type"], "Working on")
            if current["source"] == "chief":
                activity = f"Your order: {current.get('instruction_text', '')[:80]}"
            elif target:
                activity = f"{verb} {self.ctx.name(target)}"
            else:
                activity = verb
        scenes = self.repo.conversations(self.ctx.sid, thread_id=officer_id)
        active = next((s for s in reversed(scenes) if s["status"] == "active"), None)
        return {"id": officer_id, "name": c.name, "first_name": c.first_name, "role": c.role, "color": self.colors.get(officer_id),
                "status": "busy" if current else "idle", "activity": activity, "target_id": target,
                "scene_id": active["id"] if active else None, "focus": focus == officer_id, "dtmf": c.dtmf,
                "guessed": bool(guess and guess.get("suspect_id") == officer_id),
                "queue": [{"id": t["id"], "label": (t.get("instruction_text") or "")[:80], "source": t["source"]} for t in queued]}

    def claim_status(self, claim_id: str) -> str:
        lie = self.case.lies[claim_id]
        state = self.repo.char_state(self.ctx.sid, lie.speaker)
        team = self.ctx.knowledge.team_known()
        if claim_id in state["broken_lies"] and any(i in team for i in [*lie.covers, *lie.on_break.reveals]):
            return "broken"
        found = {r["contradiction_id"] for r in self.repo.contradictions_found(self.ctx.sid)}
        if any(c.claim == claim_id and c.id in found for c in self.case.contradictions.values()):
            return "contradicted"
        return "open"

    def clue_view(self, row: dict[str, Any], hero_known: set[str] | None = None) -> dict[str, Any]:
        ident = row["item_id"]
        hero_known = hero_known if hero_known is not None else self.ctx.knowledge.known("hero")
        base = {"id": ident, "found_by": row["holder_id"], "origin": row.get("speaker_id"), "source_kind": row["source_kind"],
                "with_aryan": ident in hero_known, "learned_at": row["learned_at"]}
        if row["item_type"] == "claim":
            lie = self.case.lies[ident]
            return {**base, "kind": "claim", "title": lie.text, "text": lie.text, "category": "statement", "story_time": None,
                    "speaker": lie.speaker, "status": self.claim_status(ident)}
        item = self.case.items[ident]
        return {**base, "kind": item.kind, "title": item.board_title, "text": item.text, "category": item.category,
                "story_time": item.story_time, "speaker": row.get("speaker_id"), "status": None, "importance": item.importance}

    def contradiction_view(self, cid: str, found_at: str) -> dict[str, Any]:
        con = self.case.contradictions[cid]
        known = self.ctx.knowledge.known("hero")
        lie = self.case.lies[con.claim]
        return {"id": cid, "claim_id": con.claim, "claim_text": lie.text, "speaker_id": lie.speaker,
                "refuted_by": [{"id": i, "title": self.case.label(i)} for i in con.refuted_by if i in known],
                "severity": con.severity, "explanation": con.explanation, "found_at": found_at}

    def suspect_view(self, cid: str, guess: dict[str, Any] | None) -> dict[str, Any]:
        c = self.case.char(cid)
        state = self.repo.char_state(self.ctx.sid, cid)
        observed = state.get("observed") or {}
        team = self.ctx.knowledge.team_known()
        claims = [l.id for l in self.case.lies_by_speaker.get(cid, []) if l.id in team]
        statuses = [self.claim_status(l) for l in claims]
        holder = self.ctx.locks.holder(cid)
        with_officer = None
        if holder:
            task = self.repo.task(holder)
            with_officer = task["officer_id"] if task else None
        visits = sum(1 for s in self.repo.conversations(self.ctx.sid) if s["kind"] in ("interrogation", "arrest") and cid in s["participants"])
        return {"id": cid, "name": c.name, "first_name": c.first_name, "role": c.role, "public": c.persona.get("public", c.role),
                "dtmf": c.dtmf, "color": self.colors.get(cid), "stress": observed.get("stress"), "trust": observed.get("trust"),
                "observed_at": observed.get("at"), "statements": len(claims), "contradicted": "contradicted" in statuses or "broken" in statuses,
                "broken": "broken" in statuses, "questioned": visits, "with_officer": with_officer,
                "guessed": bool(guess and guess.get("suspect_id") == cid)}

    def expert_view(self, cid: str) -> dict[str, Any]:
        c = self.case.char(cid)
        return {"id": cid, "name": c.name, "first_name": c.first_name, "role": c.role, "public": c.persona.get("public", c.role),
                "color": self.colors.get(cid)}

    def vault_view(self) -> dict[str, Any] | None:
        if self.case.vault is None:
            return None
        vault = (self.repo.get_session(self.ctx.sid) or {}).get("vault") or {}
        return {"label": self.case.vault.label, "visible": bool(vault.get("visible")), "unlocked": bool(vault.get("unlocked"))}

    def tip_view(self, tip: dict[str, Any] | None) -> dict[str, Any] | None:
        if not tip:
            return None
        return {"body": tip.get("body"), "via": tip.get("via"), "sms_status": tip.get("sms_status"), "sent_at": tip.get("sent_at"),
                "forwarded_at": tip.get("forwarded_at"), "forwarded_by": tip.get("forwarded_by")}

    def guess_view(self, guess: dict[str, Any] | None) -> dict[str, Any] | None:
        if not guess:
            return None
        return {"suspect_id": guess["suspect_id"], "name": self.ctx.name(guess["suspect_id"]), "progress": guess.get("progress"),
                "phase": guess.get("phase"), "locked_at": guess.get("locked_at")}

    def timeline(self) -> list[dict[str, Any]]:
        out = []
        for ident in self.ctx.knowledge.team_known():
            item = self.case.items.get(ident)
            if item and item.story_time:
                out.append({"item_id": ident, "time": item.story_time, "title": item.board_title})
        return sorted(out, key=lambda e: _time_key(e["time"]))

    # ---- snapshot ----------------------------------------------------------------------------------
    def snapshot(self, runtime: dict[str, Any]) -> dict[str, Any]:
        sid = self.ctx.sid
        session = self.repo.get_session(sid) or {}
        phase = session.get("phase")
        focus = session.get("focus_id") or "hero"
        guess = session.get("guess")
        convs = self.repo.conversations(sid)
        threads = {c["id"]: c["thread_id"] for c in convs}
        lines_by_scene: dict[str, list[dict[str, Any]]] = {}
        for u in self.repo.session_utterances(sid):
            if u.get("duration_s") is None:
                continue  # committed (lookahead) but not performed yet: it appears with its line.started event
            lines_by_scene.setdefault(u["conversation_id"], []).append(self.line_view(u, threads.get(u["conversation_id"], "")))
        scenes = [{**self.scene_view(c), "lines": lines_by_scene.get(c["id"], [])} for c in convs if c["kind"] != "chief"]
        radio = [l for c in convs if c["kind"] == "chief" for l in lines_by_scene.get(c["id"], [])]
        current = runtime.get("current", {})
        officers = []
        for o in self.case.officers:
            cur = self.repo.task(current[o.id]) if current.get(o.id) else None
            queued = [t for t in self.repo.tasks(sid, officer_id=o.id, statuses=["queued"])]
            officers.append(self.officer_view(o.id, cur, queued, focus, guess))
        hero_known = self.ctx.knowledge.known("hero")
        started = session.get("started_g")
        closing = session.get("closing") or {}
        return {
            "session": {
                "id": sid, "case_id": self.case.id, "case_title": self.case.title, "tagline": self.case.case.tagline,
                "source": self.case.case.source, "theme": self.case.case.theme, "setting": self.case.case.setting,
                "briefing": self.briefing_text(), "phase": phase, "focus": focus, "paused": bool(session.get("paused")),
                "held": bool(runtime.get("held")), "mode": session.get("mode"), "join_code": session.get("join_code"),
                "chief_name": self.ctx.chief_name, "address": self.ctx.address, "call_active": bool(runtime.get("call_active")),
                "elapsed_s": int(self.ctx.clock.real(self.ctx.clock.now() - started)) if started else 0,
                "closing": {"reason": closing.get("reason"), "deadline_in_s": runtime.get("closing_deadline_in_s")} if phase == "closing" else None,
            },
            "cast": self.cast_view(),
            "officers": officers,
            "suspects": [self.suspect_view(c.id, guess) for c in self.case.suspects],
            "experts": [self.expert_view(c.id) for c in self.case.precinct],
            "scenes": scenes,
            "radio": radio,
            "clues": [self.clue_view(r, hero_known) for r in self.ctx.knowledge.team_rows()],
            "contradictions": [self.contradiction_view(r["contradiction_id"], r["found_at"]) for r in self.repo.contradictions_found(sid)],
            "timeline": self.timeline(),
            "vault": self.vault_view(),
            "tip": self.tip_view(session.get("tip")),
            "guess": self.guess_view(guess),
            "progress": runtime.get("progress", 0.0),
            "outcome": session.get("outcome") if phase == "ended" else None,
        }

    def briefing_text(self) -> str:
        from case_engine.templates import render as fill

        return fill(self.case.case.briefing.get("greeting", ""), address=self.ctx.address, hero_first=self.ctx.hero_first)
