import { useCallback, useEffect, useState } from "react";
import { api, errorMessage } from "./api";
import type { CreateSessionResponse, Health, Snapshot } from "./types";
import { clearSavedSession, loadSavedSession, saveSession, type SavedSession } from "./state/savedSession";
import { LobbyPage } from "./pages/LobbyPage";
import { BoardPage } from "./pages/BoardPage";

type Route = { view: "lobby" } | { view: "board"; sid: string; token: string; initial: Snapshot | null };

const BOARD_HASH = "#case";

export default function App() {
  const [health, setHealth] = useState<Health | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);
  const [saved, setSaved] = useState<SavedSession | null>(() => loadSavedSession());
  const [route, setRoute] = useState<Route>(() => {
    const s = loadSavedSession();
    return s && window.location.hash === BOARD_HASH ? { view: "board", sid: s.session_id, token: s.ui_token, initial: null } : { view: "lobby" };
  });

  useEffect(() => {
    api
      .health()
      .then(setHealth)
      .catch((err) => setHealthError(errorMessage(err)));
  }, []);

  useEffect(() => {
    const url = route.view === "board" ? BOARD_HASH : window.location.pathname + window.location.search;
    window.history.replaceState(null, "", url);
  }, [route.view]);

  const openCase = useCallback((res: CreateSessionResponse) => {
    const entry: SavedSession = {
      session_id: res.session_id,
      ui_token: res.ui_token,
      case_title: res.snapshot.session.case_title,
      chief_name: res.snapshot.session.chief_name,
      join_code: res.join_code,
    };
    saveSession(entry);
    setSaved(loadSavedSession());
    setRoute({ view: "board", sid: res.session_id, token: res.ui_token, initial: res.snapshot });
  }, []);

  const resume = useCallback(() => {
    if (saved) setRoute({ view: "board", sid: saved.session_id, token: saved.ui_token, initial: null });
  }, [saved]);

  const leave = useCallback(() => {
    setSaved(loadSavedSession());
    setRoute({ view: "lobby" });
  }, []);

  const newCase = useCallback(() => {
    clearSavedSession();
    setSaved(null);
    setRoute({ view: "lobby" });
  }, []);

  if (route.view === "board") {
    return (
      <BoardPage
        key={route.sid}
        sid={route.sid}
        token={route.token}
        initial={route.initial}
        health={health}
        onLeave={leave}
        onNewCase={newCase}
      />
    );
  }
  return <LobbyPage health={health} healthError={healthError} saved={saved} onOpen={openCase} onResume={resume} />;
}
