import type { CSSProperties } from "react";
import { Crosshair, Eye, Headphones, MessageCircleQuestion, Send } from "lucide-react";
import type { OfficerId, OfficerView } from "../types";
import type { LiveLine } from "../state/store";
import { cx, firstNameOf, type CastIndex } from "../lib/format";
import { LineText } from "./LineText";

const OFFICER_PORTRAITS: Record<OfficerId, string> = {
  hero: "/assets/aryan.jpg",
  meera: "/assets/meera.jpg",
  kabir: "/assets/kabir.jpg",
};

interface OfficerCardProps {
  officer: OfficerView;
  cast: CastIndex;
  latest: LiveLine | null;
  thinking: string | null;
  watching: boolean;
  canOrder: boolean;
  canAsk: boolean;
  canGuess: boolean;
  onWatch: () => void;
  onListen: () => void;
  onOrder: () => void;
  onAsk: () => void;
  onGuess: () => void;
}

/** Animated character poster card for each of the 3 controllable squad officers. */
export function OfficerCard({
  officer,
  cast,
  latest,
  thinking,
  watching,
  canOrder,
  canAsk,
  canGuess,
  onWatch,
  onListen,
  onOrder,
  onAsk,
  onGuess,
}: OfficerCardProps) {
  const speaking = !!latest && !latest.done && latest.speaker_id === officer.id;
  const live = !!latest && !latest.done;
  const style = { "--c": officer.color } as CSSProperties;
  const portrait = OFFICER_PORTRAITS[officer.id];

  return (
    <article
      className={cx(
        "officer officer-poster",
        officer.focus && "officer-focus",
        watching && "officer-watching",
        officer.status === "busy" && "officer-busy",
        speaking && "officer-speaking",
        officer.guessed && "officer-guessed"
      )}
      style={style}
    >
      <div className="officer-banner">
        {portrait && <img src={portrait} alt={officer.name} className={cx("officer-portrait-img", speaking && "officer-portrait-talk")} />}
        <div className="officer-banner-shade" />
        <div className="officer-banner-scan" />
        {officer.guessed && <span className="ribbon">Your call</span>}
        <div className="officer-banner-top">
          <span className="officer-key-pill">
            <span className={cx("status-dot", officer.status === "busy" && "status-dot-busy")} />
            Key {officer.dtmf}
          </span>
          {officer.focus ? (
            <span className="listening-pill" title="Your headset is on this officer's line">
              <Headphones size={12} /> Listening
            </span>
          ) : (
            <button
              type="button"
              className="icon-btn officer-listen-btn"
              onClick={onListen}
              title={`Listen to ${officer.first_name}`}
              aria-label={`Listen to ${officer.first_name}`}
            >
              <Headphones size={14} />
            </button>
          )}
        </div>
        <div className="officer-banner-info">
          <h3>{officer.name}</h3>
          <p>{officer.role}</p>
        </div>
      </div>

      <div className="officer-body">
        <p className="officer-activity">
          <span className={cx("status-dot", officer.status === "busy" && "status-dot-busy")} />
          {officer.activity}
        </p>
        <button type="button" className={cx("officer-live", live && "officer-live-on")} onClick={onWatch} title="Watch this line on the main stage">
          {latest ? (
            <>
              <b style={{ color: cast[latest.speaker_id]?.color }}>{firstNameOf(cast, latest.speaker_id, latest.speaker_name)}:</b>{" "}
              <LineText line={latest} />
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
            <Eye size={13} /> {watching ? "Watching" : "Watch"}
          </button>
          <button type="button" className="btn btn-small" onClick={onOrder} disabled={!canOrder}>
            <Send size={13} /> Order
          </button>
          <button type="button" className="btn btn-small" onClick={onAsk} disabled={!canAsk}>
            <MessageCircleQuestion size={13} /> Ask
          </button>
          <button type="button" className={cx("btn btn-small", officer.guessed && "btn-active")} onClick={onGuess} disabled={!canGuess} title={`Accuse ${officer.first_name}`}>
            <Crosshair size={13} /> Call
          </button>
        </footer>
      </div>
    </article>
  );
}
