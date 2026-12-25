import { useEffect, useRef } from "react";

/** Keeps a scroll container pinned to the bottom while the reader has not scrolled up; `resetKey` re-pins it. */
export function useStickToBottom<T extends HTMLElement>(resetKey: string) {
  const ref = useRef<T | null>(null);
  const stick = useRef(true);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const onScroll = () => {
      stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 90;
    };
    const follow = () => {
      if (stick.current) el.scrollTop = el.scrollHeight;
    };
    el.addEventListener("scroll", onScroll, { passive: true });
    const observer = new MutationObserver(follow);
    observer.observe(el, { childList: true, subtree: true, characterData: true });
    return () => {
      el.removeEventListener("scroll", onScroll);
      observer.disconnect();
    };
  }, []);
  useEffect(() => {
    stick.current = true;
    const el = ref.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [resetKey]);
  return ref;
}
