import { useEffect, useState } from "react";

/** Re-renders the caller every `intervalMs` with the current time (clock, countdowns, speaking pulse). */
export function useNow(intervalMs = 500): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const id = window.setInterval(() => setNow(Date.now()), intervalMs);
    return () => window.clearInterval(id);
  }, [intervalMs]);
  return now;
}
