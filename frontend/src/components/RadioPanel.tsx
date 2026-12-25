import type { CSSProperties } from "react";
import { Forward, Smartphone } from "lucide-react";
import type { Phase, TipView } from "../types";
import type { LiveLine } from "../state/store";
import { useStickToBottom } from "../state/useStickToBottom";
import { clockTime, colorOf, cx, firstNameOf, nameOf, type CastIndex } from "../lib/format";
import { Avatar } from "./Avatar";
import { TypedText } from "./TypedText";

interface RadioPanelProps {
  lines: LiveLine[];
  cast: CastIndex;
  tip: TipView | null;
  phase: Phase;
  onForwardTip: () => void;
}

/** Your channel: everything said to you or by you, always audible. */
export function RadioPanel({ lines, cast, tip, phase, onForwardTip }: RadioPanelProps) {
  const scrollRef = useStickToBottom<HTMLDivElement>("radio");
  const pendingTip = tip && !tip.forwarded_at;
  return (
    <section className="radio" aria-label="Your radio channel">
      <header className="panel-head">
        <h2>Your channel</h2>
        <span className="muted small">orders, reports and answers</span>
      </header>
      {tip && (
        <div className={cx("tip", pendingTip && "tip-pending")}>
          <Smartphone size={18} />
          <div>
            <p className="tip-head">
              Anonymous text {tip.via === "sms" ? "on your phone" : "to your desk"}
              {tip.sent_at && <span className="muted small"> · {clockTime(tip.sent_at)}</span>}
            </p>
            <p className="tip-body">“{tip.body}”</p>
            {pendingTip ? (
              <button type="button" className="btn btn-small btn-accent" onClick={onForwardTip} disabled={phase === "ended" || phase === "arrest"}>
                <Forward size={14} /> Pass it to Aryan
              </button>
            ) : (
              <p className="muted small">
                {tip.forwarded_by === "chief" ? "You passed it to Aryan." : "Control forwarded it to Aryan."}
              </p>
            )}
          </div>
        </div>
      )}
      <div className="radio-scroll" ref={scrollRef}>
        {lines.length === 0 && <p className="muted small">Quiet on the radio.</p>}
        {lines.map((line) => {
          const mine = line.speaker_id === "chief";
          const color = colorOf(cast, line.speaker_id);
          return (
            <div key={line.id} className={cx("radio-line", mine && "radio-mine", line.speaker_id === "control" && "radio-control")} style={{ "--c": color } as CSSProperties}>
              {!mine && <Avatar name={nameOf(cast, line.speaker_id, line.speaker_name)} color={color} size={26} speaking={!line.done} />}
              <div className="radio-bubble">
                <span className="radio-who">{mine ? "You" : firstNameOf(cast, line.speaker_id, line.speaker_name)}</span>
                <TypedText text={line.text} startedAt={line.startedAt} durationMs={line.durationMs} done={line.done} />
              </div>
            </div>
          );
        })}
      </div>
    </section>
  );
}
