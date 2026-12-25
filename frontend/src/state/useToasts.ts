import { useCallback, useEffect, useRef, useState } from "react";
import type { Toast, ToastLevel } from "../components/Toasts";

/** Small toast queue: push(text, level) shows a message for a few seconds. */
export function useToasts(ttlMs = 5200) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const seq = useRef(0);
  const timers = useRef(new Map<number, number>());

  const dismiss = useCallback((id: number) => {
    setToasts((list) => list.filter((t) => t.id !== id));
    const timer = timers.current.get(id);
    if (timer !== undefined) window.clearTimeout(timer);
    timers.current.delete(id);
  }, []);

  const push = useCallback(
    (text: string, level: ToastLevel = "info") => {
      const id = ++seq.current;
      setToasts((list) => [...list.filter((t) => t.text !== text), { id, text, level }].slice(-4));
      timers.current.set(id, window.setTimeout(() => dismiss(id), level === "error" ? ttlMs * 1.6 : ttlMs));
    },
    [dismiss, ttlMs]
  );

  useEffect(() => {
    const map = timers.current;
    return () => map.forEach((timer) => window.clearTimeout(timer));
  }, []);

  return { toasts, push, dismiss };
}
