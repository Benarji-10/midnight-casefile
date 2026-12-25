import type { CSSProperties } from "react";
import { Crosshair, Send } from "lucide-react";
import type { SuspectView } from "../types";
import { cx, firstNameOf, type CastIndex } from "../lib/format";
import { CharacterVisual } from "./CharacterVisual";
import { Meter } from "./Meter";

interface SuspectCardProps {
  suspect: SuspectView;
  cast: CastIndex;
  speaking: boolean;
  canGuess: boolean;
  canOrder: boolean;
  onGuess: () => void;
  onOrder: () => void;
}

/** A suspect as the squad sees them: last observed stress and trust, whether their story holds, and your call. */
export function SuspectCard({ suspect, cast, speaking, canGuess, canOrder, onGuess, onOrder }: SuspectCardProps) {
  const style = { "--c": suspect.color } as CSSProperties;
  return (
    <article
      className={cx("suspect", suspect.guessed && "suspect-guessed", suspect.broken && "suspect-broken", speaking && "suspect-speaking")}
      style={style}
      title={suspect.public}
    >
      {suspect.guessed && <span className="ribbon">Your call</span>}
      <header className="suspect-head">
        <div className={cx("suspect-portrait-wrap", speaking && "suspect-portrait-talk")}>
          <CharacterVisual id={suspect.id} name={suspect.name} color={suspect.color} speaking={speaking} />
        </div>
        <div className="suspect-name">
          <h3>{suspect.name}</h3>
          <p>{suspect.role}</p>
        </div>
        {suspect.dtmf && (
          <kbd title={`On the phone, press * then ${suspect.dtmf} to make ${suspect.first_name} your call`}>{suspect.dtmf}</kbd>
        )}
      </header>
      {suspect.stress !== null && suspect.trust !== null && (
        <div className="meters">
          <Meter label="Stress" value={suspect.stress} tone="stress" />
          <Meter label="Trust" value={suspect.trust} tone="trust" />
        </div>
      )}
      <div className="chips">
        {suspect.with_officer ? (
          <span className="chip chip-live">With {firstNameOf(cast, suspect.with_officer)} now</span>
        ) : suspect.questioned > 0 ? (
          <span className="chip">Questioned {suspect.questioned}×</span>
        ) : (
          <span className="chip chip-dim">Not questioned yet</span>
        )}
        {suspect.broken ? (
          <span className="chip chip-red">Story broken</span>
        ) : suspect.contradicted ? (
          <span className="chip chip-amber">Story contradicted</span>
        ) : null}
      </div>
      <footer className="suspect-actions">
        {suspect.guessed ? (
          <span className="your-call">
            <Crosshair size={14} /> Your call
          </span>
        ) : (
          <button type="button" className="btn btn-small btn-accent" onClick={onGuess} disabled={!canGuess}>
            <Crosshair size={14} /> Make my call
          </button>
        )}
        <button
          type="button"
          className="icon-btn"
          onClick={onOrder}
          disabled={!canOrder}
          title={`Send someone to question ${suspect.first_name}`}
          aria-label={`Send someone to question ${suspect.first_name}`}
        >
          <Send size={15} />
        </button>
      </footer>
    </article>
  );
}
