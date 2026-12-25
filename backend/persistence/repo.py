"""Typed repository over the SQLite schema. JSON columns are exposed without their `_json` suffix."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from typing import Any, Iterable
import uuid

from persistence.db import Database

JSON_FIELDS: dict[str, set[str]] = {
    "case_files": {"case", "meta"},
    "sessions": {"settings", "vault", "tip", "guess", "closing", "outcome"},
    "character_state": {"active_lies", "broken_lies", "observed"},
    "conversations": {"participants"},
    "utterances": {"segments", "meta"},
    "tasks": {"spec", "result"},
    "reports": {"report"},
    "events": {"payload"},
}


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:6]}"


def _decode(table: str, row: dict[str, Any] | None) -> dict[str, Any] | None:
    if row is None:
        return None
    out: dict[str, Any] = {}
    for key, value in row.items():
        if key.endswith("_json") and key[:-5] in JSON_FIELDS.get(table, set()):
            out[key[:-5]] = json.loads(value) if value is not None else None
        else:
            out[key] = value
    return out


def _encode(table: str, fields: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in fields.items():
        if key in JSON_FIELDS.get(table, set()):
            out[f"{key}_json"] = json.dumps(value) if value is not None else None
        elif isinstance(value, bool):
            out[key] = int(value)
        else:
            out[key] = value
    return out


class Repo:
    def __init__(self, db: Database) -> None:
        self.db = db

    # ---- generic helpers --------------------------------------------------------------
    def _insert(self, table: str, fields: dict[str, Any]) -> int:
        enc = _encode(table, fields)
        cols = ", ".join(enc)
        marks = ", ".join("?" for _ in enc)
        cur = self.db.execute(f"INSERT INTO {table} ({cols}) VALUES ({marks})", list(enc.values()))
        return int(cur.lastrowid or 0)

    def _update(self, table: str, where: str, params: list[Any], fields: dict[str, Any]) -> None:
        if not fields:
            return
        enc = _encode(table, fields)
        sets = ", ".join(f"{k} = ?" for k in enc)
        self.db.execute(f"UPDATE {table} SET {sets} WHERE {where}", [*enc.values(), *params])

    def _one(self, table: str, sql: str, params: Iterable[Any]) -> dict[str, Any] | None:
        return _decode(table, self.db.query_one(sql, list(params)))

    def _all(self, table: str, sql: str, params: Iterable[Any] = ()) -> list[dict[str, Any]]:
        return [_decode(table, r) for r in self.db.query(sql, list(params))]  # type: ignore[misc]

    # ---- generated case files ------------------------------------------------------------
    def save_case_file(self, case_id: str, title: str, tagline: str, source: str, theme: str, case: dict[str, Any],
                       meta: dict[str, Any] | None = None) -> None:
        self._insert("case_files", {"id": case_id, "title": title, "tagline": tagline, "source": source, "theme": theme,
                                    "case": case, "meta": meta or {}, "created_at": now_iso()})

    def case_file(self, case_id: str) -> dict[str, Any] | None:
        return self._one("case_files", "SELECT * FROM case_files WHERE id = ?", [case_id])

    def case_files(self, limit: int = 20) -> list[dict[str, Any]]:
        return self._all("case_files", "SELECT id, title, tagline, source, theme, meta_json, created_at FROM case_files "
                                       "ORDER BY created_at DESC LIMIT ?", [limit])

    # ---- sessions -----------------------------------------------------------------------
    def create_session(self, **fields: Any) -> dict[str, Any]:
        fields.setdefault("created_at", now_iso())
        self._insert("sessions", fields)
        return self.get_session(fields["id"])  # type: ignore[return-value]

    def get_session(self, sid: str) -> dict[str, Any] | None:
        return self._one("sessions", "SELECT * FROM sessions WHERE id = ?", [sid])

    def session_by_join_code(self, code: str) -> dict[str, Any] | None:
        return self._one("sessions", "SELECT * FROM sessions WHERE join_code = ?", [code])

    def update_session(self, sid: str, **fields: Any) -> None:
        self._update("sessions", "id = ?", [sid], fields)

    # ---- character state ------------------------------------------------------------------
    def create_char_state(self, sid: str, cid: str, **fields: Any) -> None:
        self._insert("character_state", {"session_id": sid, "character_id": cid, **fields})

    def char_state(self, sid: str, cid: str) -> dict[str, Any]:
        row = self._one(
            "character_state", "SELECT * FROM character_state WHERE session_id = ? AND character_id = ?", [sid, cid]
        )
        if row is None:
            raise KeyError(f"no character_state for {sid}/{cid}")
        return row

    def char_states(self, sid: str) -> dict[str, dict[str, Any]]:
        rows = self._all("character_state", "SELECT * FROM character_state WHERE session_id = ?", [sid])
        return {r["character_id"]: r for r in rows}

    def update_char_state(self, sid: str, cid: str, **fields: Any) -> None:
        self._update("character_state", "session_id = ? AND character_id = ?", [sid, cid], fields)

    # ---- conversations (scenes) ----------------------------------------------------------------
    def create_conversation(self, sid: str, kind: str, thread_id: str, participants: list[str], *, title: str = "",
                            task_id: str | None = None) -> dict[str, Any]:
        cid = new_id("C")
        self._insert(
            "conversations",
            {"id": cid, "session_id": sid, "kind": kind, "thread_id": thread_id, "title": title, "participants": participants,
             "task_id": task_id, "status": "active", "started_at": now_iso()},
        )
        return self.conversation(cid)  # type: ignore[return-value]

    def conversation(self, cid: str) -> dict[str, Any] | None:
        return self._one("conversations", "SELECT * FROM conversations WHERE id = ?", [cid])

    def conversations(self, sid: str, *, thread_id: str | None = None, task_id: str | None = None,
                      kind: str | None = None) -> list[dict[str, Any]]:
        sql = "SELECT * FROM conversations WHERE session_id = ?"
        params: list[Any] = [sid]
        for column, value in (("thread_id", thread_id), ("task_id", task_id), ("kind", kind)):
            if value is not None:
                sql += f" AND {column} = ?"
                params.append(value)
        return self._all("conversations", sql + " ORDER BY started_at, id", params)

    def update_conversation(self, cid: str, **fields: Any) -> None:
        self._update("conversations", "id = ?", [cid], fields)

    # ---- utterances (lines) ------------------------------------------------------------------------
    def add_utterance(
        self,
        sid: str,
        conversation_id: str,
        speaker_id: str,
        kind: str,
        text_full: str,
        segments: list[dict[str, Any]],
        *,
        addressee_id: str | None = None,
        tactic: str | None = None,
        meta: dict[str, Any] | None = None,
        duration_s: float | None = None,
    ) -> dict[str, Any]:
        seq_row = self.db.query_one("SELECT COALESCE(MAX(seq), 0) AS s FROM utterances WHERE conversation_id = ?", [conversation_id])
        uid = self._insert(
            "utterances",
            {"session_id": sid, "conversation_id": conversation_id, "seq": int(seq_row["s"]) + 1 if seq_row else 1,
             "speaker_id": speaker_id, "addressee_id": addressee_id, "kind": kind, "text_full": text_full,
             "segments": segments, "tactic": tactic, "meta": meta or {}, "duration_s": duration_s, "created_at": now_iso()},
        )
        return self.utterance(uid)  # type: ignore[return-value]

    def utterance(self, uid: int) -> dict[str, Any] | None:
        return self._one("utterances", "SELECT * FROM utterances WHERE id = ?", [uid])

    def update_utterance(self, uid: int, **fields: Any) -> None:
        self._update("utterances", "id = ?", [uid], fields)

    def utterances(self, conversation_id: str) -> list[dict[str, Any]]:
        return self._all("utterances", "SELECT * FROM utterances WHERE conversation_id = ? ORDER BY seq", [conversation_id])

    def utterances_for(self, conversation_ids: list[str]) -> list[dict[str, Any]]:
        if not conversation_ids:
            return []
        marks = ",".join("?" for _ in conversation_ids)
        return self._all(
            "utterances", f"SELECT * FROM utterances WHERE conversation_id IN ({marks}) ORDER BY id", conversation_ids
        )

    def session_utterances(self, sid: str) -> list[dict[str, Any]]:
        return self._all("utterances", "SELECT * FROM utterances WHERE session_id = ? ORDER BY id", [sid])

    # ---- memories ---------------------------------------------------------------------------
    def add_memory(
        self,
        sid: str,
        owner_id: str,
        kind: str,
        content: str,
        *,
        counterpart_id: str | None = None,
        conversation_id: str | None = None,
        utterance_id: int | None = None,
    ) -> None:
        self._insert(
            "memories",
            {"session_id": sid, "owner_id": owner_id, "kind": kind, "content": content, "counterpart_id": counterpart_id,
             "conversation_id": conversation_id, "utterance_id": utterance_id, "created_at": now_iso()},
        )

    def memories(self, sid: str, owner_id: str, limit: int = 14) -> list[dict[str, Any]]:
        rows = self.db.query(
            "SELECT * FROM memories WHERE session_id = ? AND owner_id = ? ORDER BY id DESC LIMIT ?", [sid, owner_id, limit]
        )
        return list(reversed(rows))

    # ---- knowledge -----------------------------------------------------------------------------
    def learn(
        self,
        sid: str,
        holder_id: str,
        item_id: str,
        item_type: str,
        source_kind: str,
        source_ref: str | None = None,
        speaker_id: str | None = None,
    ) -> bool:
        seq_row = self.db.query_one("SELECT COALESCE(MAX(seq), 0) AS s FROM knowledge WHERE session_id = ?", [sid])
        cur = self.db.execute(
            "INSERT OR IGNORE INTO knowledge (session_id, holder_id, item_id, item_type, source_kind, source_ref, speaker_id, learned_at, seq) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [sid, holder_id, item_id, item_type, source_kind, source_ref, speaker_id, now_iso(), int(seq_row["s"]) + 1 if seq_row else 1],
        )
        return cur.rowcount == 1

    def knows(self, sid: str, holder_id: str, item_id: str) -> bool:
        return (
            self.db.query_one(
                "SELECT 1 AS k FROM knowledge WHERE session_id = ? AND holder_id = ? AND item_id = ?", [sid, holder_id, item_id]
            )
            is not None
        )

    def knowledge(self, sid: str, holder_id: str) -> list[dict[str, Any]]:
        return self.db.query("SELECT * FROM knowledge WHERE session_id = ? AND holder_id = ? ORDER BY seq", [sid, holder_id])

    def knowledge_of(self, sid: str, holders: list[str]) -> list[dict[str, Any]]:
        if not holders:
            return []
        marks = ",".join("?" for _ in holders)
        return self.db.query(f"SELECT * FROM knowledge WHERE session_id = ? AND holder_id IN ({marks}) ORDER BY seq", [sid, *holders])

    def known_ids(self, sid: str, holder_id: str) -> set[str]:
        return {r["item_id"] for r in self.db.query("SELECT item_id FROM knowledge WHERE session_id = ? AND holder_id = ?", [sid, holder_id])}

    # ---- disclosures ------------------------------------------------------------------------------
    def add_disclosure(self, sid: str, npc_id: str, item_id: str, listener_id: str, utterance_id: int | None = None) -> bool:
        cur = self.db.execute(
            "INSERT OR IGNORE INTO disclosures (session_id, npc_id, item_id, listener_id, utterance_id, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            [sid, npc_id, item_id, listener_id, utterance_id, now_iso()],
        )
        return cur.rowcount == 1

    def disclosed_to(self, sid: str, npc_id: str, listener_id: str) -> set[str]:
        rows = self.db.query(
            "SELECT item_id FROM disclosures WHERE session_id = ? AND npc_id = ? AND listener_id = ?", [sid, npc_id, listener_id]
        )
        return {r["item_id"] for r in rows}

    def disclosed_any(self, sid: str, npc_id: str) -> set[str]:
        rows = self.db.query("SELECT DISTINCT item_id FROM disclosures WHERE session_id = ? AND npc_id = ?", [sid, npc_id])
        return {r["item_id"] for r in rows}

    # ---- tasks (assignments) ---------------------------------------------------------------------------
    def create_task(self, sid: str, officer_id: str, type_: str, source: str, spec: dict[str, Any],
                    instruction_text: str = "") -> dict[str, Any]:
        tid = new_id("T")
        self._insert(
            "tasks",
            {"id": tid, "session_id": sid, "officer_id": officer_id, "type": type_, "source": source, "spec": spec,
             "instruction_text": instruction_text, "status": "queued", "result": {}, "created_at": now_iso()},
        )
        return self.task(tid)  # type: ignore[return-value]

    def task(self, tid: str) -> dict[str, Any] | None:
        return self._one("tasks", "SELECT * FROM tasks WHERE id = ?", [tid])

    def tasks(self, sid: str, *, officer_id: str | None = None, statuses: Iterable[str] | None = None,
              source: str | None = None) -> list[dict[str, Any]]:
        sql = "SELECT * FROM tasks WHERE session_id = ?"
        params: list[Any] = [sid]
        if officer_id:
            sql += " AND officer_id = ?"
            params.append(officer_id)
        if source:
            sql += " AND source = ?"
            params.append(source)
        if statuses:
            st = list(statuses)
            sql += f" AND status IN ({','.join('?' for _ in st)})"
            params += st
        return self._all("tasks", sql + " ORDER BY created_at, id", params)

    def update_task(self, tid: str, **fields: Any) -> None:
        self._update("tasks", "id = ?", [tid], fields)

    # ---- reports ---------------------------------------------------------------------------------
    def create_report(self, sid: str, task_id: str, officer_id: str, report: dict[str, Any]) -> dict[str, Any]:
        rid = new_id("R")
        self._insert(
            "reports",
            {"id": rid, "session_id": sid, "task_id": task_id, "officer_id": officer_id, "report": report, "status": "ready",
             "created_at": now_iso()},
        )
        return self.report(rid)  # type: ignore[return-value]

    def report(self, rid: str) -> dict[str, Any] | None:
        return self._one("reports", "SELECT * FROM reports WHERE id = ?", [rid])

    def reports(self, sid: str, *, statuses: Iterable[str] | None = None, officer_id: str | None = None) -> list[dict[str, Any]]:
        sql = "SELECT * FROM reports WHERE session_id = ?"
        params: list[Any] = [sid]
        if officer_id:
            sql += " AND officer_id = ?"
            params.append(officer_id)
        if statuses:
            st = list(statuses)
            sql += f" AND status IN ({','.join('?' for _ in st)})"
            params += st
        return self._all("reports", sql + " ORDER BY created_at, id", params)

    def update_report(self, rid: str, **fields: Any) -> None:
        self._update("reports", "id = ?", [rid], fields)

    # ---- guesses -----------------------------------------------------------------------------------
    def add_guess(self, sid: str, suspect_id: str, progress: float, phase: str, at_g: float) -> None:
        self._insert("guesses", {"session_id": sid, "suspect_id": suspect_id, "progress": progress, "phase": phase, "at_g": at_g,
                                 "created_at": now_iso()})

    def guesses(self, sid: str) -> list[dict[str, Any]]:
        return self.db.query("SELECT * FROM guesses WHERE session_id = ? ORDER BY id", [sid])

    # ---- contradictions ---------------------------------------------------------------------------
    def add_contradiction_found(self, sid: str, contradiction_id: str) -> bool:
        cur = self.db.execute(
            "INSERT OR IGNORE INTO contradictions_found (session_id, contradiction_id, found_at) VALUES (?, ?, ?)",
            [sid, contradiction_id, now_iso()],
        )
        return cur.rowcount == 1

    def contradictions_found(self, sid: str) -> list[dict[str, Any]]:
        return self.db.query("SELECT * FROM contradictions_found WHERE session_id = ? ORDER BY found_at", [sid])

    # ---- events ----------------------------------------------------------------------------------
    def add_event(self, sid: str, type_: str, visibility: str, payload: dict[str, Any]) -> None:
        self._insert("events", {"session_id": sid, "type": type_, "visibility": visibility, "payload": payload, "created_at": now_iso()})

    def events(self, sid: str, *, visibility: str | None = None) -> list[dict[str, Any]]:
        sql = "SELECT * FROM events WHERE session_id = ?"
        params: list[Any] = [sid]
        if visibility:
            sql += " AND visibility = ?"
            params.append(visibility)
        return self._all("events", sql + " ORDER BY id", params)
