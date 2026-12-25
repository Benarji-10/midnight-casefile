import { useEffect, useRef, useState } from "react";

interface TypedTextProps {
  text: string;
  startedAt: number;
  durationMs: number;
  done: boolean;
  /** Called every frame; returns how many characters the voice has spoken, or null to fall back to the timer. */
  progress?: () => number | null;
  /** The voice starts this long after the text (phone and Twilio calls: TTS start-up). */
  leadMs?: number;
}

function byTimer(length: number, startedAt: number, durationMs: number, leadMs: number): number {
  if (durationMs <= 0 || !startedAt) return length;
  const fraction = (Date.now() - startedAt - leadMs) / durationMs;
  return Math.min(length, Math.max(0, Math.ceil(fraction * length)));
}

/** Reveals a line as it is spoken: by the voice's real progress when known, otherwise over the line's duration. */
export function TypedText({ text, startedAt, durationMs, done, progress, leadMs = 0 }: TypedTextProps) {
  const progressRef = useRef(progress);
  progressRef.current = progress;
  const [count, setCount] = useState(() => (done ? text.length : 0));

  useEffect(() => {
    if (done) {
      setCount(text.length);
      return;
    }
    let timer: number | undefined;
    let shown = 0;
    const tick = () => {
      const spoken = progressRef.current?.();
      const n = Math.min(text.length, spoken ?? byTimer(text.length, startedAt, durationMs, leadMs));
      shown = Math.max(shown, n); // never un-type
      setCount(shown);
      if (shown < text.length) timer = window.setTimeout(tick, 50);
    };
    tick();
    return () => window.clearTimeout(timer);
  }, [text, startedAt, durationMs, done, leadMs]);

  const typing = count < text.length;
  return (
    <span className="typed">
      {text.slice(0, count)}
      {typing && <span className="caret" aria-hidden="true" />}
      {typing && <span className="sr-only">{text.slice(count)}</span>}
    </span>
  );
}
