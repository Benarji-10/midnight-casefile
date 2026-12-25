import { useCallback, useEffect, useReducer, useRef, useState } from "react";
import { api, ApiError, errorMessage, wsUrl } from "../api";
import type { Snapshot, UiEvent } from "../types";
import { boardStateFrom, storeReducer, type BoardState, type TimedEvent } from "./store";

export type LinkState = "connecting" | "open" | "closed";

export interface SessionHandle {
  state: BoardState;
  link: LinkState;
  /** Set when the session cannot be loaded at all (unknown session or bad token). */
  fatal: string | null;
  /** Transient load problem (e.g. backend unreachable) while nothing is on screen yet. */
  warning: string | null;
  refresh: () => Promise<void>;
  /** Apply an event obtained out-of-band (e.g. from a REST response) exactly like a socket event. */
  ingest: (event: UiEvent) => void;
}

const RECONNECT_MS = 1500;
const PING_MS = 20000;
const POLL_WHEN_OFFLINE_MS = 5000;
// Some projected fields (suspect "with officer", queued orders) change without an event; resync them slowly.
const RESYNC_MS = 30000;

/** Snapshot fetch + /ws/ui stream with reconnect, focus refresh and offline polling (Track 1 desk pattern). */
export function useSession(sid: string, token: string, initial: Snapshot | null = null): SessionHandle {
  const [state, dispatch] = useReducer(storeReducer, initial, (snap) => boardStateFrom(snap, Date.now()));
  const [link, setLink] = useState<LinkState>("connecting");
  const [fatal, setFatal] = useState<string | null>(null);
  const [warning, setWarning] = useState<string | null>(null);
  const fatalRef = useRef<string | null>(null);
  const stateRef = useRef(state);
  stateRef.current = state;
  // Events received while a REST snapshot request is in flight, keyed by request id.
  const windows = useRef(new Map<number, TimedEvent[]>());
  const requestSeq = useRef(0);
  const refreshTimer = useRef<number | undefined>(undefined);

  const fail = useCallback((message: string) => {
    fatalRef.current = message;
    setFatal(message);
  }, []);

  const refresh = useCallback(async () => {
    if (fatalRef.current) return;
    const id = ++requestSeq.current;
    windows.current.set(id, []);
    try {
      const snapshot = await api.snapshot(sid, token);
      dispatch({ kind: "snapshot", snapshot, at: Date.now(), replay: windows.current.get(id) ?? [] });
      setWarning(null);
    } catch (err) {
      if (err instanceof ApiError && (err.status === 401 || err.status === 403)) {
        fail("This case file's access token was rejected. Start a new case from the lobby.");
      } else if (err instanceof ApiError && err.status === 404) {
        fail("The precinct has no record of this case any more. Start a new case from the lobby.");
      } else if (!stateRef.current.snapshot) {
        // Once something is on screen we keep retrying quietly; before that, say why the board is empty.
        setWarning(errorMessage(err));
      }
    } finally {
      windows.current.delete(id);
    }
  }, [sid, token, fail]);

  const scheduleRefresh = useCallback(
    (delay = 700) => {
      window.clearTimeout(refreshTimer.current);
      refreshTimer.current = window.setTimeout(() => void refresh(), delay);
    },
    [refresh]
  );

  const ingest = useCallback(
    (event: UiEvent) => {
      const at = Date.now();
      windows.current.forEach((list) => list.push({ event, at }));
      // A line for a scene we never saw start (e.g. connected mid-scene): fetch its metadata.
      if (
        event.type === "line.started" &&
        event.line?.thread_id !== "chief" &&
        !stateRef.current.scenes.some((s) => s.id === event.line?.scene_id)
      ) {
        scheduleRefresh();
      }
      dispatch({ kind: "event", event, at });
    },
    [scheduleRefresh]
  );

  useEffect(() => {
    let disposed = false;
    let socket: WebSocket | null = null;
    let reconnectTimer: number | undefined;
    let pingTimer: number | undefined;
    let everOpened = false;

    const connect = () => {
      if (disposed || fatalRef.current) return;
      setLink("connecting");
      const ws = new WebSocket(wsUrl(`/ws/ui/${encodeURIComponent(sid)}`, { token }));
      socket = ws;
      ws.onopen = () => {
        if (disposed) return;
        setLink("open");
        // The server pushes a fresh snapshot first; on a reconnect we also refetch over REST like Track 1.
        if (everOpened) void refresh();
        everOpened = true;
        window.clearInterval(pingTimer);
        pingTimer = window.setInterval(() => {
          if (ws.readyState === WebSocket.OPEN) ws.send("ping");
        }, PING_MS);
      };
      ws.onmessage = (ev) => {
        if (disposed) return;
        let parsed: unknown;
        try {
          parsed = JSON.parse(String(ev.data));
        } catch {
          return;
        }
        if (parsed && typeof parsed === "object" && typeof (parsed as { type?: unknown }).type === "string") {
          ingest(parsed as UiEvent);
        }
      };
      ws.onclose = (ev) => {
        window.clearInterval(pingTimer);
        if (disposed) return;
        setLink("closed");
        if (ev.code === 1008) {
          // Policy close: unknown session or bad token. Confirm over REST; stop reconnecting if permanent.
          void refresh();
          return;
        }
        // Browsers report a pre-accept HTTP 403 rejection as code 1006 without ever opening: verify over REST first.
        if (!everOpened) {
          void refresh().then(() => {
            if (!disposed && !fatalRef.current) reconnectTimer = window.setTimeout(connect, RECONNECT_MS);
          });
          return;
        }
        reconnectTimer = window.setTimeout(connect, RECONNECT_MS);
      };
    };

    connect();
    if (!stateRef.current.snapshot) void refresh();

    const onFocus = () => {
      if (document.visibilityState === "visible") void refresh();
    };
    window.addEventListener("focus", onFocus);
    document.addEventListener("visibilitychange", onFocus);

    return () => {
      disposed = true;
      window.clearTimeout(reconnectTimer);
      window.clearInterval(pingTimer);
      window.clearTimeout(refreshTimer.current);
      window.removeEventListener("focus", onFocus);
      document.removeEventListener("visibilitychange", onFocus);
      if (socket) {
        socket.onclose = null;
        socket.close();
      }
    };
  }, [sid, token, refresh, ingest]);

  // Fallback polling while the socket is down so the board never goes stale; slow resync while it is up.
  useEffect(() => {
    if (fatal) return;
    const id = window.setInterval(() => void refresh(), link === "open" ? RESYNC_MS : POLL_WHEN_OFFLINE_MS);
    return () => window.clearInterval(id);
  }, [link, fatal, refresh]);

  return { state, link, fatal, warning, refresh, ingest };
}
