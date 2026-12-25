import { useMemo, useState, type CSSProperties } from "react";
import { AlertTriangle, Clock, FileText, Lock, Unlock } from "lucide-react";
import type { ClueView, ContradictionView, VaultView } from "../types";
import { CATEGORY_LABELS, colorOf, cx, firstNameOf, sourceLabel, storyTimeKey, type CastIndex } from "../lib/format";

type Tab = "clues" | "contradictions" | "timeline";

const CATEGORY_COLORS: Record<string, string> = {
  timeline: "#6fb7d6",
  means: "#e0574a",
  opportunity: "#f2a93b",
  motive: "#b98ef0",
  access: "#4fc1b0",
  identity: "#e27d9b",
  alibi: "#c9b458",
  misc: "#9aa3ad",
  statement: "#9aa3ad",
};

const FRESH_MS = 9000;

interface EvidenceBoardProps {
  clues: ClueView[];
  contradictions: ContradictionView[];
  cast: CastIndex;
  fresh: Record<string, number>;
  vault: VaultView | null;
}

function ClueCard({ clue, cast, isFresh }: { clue: ClueView; cast: CastIndex; isFresh: boolean }) {
  const claim = clue.kind === "claim";
  const color = CATEGORY_COLORS[clue.category] ?? "#9aa3ad";
  return (
    <li className={cx("clue", claim && "clue-claim", isFresh && "clue-fresh", clue.status && `clue-${clue.status}`)} style={{ "--k": color } as CSSProperties}>
      <div className="clue-top">
        <span className="clue-cat">{claim ? `${firstNameOf(cast, clue.speaker)}'s statement` : CATEGORY_LABELS[clue.category] ?? clue.category}</span>
        {clue.story_time && <span className="clue-time">{clue.story_time}</span>}
        {clue.status === "broken" && <span className="tag tag-red">broken</span>}
        {clue.status === "contradicted" && <span className="tag tag-amber">contradicted</span>}
      </div>
      <p className="clue-title">{claim ? `“${clue.text}”` : clue.title}</p>
      {!claim && clue.text !== clue.title && <p className="clue-text">{clue.text}</p>}
      <p className="clue-source">
        {sourceLabel(clue, cast)}
        {!clue.with_aryan && <span className="tag" title="A partner has this; Aryan will hear it in their report">not with Aryan yet</span>}
      </p>
    </li>
  );
}

export function EvidenceBoard({ clues, contradictions, cast, fresh, vault }: EvidenceBoardProps) {
  const [tab, setTab] = useState<Tab>("clues");
  const now = Date.now();
  const ordered = useMemo(() => [...clues].sort((a, b) => (a.learned_at < b.learned_at ? 1 : a.learned_at > b.learned_at ? -1 : 0)), [clues]);
  const timeline = useMemo(
    () =>
      clues
        .filter((c) => c.kind !== "claim" && c.story_time)
        .sort((a, b) => storyTimeKey(a.story_time) - storyTimeKey(b.story_time)),
    [clues]
  );
  const isFresh = (id: string) => !!fresh[id] && now - fresh[id] < FRESH_MS;

  return (
    <section className="board" aria-label="Evidence board">
      <div className="tabs" role="tablist">
        <button type="button" role="tab" aria-selected={tab === "clues"} className={cx("tab", tab === "clues" && "tab-on")} onClick={() => setTab("clues")}>
          <FileText size={14} /> Clues <span className="count">{clues.length}</span>
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === "contradictions"}
          className={cx("tab", tab === "contradictions" && "tab-on", contradictions.some((c) => isFresh(c.id)) && "tab-alert")}
          onClick={() => setTab("contradictions")}
        >
          <AlertTriangle size={14} /> Contradictions <span className="count">{contradictions.length}</span>
        </button>
        <button type="button" role="tab" aria-selected={tab === "timeline"} className={cx("tab", tab === "timeline" && "tab-on")} onClick={() => setTab("timeline")}>
          <Clock size={14} /> Timeline <span className="count">{timeline.length}</span>
        </button>
      </div>

      {vault && vault.visible && (
        <p className={cx("vault-note", vault.unlocked && "vault-open")}>
          {vault.unlocked ? <Unlock size={14} /> : <Lock size={14} />} {vault.label}: {vault.unlocked ? "opened" : "locked, the squad is after the code"}
        </p>
      )}

      <div className="board-scroll">
        {tab === "clues" &&
          (ordered.length ? (
            <ul className="clue-list">
              {ordered.map((c) => (
                <ClueCard key={c.id} clue={c} cast={cast} isFresh={isFresh(c.id)} />
              ))}
            </ul>
          ) : (
            <p className="muted">Nothing on the board yet.</p>
          ))}

        {tab === "contradictions" &&
          (contradictions.length ? (
            <ul className="con-list">
              {[...contradictions].reverse().map((c) => (
                <li key={c.id} className={cx("con", isFresh(c.id) && "con-fresh", c.severity === "hard" && "con-hard")}>
                  <p className="con-claim">
                    <b style={{ color: colorOf(cast, c.speaker_id) }}>{firstNameOf(cast, c.speaker_id)}</b> said “{c.claim_text}”
                  </p>
                  {c.refuted_by.length > 0 && (
                    <p className="con-refute">
                      But: {c.refuted_by.map((r) => r.title).join("; ")}
                    </p>
                  )}
                  <p className="con-why">{c.explanation}</p>
                </li>
              ))}
            </ul>
          ) : (
            <p className="muted">No story has cracked yet. Contradictions appear when a statement clashes with what the squad knows.</p>
          ))}

        {tab === "timeline" &&
          (timeline.length ? (
            <ol className="timeline">
              {timeline.map((c) => (
                <li key={c.id} className={cx(isFresh(c.id) && "clue-fresh")}>
                  <span className="timeline-time">{c.story_time}</span>
                  <span className="timeline-text">{c.title}</span>
                </li>
              ))}
            </ol>
          ) : (
            <p className="muted">No times pinned down yet.</p>
          ))}
      </div>
    </section>
  );
}
