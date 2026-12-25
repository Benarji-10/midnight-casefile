export interface SavedSession {
  session_id: string;
  ui_token: string;
  case_title?: string;
  chief_name?: string;
  join_code?: string;
  saved_at?: string;
}

const KEY = "midnight-casefile:chief-session";

export function loadSavedSession(): SavedSession | null {
  try {
    const raw = window.localStorage.getItem(KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<SavedSession>;
    if (typeof parsed.session_id === "string" && typeof parsed.ui_token === "string") {
      return parsed as SavedSession;
    }
  } catch {
    // corrupted entry; treat as absent
  }
  return null;
}

export function saveSession(session: SavedSession): void {
  try {
    window.localStorage.setItem(KEY, JSON.stringify({ ...session, saved_at: new Date().toISOString() }));
  } catch {
    // storage may be unavailable (private mode); resuming is then simply not offered
  }
}

export function clearSavedSession(): void {
  try {
    window.localStorage.removeItem(KEY);
  } catch {
    // ignore
  }
}
