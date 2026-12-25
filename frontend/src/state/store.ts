import type {
  ClueView,
  ContradictionView,
  LineView,
  Outcome,
  SceneView,
  Snapshot,
  UiEvent,
} from "../types";

/** A line as the board plays it: `startedAt`/`durationMs` drive the typewriter; history lines are simply `done`. */
export interface LiveLine extends LineView {
  startedAt: number;
  durationMs: number;
  audible: boolean;
  done: boolean;
}

export interface LiveScene extends SceneView {
  lines: LiveLine[];
}

export interface TimedEvent {
  event: UiEvent;
  at: number;
}

export interface BoardState {
  snapshot: Snapshot | null;
  scenes: LiveScene[];
  radio: LiveLine[];
  /** thread id -> who is composing a line there right now */
  thinking: Record<string, string>;
  /** client ms when ids first appeared (new clue / contradiction highlight) */
  fresh: Record<string, number>;
  elapsedBase: number;
  syncedAt: number;
  closingDeadline: number | null;
  /** while paused in the closing window the countdown is frozen at this many ms */
  closingRemainingMs: number | null;
}

export type StoreAction =
  | { kind: "snapshot"; snapshot: Snapshot; at: number; replay: TimedEvent[] }
  | { kind: "event"; event: UiEvent; at: number };

const RUNNING = new Set(["investigation", "closing", "arrest"]);

function historyLine(line: LineView, previous?: LiveLine): LiveLine {
  if (previous) return { ...previous, ...line, startedAt: previous.startedAt, durationMs: previous.durationMs, done: previous.done };
  return { ...line, startedAt: 0, durationMs: 0, audible: false, done: true };
}

export function boardStateFrom(snapshot: Snapshot | null, at: number, previous?: BoardState): BoardState {
  const prevLines = new Map<number, LiveLine>();
  previous?.scenes.forEach((s) => s.lines.forEach((l) => prevLines.set(l.id, l)));
  previous?.radio.forEach((l) => prevLines.set(l.id, l));
  const scenes: LiveScene[] = (snapshot?.scenes ?? []).map((s) => ({
    ...s,
    lines: s.lines.map((l) => historyLine(l, prevLines.get(l.id))),
  }));
  const radio = (snapshot?.radio ?? []).map((l) => historyLine(l, prevLines.get(l.id)));
  const session = snapshot?.session;
  const closing = session?.closing;
  let closingDeadline: number | null = null;
  let closingRemainingMs: number | null = null;
  if (session?.phase === "closing" && closing?.deadline_in_s != null) {
    if (session.paused) closingRemainingMs = closing.deadline_in_s * 1000;
    else closingDeadline = at + closing.deadline_in_s * 1000;
  } else if (session?.phase === "closing") {
    closingDeadline = previous?.closingDeadline ?? null;
    closingRemainingMs = previous?.closingRemainingMs ?? null;
  }
  let elapsedBase = session?.elapsed_s ?? 0;
  let syncedAt = at;
  if (previous?.snapshot && session && RUNNING.has(session.phase) && previous.snapshot.session.phase === session.phase) {
    // Keep the local clock when it agrees with the server (its elapsed_s is floored to whole seconds).
    const local = elapsedSeconds(previous, at);
    if (Math.abs(local - elapsedBase) < 2) {
      elapsedBase = previous.elapsedBase;
      syncedAt = previous.syncedAt;
    }
  }
  return {
    snapshot,
    scenes,
    radio,
    thinking: previous?.thinking ?? {},
    fresh: previous?.fresh ?? {},
    elapsedBase,
    syncedAt,
    closingDeadline,
    closingRemainingMs,
  };
}

/** Seconds left in the Chief's last-call window, or null outside it. */
export function closingSecondsLeft(state: BoardState, now: number): number | null {
  if (state.snapshot?.session.phase !== "closing") return null;
  if (state.closingDeadline !== null) return Math.max(0, (state.closingDeadline - now) / 1000);
  if (state.closingRemainingMs !== null) return state.closingRemainingMs / 1000;
  return null;
}

/** Seconds since the Chief gave the word (frozen once the case ends). */
export function elapsedSeconds(state: BoardState, now: number): number {
  const phase = state.snapshot?.session.phase;
  if (!phase || !RUNNING.has(phase)) return state.elapsedBase;
  return state.elapsedBase + Math.max(0, now - state.syncedAt) / 1000;
}

function upsertById<T extends { id: string }>(list: T[], item: T): T[] {
  const i = list.findIndex((x) => x.id === item.id);
  if (i === -1) return [...list, item];
  const next = list.slice();
  next[i] = item;
  return next;
}

function upsertLine(lines: LiveLine[], line: LiveLine): LiveLine[] {
  const i = lines.findIndex((l) => l.id === line.id);
  if (i === -1) return [...lines, line].sort((a, b) => a.id - b.id);
  const next = lines.slice();
  next[i] = line;
  return next;
}

function placeholderScene(line: LineView): LiveScene {
  return {
    id: line.scene_id,
    kind: "interrogation",
    thread_id: line.thread_id,
    title: "",
    participants: [line.speaker_id],
    participant_names: [line.speaker_name],
    status: "active",
    summary: null,
    task_id: null,
    started_at: line.created_at,
    ended_at: null,
    lines: [],
  };
}

function withSnapshot(state: BoardState, patch: (s: Snapshot) => Snapshot): BoardState {
  if (!state.snapshot) return state;
  return { ...state, snapshot: patch(state.snapshot) };
}

function markFresh(state: BoardState, id: string, at: number): Record<string, number> {
  return state.fresh[id] ? state.fresh : { ...state.fresh, [id]: at };
}

export function applyEvent(state: BoardState, event: UiEvent, at: number): BoardState {
  switch (event.type) {
    case "snapshot":
      return boardStateFrom(event.snapshot, at, state);

    case "line.started": {
      const line = event.line;
      if (!line || line.id === undefined) return state;
      const live: LiveLine = { ...line, startedAt: at, durationMs: Math.max(0, event.duration_s * 1000), audible: event.audible, done: false };
      if (line.thread_id === "chief") return { ...state, radio: upsertLine(state.radio, live) };
      const exists = state.scenes.some((s) => s.id === line.scene_id);
      const scenes = (exists ? state.scenes : [...state.scenes, placeholderScene(line)]).map((s) =>
        s.id === line.scene_id ? { ...s, lines: upsertLine(s.lines, live) } : s
      );
      const thinking = { ...state.thinking };
      if (thinking[line.thread_id] === line.speaker_id) delete thinking[line.thread_id];
      return { ...state, scenes, thinking };
    }

    case "line.finished": {
      const finish = (lines: LiveLine[]) => lines.map((l) => (l.id === event.line_id ? { ...l, done: true } : l));
      if (event.thread_id === "chief") return { ...state, radio: finish(state.radio) };
      return { ...state, scenes: state.scenes.map((s) => (s.id === event.scene_id ? { ...s, lines: finish(s.lines) } : s)) };
    }

    case "scene.started":
    case "scene.ended": {
      const scene = event.scene;
      if (scene.kind === "chief") return state;
      const existing = state.scenes.find((s) => s.id === scene.id);
      const merged: LiveScene = { ...scene, lines: existing?.lines ?? [] };
      const scenes = existing ? state.scenes.map((s) => (s.id === scene.id ? merged : s)) : [...state.scenes, merged];
      if (event.type === "scene.ended" && state.thinking[scene.thread_id]) {
        const thinking = { ...state.thinking };
        delete thinking[scene.thread_id];
        return { ...state, scenes, thinking };
      }
      return { ...state, scenes };
    }

    case "thinking": {
      const thinking = { ...state.thinking };
      if (event.on) thinking[event.thread_id] = event.speaker_id;
      else if (thinking[event.thread_id] === event.speaker_id) delete thinking[event.thread_id];
      return { ...state, thinking };
    }

    case "officer.updated":
      return withSnapshot(state, (s) => ({ ...s, officers: s.officers.map((o) => (o.id === event.officer.id ? event.officer : o)) }));

    case "suspect.updated":
      return withSnapshot(state, (s) => ({ ...s, suspects: s.suspects.map((c) => (c.id === event.suspect.id ? event.suspect : c)) }));

    case "clue.added":
    case "clue.updated": {
      const clue: ClueView = event.clue;
      const next = withSnapshot(state, (s) => ({ ...s, clues: upsertById(s.clues, clue) }));
      if (event.type === "clue.updated") return next;
      return { ...next, fresh: markFresh(state, clue.id, at) };
    }

    case "claim.updated":
      return withSnapshot(state, (s) => ({
        ...s,
        clues: s.clues.map((c) => (c.id === event.claim_id ? { ...c, status: event.status } : c)),
      }));

    case "contradiction.found": {
      const con: ContradictionView = event.contradiction;
      const next = withSnapshot(state, (s) => ({ ...s, contradictions: upsertById(s.contradictions, con) }));
      return { ...next, fresh: markFresh(state, con.id, at) };
    }

    case "progress.updated":
      return withSnapshot(state, (s) => ({ ...s, progress: event.progress }));

    case "tip.received":
    case "tip.forwarded":
      return withSnapshot(state, (s) => ({ ...s, tip: event.tip }));

    case "guess.updated":
      return withSnapshot(state, (s) => ({
        ...s,
        guess: event.guess,
        suspects: s.suspects.map((c) => ({ ...c, guessed: event.guess?.suspect_id === c.id })),
        officers: s.officers.map((o) => ({ ...o, guessed: event.guess?.suspect_id === o.id })),
      }));

    case "focus.changed":
      return withSnapshot(state, (s) => ({
        ...s,
        session: { ...s.session, focus: event.focus },
        officers: s.officers.map((o) => ({ ...o, focus: o.id === event.focus })),
      }));

    case "run.changed": {
      const next = withSnapshot(state, (s) => ({ ...s, session: { ...s.session, paused: event.paused, held: event.held } }));
      if (event.paused && state.snapshot?.session.phase === "closing" && state.closingDeadline !== null) {
        return { ...next, closingDeadline: null, closingRemainingMs: Math.max(0, state.closingDeadline - at) };
      }
      return next;
    }

    case "phase.changed": {
      const elapsed = elapsedSeconds(state, at);
      const base = state.snapshot?.session.phase === "briefing" ? 0 : elapsed;
      const next = withSnapshot(state, (s) => ({
        ...s,
        session: {
          ...s.session,
          phase: event.phase,
          closing: event.phase === "closing" ? { reason: event.reason ?? null, deadline_in_s: null } : null,
        },
      }));
      return {
        ...next,
        elapsedBase: base,
        syncedAt: at,
        closingDeadline: event.phase === "closing" ? state.closingDeadline : null,
        closingRemainingMs: event.phase === "closing" ? state.closingRemainingMs : null,
      };
    }

    case "closing.started": {
      const paused = !!state.snapshot?.session.paused;
      return {
        ...withSnapshot(state, (s) => ({
          ...s,
          session: { ...s.session, closing: { reason: event.reason, deadline_in_s: event.deadline_in_s } },
        })),
        closingDeadline: paused ? null : at + event.deadline_in_s * 1000,
        closingRemainingMs: paused ? event.deadline_in_s * 1000 : null,
      };
    }

    case "game.ended": {
      const outcome: Outcome = event.outcome;
      return withSnapshot(state, (s) => ({ ...s, outcome }));
    }

    case "call.status":
      return withSnapshot(state, (s) => ({ ...s, session: { ...s.session, call_active: event.active, mode: event.mode } }));

    case "vault.updated":
      return withSnapshot(state, (s) => ({ ...s, vault: event.vault }));

    default:
      return state;
  }
}

export function storeReducer(state: BoardState, action: StoreAction): BoardState {
  if (action.kind === "event") return applyEvent(state, action.event, action.at);
  let next = boardStateFrom(action.snapshot, action.at, state);
  for (const { event, at } of action.replay) next = applyEvent(next, event, at);
  return next;
}

// ---- selectors --------------------------------------------------------------------------------------------------------
export function scenesOf(state: BoardState, thread: string): LiveScene[] {
  return state.scenes.filter((s) => s.thread_id === thread);
}

export function activeScene(state: BoardState, thread: string): LiveScene | null {
  const list = scenesOf(state, thread);
  for (let i = list.length - 1; i >= 0; i -= 1) if (list[i].status === "active") return list[i];
  return null;
}

/** The most recent line on a thread that has started playing. */
export function latestLine(state: BoardState, thread: string): LiveLine | null {
  const list = scenesOf(state, thread);
  for (let i = list.length - 1; i >= 0; i -= 1) {
    const lines = list[i].lines;
    if (lines.length) return lines[lines.length - 1];
  }
  return null;
}

export function lineCount(state: BoardState): number {
  return state.scenes.reduce((n, s) => n + s.lines.length, 0);
}
