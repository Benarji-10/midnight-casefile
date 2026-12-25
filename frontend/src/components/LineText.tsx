import { createContext, useContext } from "react";
import type { LiveLine } from "../state/store";
import type { SpeechProgress } from "../voice_sdk/useVoice";
import { TypedText } from "./TypedText";

/**
 * How the board keeps text in step with what the Chief hears.
 * - sim: browser voices report their real progress, so text follows the voice word by word.
 * - lead: a phone or Twilio call; the server can only estimate speech, so text starts after the TTS start-up.
 * - off: nothing is voiced; text just plays at speaking pace.
 */
export interface VoiceSync {
  mode: "sim" | "lead" | "off";
  speechProgress: (itemId: string) => SpeechProgress;
  leadMs: number;
}

export const VoiceSyncContext = createContext<VoiceSync>({
  mode: "off",
  speechProgress: () => ({ state: "unknown", index: 0 }),
  leadMs: 0,
});

/** Text of one line, typed in step with its voice. */
export function LineText({ line }: { line: LiveLine }) {
  const sync = useContext(VoiceSyncContext);
  const followVoice = sync.mode === "sim" && line.audible && !line.done;
  const progress = followVoice
    ? () => {
        const p = sync.speechProgress(String(line.id));
        if (p.state === "playing") return p.index;
        if (p.state === "queued") return 0;
        if (p.state === "done") return line.text.length;
        // Not in the queue (yet): give the frame a moment to arrive, then fall back to the timer.
        return Date.now() - line.startedAt < 2000 ? 0 : null;
      }
    : undefined;
  const leadMs = sync.mode === "lead" && line.audible ? sync.leadMs : 0;
  return (
    <TypedText text={line.text} startedAt={line.startedAt} durationMs={line.durationMs} done={line.done} progress={progress} leadMs={leadMs} />
  );
}
