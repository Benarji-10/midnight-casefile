import { useState, type FormEvent } from "react";
import { Activity, Gavel, Mic, MicOff, Pause, Play, Send, SendHorizontal } from "lucide-react";
import type { Phase } from "../types";
import type { MicHandle } from "../voice_sdk/useVoice";
import { cx } from "../lib/format";

interface CommandBarProps {
  phase: Phase;
  paused: boolean;
  mic: MicHandle;
  onSay: (text: string) => void;
  onOrder: () => void;
  onStatus: () => void;
  onWrapUp: () => void;
  onProceed: () => void;
  onPause: (paused: boolean) => void;
}

const PLACEHOLDERS: Record<Phase, string> = {
  briefing: "Aryan, take the case.",
  investigation: "Talk to your squad: “Meera, ask Tara about the cameras”, “Status?”, “I think it's Vikram”",
  closing: "“Go ahead” to send Aryan in, or name your call: “I think it's …”",
  arrest: "The arrest is under way.",
  ended: "The case is closed.",
};

/** Speak or type to the squad; quick buttons for the common orders. */
export function CommandBar({ phase, paused, mic, onSay, onOrder, onStatus, onWrapUp, onProceed, onPause }: CommandBarProps) {
  const [text, setText] = useState("");
  const live = phase === "investigation" || phase === "closing";
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const line = text.trim();
    if (!line) return;
    onSay(line);
    setText("");
  };
  return (
    <form className="command" onSubmit={submit}>
      <div className="command-row">
        <button
          type="button"
          className={cx("mic", mic.listening && "mic-on")}
          onClick={() => (mic.listening ? mic.stop() : mic.start())}
          disabled={!mic.supported || phase === "ended"}
          title={mic.supported ? (mic.listening ? "Stop and send" : "Speak to the squad") : "Voice input needs Chrome or Edge"}
          aria-label={mic.listening ? "Stop listening" : "Speak"}
        >
          {mic.listening ? <MicOff size={18} /> : <Mic size={18} />}
        </button>
        <input
          className="command-input"
          value={mic.listening ? mic.interim : text}
          onChange={(e) => setText(e.target.value)}
          placeholder={mic.listening ? "Listening…" : PLACEHOLDERS[phase]}
          disabled={phase === "ended" || mic.listening}
          maxLength={400}
          aria-label="Your words to the squad"
        />
        <button type="submit" className="btn btn-accent" disabled={!text.trim() || phase === "ended"}>
          <SendHorizontal size={16} /> Send
        </button>
      </div>
      <div className="command-quick">
        <button type="button" className="btn btn-small" onClick={onOrder} disabled={phase !== "investigation"}>
          <Send size={14} /> Give an order
        </button>
        <button type="button" className="btn btn-small" onClick={onStatus} disabled={!live}>
          <Activity size={14} /> Status update
        </button>
        {phase === "closing" ? (
          <button type="button" className="btn btn-small btn-danger" onClick={onProceed}>
            <Gavel size={14} /> Go ahead, arrest
          </button>
        ) : (
          <button type="button" className="btn btn-small" onClick={onWrapUp} disabled={phase !== "investigation"}>
            <Gavel size={14} /> Wrap it up
          </button>
        )}
        <button type="button" className="btn btn-small" onClick={() => onPause(!paused)} disabled={!live}>
          {paused ? <Play size={14} /> : <Pause size={14} />} {paused ? "Resume" : "Pause"}
        </button>
      </div>
    </form>
  );
}
