import { useEffect, useMemo, useState } from "react";
import { api, errorMessage } from "../api";
import type { DirectorsCut as Cut } from "../types";
import { clockTime, colorOf, cx, firstNameOf, SCENE_LABELS, type CastIndex } from "../lib/format";
import { Modal } from "./Modal";

interface DirectorsCutProps {
  open: boolean;
  sid: string;
  token: string;
  cast: CastIndex;
  onClose: () => void;
}

const THREADS = [
  { id: "hero", label: "Aryan" },
  { id: "meera", label: "Meera" },
  { id: "kabir", label: "Kabir" },
  { id: "chief", label: "Your channel" },
];

/** Everything that happened, unedited: every scene, every assignment, and the truth. */
export function DirectorsCut({ open, sid, token, cast, onClose }: DirectorsCutProps) {
  const [cut, setCut] = useState<Cut | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [thread, setThread] = useState("hero");

  useEffect(() => {
    if (!open || cut) return;
    api
      .directorsCut(sid, token)
      .then(setCut)
      .catch((err) => setError(errorMessage(err)));
  }, [open, cut, sid, token]);

  const scenes = useMemo(() => (cut ? cut.scenes.filter((s) => s.thread_id === thread) : []), [cut, thread]);

  return (
    <Modal open={open} kicker="Director's cut" title="The whole night, unedited" onClose={onClose} wide>
      {error && <p className="error">{error}</p>}
      {!cut && !error && <p className="muted">Pulling the tapes…</p>}
      {cut && (
        <div className="cut">
          <section className="cut-truth">
            <p>
              <b>Culprit:</b> {cut.culprit_name}
            </p>
            <ul className="pillars">
              {cut.pillars.map((p) => (
                <li key={p.id} className={cx(p.established ? "pillar-yes" : "pillar-no")}>
                  {p.established ? "✓" : "✗"} {p.label}
                </li>
              ))}
            </ul>
          </section>
          <div className="tabs" role="tablist">
            {THREADS.map((t) => (
              <button
                key={t.id}
                type="button"
                role="tab"
                aria-selected={thread === t.id}
                className={cx("tab", thread === t.id && "tab-on")}
                onClick={() => setThread(t.id)}
              >
                {t.label} <span className="count">{cut.scenes.filter((s) => s.thread_id === t.id).length}</span>
              </button>
            ))}
          </div>
          <div className="cut-scenes">
            {scenes.map((scene) => (
              <details key={scene.id} className="cut-scene" open={scenes.length <= 3}>
                <summary>
                  <span className="scene-kind">{SCENE_LABELS[scene.kind] ?? scene.kind}</span> {scene.title}
                  <span className="muted small"> · {clockTime(scene.started_at)}</span>
                </summary>
                <ol>
                  {scene.lines.map((l) => (
                    <li key={l.id}>
                      <b style={{ color: colorOf(cast, l.speaker_id) }}>{firstNameOf(cast, l.speaker_id, l.speaker_name)}:</b> {l.text}
                      {l.duration_s === null && <span className="tag">never aired</span>}
                    </li>
                  ))}
                </ol>
              </details>
            ))}
            {!scenes.length && <p className="muted">Nothing on this line.</p>}
          </div>
          <section>
            <h3>Assignments</h3>
            <ul className="cut-tasks">
              {cut.tasks.map((t) => (
                <li key={t.id}>
                  <b style={{ color: colorOf(cast, t.officer_id) }}>{firstNameOf(cast, t.officer_id)}</b>{" "}
                  <span className="tag">{t.source === "chief" ? "your order" : "own lead"}</span> {t.instruction ?? t.type}{" "}
                  <span className="muted small">({t.status})</span>
                </li>
              ))}
            </ul>
          </section>
          {Object.keys(cut.llm_usage).length > 0 && (
            <p className="small muted">
              Model usage this case: {cut.llm_usage.calls ?? 0} calls, {cut.llm_usage.input ?? 0} input tokens, {cut.llm_usage.output ?? 0}{" "}
              output tokens{cut.llm_usage.thoughts ? `, ${cut.llm_usage.thoughts} thinking tokens` : ""}.
            </p>
          )}
        </div>
      )}
    </Modal>
  );
}
