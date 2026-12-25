import type { CSSProperties } from "react";
import { Eye, Headphones, MessageCircleQuestion, Send } from "lucide-react";
import type { OfficerView } from "../types";
import type { LiveLine } from "../state/store";
import { cx, firstNameOf, type CastIndex } from "../lib/format";
import { Avatar } from "./Avatar";
import { TypedText } from "./TypedText";

interface OfficerCardProps {
  officer: OfficerView;
  cast: CastIndex;
  latest: LiveLine | null;
  thinking: string | null;
  watching: boolean;
  canOrder: boolean;
  canAsk: boolean;
  onWatch: () => void;
  onListen: () => void;
  onOrder: () => void;
  onAsk: () => void;
}

/** One of the squad, live: what they're doing, what they're saying right now, and your orders in their queue. */
export function OfficerCard({ officer, cast, latest, thinking, watching, canOrder, canAsk, onWatch, onListen, onOrder, onAsk }: OfficerCardProps) {
  const speaking = !!latest && !latest.done && latest.speaker_id === officer.id;
  const live = !!latest && !latest.done;
  const style = { "--c": officer.color } as CSSProperties;
  return (
    <article
      className={cx("officer", officer.focus && "officer-focus", watching && "officer-watching", officer.status === "busy" && "officer-busy")}
      style={style}
    >
      <header className="officer-head">
        <Avatar name={officer.name} color={officer.color} size={44} speaking={speaking} />
        <div className="officer-name">
          <h3>{officer.first_name}</h3>
          <p>{officer.role}</p>
        </div>
        {officer.focus ? (
          <span className="listening-pill" title="Your headset is on this officer's line">
            <Headphones size={13} /> On
          </span>
        ) : (
          <button type="button" className="icon-btn" onClick={onListen} title={`Listen to ${officer.first_name}`} aria-label={`Listen to ${officer.first_name}`}>
            <Headphones size={16} />
          </button>
        )}
      </header>
      <p className="officer-activity">
        <span className={cx("status-dot", officer.status === "busy" && "status-dot-busy")} />
        {officer.activity}
      </p>
      <button type="button" className={cx("officer-live", live && "officer-live-on")} onClick={onWatch} title="Watch this line on the main stage">
        {latest ? (
          <>
            <b style={{ color: cast[latest.speaker_id]?.color }}>{firstNameOf(cast, latest.speaker_id, latest.speaker_name)}:</b>{" "}
            <TypedText text={latest.text} startedAt={latest.startedAt} durationMs={latest.durationMs} done={latest.done} />
          </>
        ) : (
          <span className="muted">Nothing said yet.</span>
        )}
        {thinking && <span className="officer-thinking">{firstNameOf(cast, thinking)} is thinking…</span>}
      </button>
      {officer.queue.length > 0 && (
        <ul className="officer-queue" aria-label="Queued orders">
          {officer.queue.map((q) => (
            <li key={q.id}>
              <span className="tag">{q.source === "chief" ? "your order" : "next"}</span> {q.label}
            </li>
          ))}
        </ul>
      )}
      <footer className="officer-actions">
        <button type="button" className={cx("btn btn-small", watching && "btn-active")} onClick={onWatch}>
          <Eye size={14} /> {watching ? "Watching" : "Watch"}
        </button>
        <button type="button" className="btn btn-small" onClick={onOrder} disabled={!canOrder}>
          <Send size={14} /> Order
        </button>
        <button type="button" className="btn btn-small" onClick={onAsk} disabled={!canAsk}>
          <MessageCircleQuestion size={14} /> Ask
        </button>
      </footer>
    </article>
  );
}
