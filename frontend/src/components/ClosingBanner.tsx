import { Crosshair, Gavel, PauseCircle } from "lucide-react";
import type { GuessView, OfficerView, Phase, SuspectView } from "../types";
import { cx } from "../lib/format";

interface ClosingBannerProps {
  phase: Phase;
  address: string;
  reason: string | null;
  secondsLeft: number | null;
  paused: boolean;
  guess: GuessView | null;
  suspects: SuspectView[];
  officers: OfficerView[];
  onProceed: () => void;
  onGuess: (suspectId: string) => void;
}

const REASONS: Record<string, string> = {
  ready: "Aryan says the squad has enough to make an arrest.",
  ordered: "On your order, the squad is wrapping up.",
  time: "The clock has run out on this investigation.",
  exhausted: "The squad has run out of leads.",
};

/** The last call: lock in your suspect before Aryan walks into the interview room. */
export function ClosingBanner({ phase, address, reason, secondsLeft, paused, guess, suspects, officers, onProceed, onGuess }: ClosingBannerProps) {
  if (phase === "arrest") {
    return (
      <div className="closing closing-arrest" role="status">
        <Gavel size={20} />
        <div>
          <p className="closing-title">The arrest is under way</p>
          <p className="muted small">Aryan, Meera and Kabir are in the interview room. Listen in.</p>
        </div>
      </div>
    );
  }
  if (phase !== "closing") return null;
  const seconds = secondsLeft === null ? null : Math.ceil(secondsLeft);
  return (
    <div className={cx("closing", seconds !== null && seconds <= 10 && !paused && "closing-urgent")} role="alert">
      <div className="closing-clock" aria-label={seconds === null ? "Waiting for Aryan" : `${seconds} seconds left`}>
        {paused ? <PauseCircle size={26} /> : seconds === null ? "…" : seconds}
      </div>
      <div className="closing-main">
        <p className="closing-title">Last call, {address}</p>
        <p className="small">{REASONS[reason ?? ""] ?? "The squad is wrapping up."} Lock in your call before the arrest.</p>
        <div className="closing-picks">
          {[...suspects, ...officers].map((s) => (
            <button
              key={s.id}
              type="button"
              className={cx("btn btn-small", guess?.suspect_id === s.id && "btn-active")}
              onClick={() => onGuess(s.id)}
              aria-pressed={guess?.suspect_id === s.id}
            >
              <Crosshair size={13} /> {s.first_name}
            </button>
          ))}
        </div>
        <p className="small">{guess ? `Your call: ${guess.name}.` : "You haven't made a call yet."}</p>
      </div>
      <button type="button" className="btn btn-danger" onClick={onProceed}>
        <Gavel size={16} /> Go ahead
      </button>
    </div>
  );
}
