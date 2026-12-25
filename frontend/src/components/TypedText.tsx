import { useEffect, useState } from "react";

function revealed(length: number, startedAt: number, durationMs: number, done: boolean): number {
  if (done || durationMs <= 0 || !startedAt) return length;
  const fraction = (Date.now() - startedAt) / durationMs;
  return Math.min(length, Math.max(0, Math.ceil(fraction * length)));
}

/** Reveals a line over its playback time, like subtitles keeping pace with the voice. */
export function TypedText({ text, startedAt, durationMs, done }: { text: string; startedAt: number; durationMs: number; done: boolean }) {
  const [count, setCount] = useState(() => revealed(text.length, startedAt, durationMs, done));

  useEffect(() => {
    let timer: number | undefined;
    const tick = () => {
      const n = revealed(text.length, startedAt, durationMs, done);
      setCount(n);
      if (n < text.length) timer = window.setTimeout(tick, 45);
    };
    tick();
    return () => window.clearTimeout(timer);
  }, [text, startedAt, durationMs, done]);

  const typing = count < text.length;
  return (
    <span className="typed">
      {text.slice(0, count)}
      {typing && <span className="caret" aria-hidden="true" />}
      {typing && <span className="sr-only">{text.slice(count)}</span>}
    </span>
  );
}
