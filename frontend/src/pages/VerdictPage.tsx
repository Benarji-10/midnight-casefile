import { useMemo, useState } from "react";
import { Clapperboard, LayoutDashboard, RotateCcw } from "lucide-react";
import type { Outcome, Snapshot } from "../types";
import type { BoardState } from "../state/store";
import { colorOf, cx, percent, type CastIndex } from "../lib/format";
import { Avatar } from "../components/Avatar";
import { DirectorsCut } from "../components/DirectorsCut";

interface VerdictPageProps {
  snap: Snapshot;
  outcome: Outcome;
  state: BoardState;
  cast: CastIndex;
  sid: string;
  token: string;
  onReview: () => void;
  onNewCase: () => void;
}

function headline(o: Outcome): string {
  if (o.outcome === "correct_strong") return `Case closed. ${o.culprit_name} confessed.`;
  if (o.outcome === "correct_weak") return `${o.culprit_name} is in custody, but the case is thin.`;
  return `Aryan arrested ${o.accused_name}. It was ${o.culprit_name}.`;
}

export function VerdictPage({ snap, outcome, state, cast, sid, token, onReview, onNewCase }: VerdictPageProps) {
  const [cutOpen, setCutOpen] = useState(false);
  const guess = outcome.guess;
  const confession = useMemo(
    () =>
      state.scenes
        .filter((s) => s.kind === "arrest")
        .flatMap((s) => s.lines)
        .filter((l) => l.kind === "confession" || l.kind === "denial"),
    [state.scenes]
  );
  const usage = outcome.llm_usage ?? {};

  return (
    <div className="verdict">
      <section className={cx("verdict-hero", `verdict-${outcome.outcome}`)}>
        <p className="kicker">{snap.session.case_title}</p>
        <h1>{headline(outcome)}</h1>
        <div className="verdict-people">
          <figure>
            <Avatar name={outcome.accused_name} color={colorOf(cast, outcome.accused_id)} size={64} />
            <figcaption>Arrested: {outcome.accused_name}</figcaption>
          </figure>
          <figure>
            <Avatar name={outcome.culprit_name} color={colorOf(cast, outcome.culprit_id)} size={64} />
            <figcaption>Culprit: {outcome.culprit_name}</figcaption>
          </figure>
        </div>
      </section>

      <div className="verdict-grid">
        <section className="panel verdict-score">
          <h2 className="panel-title">Your call</h2>
          {guess ? (
            <p className={cx("verdict-call", guess.correct ? "call-right" : "call-wrong")}>
              {guess.correct ? "✓" : "✗"} You called <b>{guess.name}</b>
              {guess.progress !== null && ` with ${percent(guess.progress)}% of the key evidence in`}
              {guess.phase === "investigation" ? ", before the last call." : guess.phase === "closing" ? ", at the last call." : "."}
            </p>
          ) : (
            <p className="verdict-call call-wrong">You never made a call.</p>
          )}
          <div className="score">
            <span className={cx("rank", `rank-${outcome.rank === "-" ? "none" : outcome.rank}`)}>{outcome.rank}</span>
            <span className="score-value">{outcome.score}</span>
            <span className="muted">/ 100</span>
          </div>
          <ul className="score-parts">
            <li>
              Correct call <b>{outcome.score_parts.correct}</b>
            </li>
            <li>
              Called it early <b>{outcome.score_parts.early_bonus}</b>
            </li>
            <li>
              Before the last call <b>{outcome.score_parts.before_closing}</b>
            </li>
          </ul>
        </section>

        <section className="panel">
          <h2 className="panel-title">Aryan's case file</h2>
          <p className="small muted">
            {outcome.established} of {outcome.pillars.length} pillars established; {outcome.required} make a strong case.
          </p>
          <ul className="pillars">
            {outcome.pillars.map((p) => (
              <li key={p.id} className={p.established ? "pillar-yes" : "pillar-no"}>
                {p.established ? "✓" : "✗"} {p.label}
              </li>
            ))}
          </ul>
        </section>

        {confession.length > 0 && (
          <section className="panel verdict-confession">
            <h2 className="panel-title">In the interview room</h2>
            {confession.map((l) => (
              <blockquote key={l.id}>
                <p>“{l.text}”</p>
                <footer>— {l.speaker_name}</footer>
              </blockquote>
            ))}
          </section>
        )}

        <section className="panel verdict-truth">
          <h2 className="panel-title">What really happened</h2>
          <ol className="timeline">
            {outcome.timeline_truth.map((t, i) => (
              <li key={`${t.time}-${i}`}>
                <span className="timeline-time">{t.time}</span>
                <span className="timeline-text">{t.text}</span>
              </li>
            ))}
          </ol>
        </section>
      </div>

      <div className="verdict-actions">
        <button type="button" className="btn" onClick={() => setCutOpen(true)}>
          <Clapperboard size={16} /> Director's cut
        </button>
        <button type="button" className="btn" onClick={onReview}>
          <LayoutDashboard size={16} /> Review the board
        </button>
        <button type="button" className="btn btn-accent" onClick={onNewCase}>
          <RotateCcw size={16} /> New case
        </button>
      </div>
      {usage.calls ? (
        <p className="small muted center">
          {usage.calls} model calls this case ({usage.input ?? 0} in / {usage.output ?? 0} out tokens
          {usage.thoughts ? `, ${usage.thoughts} thinking` : ""}).
        </p>
      ) : null}
      <DirectorsCut open={cutOpen} sid={sid} token={token} cast={cast} onClose={() => setCutOpen(false)} />
    </div>
  );
}
