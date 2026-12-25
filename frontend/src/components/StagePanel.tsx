import { useEffect, useState, type CSSProperties } from "react";
import { ChevronDown, ChevronRight, Headphones, MessageSquareText, Radio } from "lucide-react";
import type { ClueView, OfficerId } from "../types";
import type { LiveLine, LiveScene } from "../state/store";
import { useStickToBottom } from "../state/useStickToBottom";
import { clockTime, colorOf, cx, firstNameOf, humanize, nameOf, SCENE_LABELS, type CastIndex } from "../lib/format";
import { Avatar } from "./Avatar";
import { CharacterVisual } from "./CharacterVisual";
import { LineText } from "./LineText";

const OFFICERS = new Set(["hero", "meera", "kabir"]);
const VISIBLE_SCENES = 8;

const SCENE_BACKDROPS: Record<string, string> = {
  interrogation: "/assets/intro_liaison.jpg",
  consult: "/assets/intro_vault.jpg",
  radio: "/assets/intro_elevation.jpg",
  plan: "/assets/intro_elevation.jpg",
  report: "/assets/intro_smoke.jpg",
  arrest: "/assets/poster.jpg",
  vault: "/assets/intro_vault.jpg",
};

const KIND_BADGES: Record<string, string> = {
  whisper: "radio to Aryan",
  aside: "to you",
  report: "report",
  confession: "confession",
  accusation: "accusation",
  denial: "denial",
};

export function LineRow({ line, cast, clues, voiceOn = false }: { line: LiveLine; cast: CastIndex; clues: Record<string, ClueView>; voiceOn?: boolean }) {
  const color = colorOf(cast, line.speaker_id);
  const name = nameOf(cast, line.speaker_id, line.speaker_name);
  if (line.kind === "narration") {
    return (
      <div className="line line-narration">
        <LineText line={line} />
      </div>
    );
  }
  const ours = OFFICERS.has(line.speaker_id);
  const badge = KIND_BADGES[line.kind];
  const refs = line.refs.filter((r) => clues[r]);
  const style = { "--c": color } as CSSProperties;
  return (
    <div className={cx("line", ours ? "line-ours" : "line-them", `line-${line.kind}`, !line.done && "line-live")} style={style}>
      <Avatar name={name} color={color} size={30} speaking={!line.done} />
      <div className="line-body">
        <div className="line-meta">
          <b style={{ color }}>{firstNameOf(cast, line.speaker_id, line.speaker_name)}</b>
          {badge && <span className="tag">{badge}</span>}
          {line.tactic && line.tactic !== "neutral" && ours && <span className="tag tag-tactic">{humanize(line.tactic)}</span>}
          {line.emotion && !ours && <span className="tag tag-emotion">{line.emotion}</span>}
          {!line.done && line.audible && voiceOn && <Headphones size={12} className="line-audible" aria-label="on your headset" />}
        </div>
        <p className="line-text">
          <LineText line={line} />
        </p>
        {line.done && refs.length > 0 && (
          <div className="line-refs">
            {refs.map((r) => (
              <span key={r} className={cx("ref-chip", clues[r].kind === "claim" && "ref-claim")} title={clues[r].text}>
                {clues[r].kind === "claim" ? "statement" : "clue"}: {clues[r].title}
              </span>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

export function ThinkingRow({ speaker, cast }: { speaker: string; cast: CastIndex }) {
  return (
    <div className="line line-thinking">
      <Avatar name={nameOf(cast, speaker)} color={colorOf(cast, speaker)} size={30} dim />
      <span className="thinking-bubble" aria-label={`${firstNameOf(cast, speaker)} is thinking`}>
        <i />
        <i />
        <i />
      </span>
    </div>
  );
}

/**
 * Animated dual-character (or squad) conversation image card with movie-style subtitles.
 * Both participants in a conversation appear together inside the animated scene frame;
 * the active speaker illuminates and pulses while subtitles type in sync with voice.
 */
function AnimatedSceneFrame({
  scene,
  cast,
  clues,
  thinking,
  voiceOn,
}: {
  scene: LiveScene;
  cast: CastIndex;
  clues: Record<string, ClueView>;
  thinking: string | null;
  voiceOn: boolean;
}) {
  const live = scene.status === "active";
  const latest = scene.lines.length ? scene.lines[scene.lines.length - 1] : null;
  const activeSpeaker = latest?.speaker_id ?? null;
  const backdrop = SCENE_BACKDROPS[scene.kind] ?? "/assets/intro_liaison.jpg";

  // Show both conversants (up to 4 for the arrest confrontation).
  const shownParticipants = scene.participants.filter((p) => p !== "control" && p !== "chief").slice(0, 4);
  if (shownParticipants.length === 0 && activeSpeaker) shownParticipants.push(activeSpeaker);

  const refs = latest ? latest.refs.filter((r) => clues[r]) : [];
  const badge = latest ? KIND_BADGES[latest.kind] : undefined;
  const speakerColor = latest ? colorOf(cast, latest.speaker_id) : "var(--gold)";

  return (
    <div className={cx("conv-stage", live && "conv-stage-live", `conv-kind-${scene.kind}`, shownParticipants.length >= 3 && "conv-multi")}>
      <img src={backdrop} alt="" className="conv-backdrop" aria-hidden="true" draggable={false} />
      <div className="conv-vignette" />
      <div className="conv-scanline" />

      <div className="conv-top-bar">
        <span className="conv-kind-pill">{SCENE_LABELS[scene.kind] ?? scene.kind}</span>
        <span className="conv-title-text">{scene.title || scene.participant_names.join(" & ")}</span>
        {live ? (
          <span className="live-pill">live</span>
        ) : (
          <span className="scene-time">{clockTime(scene.ended_at ?? scene.started_at)}</span>
        )}
      </div>

      {/* Both characters visibly present inside the animated scene */}
      <div className="conv-actors" style={{ "--actors": Math.max(1, shownParticipants.length) } as CSSProperties}>
        {shownParticipants.map((pid, idx) => {
          const isSpeaking = activeSpeaker === pid && (!latest || !latest.done || !live);
          const isLatest = activeSpeaker === pid;
          const isThinking = live && thinking === pid;
          const pColor = colorOf(cast, pid);
          const pName = nameOf(cast, pid);
          return (
            <div
              key={pid}
              className={cx(
                "conv-actor",
                idx === 0 ? "conv-actor-left" : "conv-actor-right",
                isLatest && "conv-actor-active",
                isSpeaking && live && !latest?.done && "conv-actor-talking",
                activeSpeaker && !isLatest && "conv-actor-listen"
              )}
              style={{ "--ac": pColor } as CSSProperties}
            >
              <CharacterVisual id={pid} name={pName} color={pColor} speaking={isSpeaking && live && !latest?.done} />
              <div className="conv-actor-label">
                <span className="conv-actor-dot" />
                <span>{firstNameOf(cast, pid)}</span>
                {isThinking && <span className="conv-actor-think">…</span>}
                {isLatest && live && !latest?.done && (
                  <span className="conv-eq" aria-hidden="true">
                    <i />
                    <i />
                    <i />
                  </span>
                )}
              </div>
            </div>
          );
        })}
      </div>

      {/* Cinematic movie-style subtitle bar */}
      <div className="conv-subtitle-box" style={{ "--sc": speakerColor } as CSSProperties}>
        {latest ? (
          <>
            <div className="conv-sub-meta">
              <span className="conv-sub-speaker" style={{ color: speakerColor }}>
                {latest.kind === "narration" ? "Control" : firstNameOf(cast, latest.speaker_id, latest.speaker_name)}
              </span>
              {badge && <span className="tag">{badge}</span>}
              {latest.tactic && latest.tactic !== "neutral" && OFFICERS.has(latest.speaker_id) && (
                <span className="tag tag-tactic">{humanize(latest.tactic)}</span>
              )}
              {latest.emotion && !OFFICERS.has(latest.speaker_id) && (
                <span className="tag tag-emotion">{latest.emotion}</span>
              )}
              {!latest.done && latest.audible && voiceOn && <Headphones size={12} className="line-audible" />}
            </div>
            <p className="conv-sub-text">
              <LineText line={latest} />
            </p>
            {latest.done && refs.length > 0 && (
              <div className="conv-sub-refs">
                {refs.map((r) => (
                  <span key={r} className={cx("ref-chip", clues[r].kind === "claim" && "ref-claim")} title={clues[r].text}>
                    {clues[r].kind === "claim" ? "statement" : "clue"}: {clues[r].title}
                  </span>
                ))}
              </div>
            )}
          </>
        ) : live && thinking ? (
          <p className="conv-sub-text muted">{firstNameOf(cast, thinking)} is preparing to speak…</p>
        ) : (
          <p className="conv-sub-text muted">Scene opening…</p>
        )}
      </div>
    </div>
  );
}

function SceneCard({
  scene,
  cast,
  clues,
  thinking,
  openByDefault,
  voiceOn,
}: {
  scene: LiveScene;
  cast: CastIndex;
  clues: Record<string, ClueView>;
  thinking: string | null;
  openByDefault: boolean;
  voiceOn: boolean;
}) {
  const live = scene.status === "active";
  const [showLog, setShowLog] = useState(false);
  useEffect(() => {
    if (!openByDefault && !live) setShowLog(false);
  }, [openByDefault, live]);
  const others = scene.participants.filter((p) => !OFFICERS.has(p) && p !== "control");
  const accent = colorOf(cast, others[0] ?? scene.thread_id);

  return (
    <article className={cx("scene scene-animated", live && "scene-live", `scene-${scene.kind}`)} style={{ "--c": accent } as CSSProperties}>
      <AnimatedSceneFrame scene={scene} cast={cast} clues={clues} thinking={thinking} voiceOn={voiceOn} />

      <div className="scene-foot-bar">
        <button type="button" className="scene-log-toggle" onClick={() => setShowLog((v) => !v)} aria-expanded={showLog}>
          {showLog ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
          <MessageSquareText size={13} />
          <span>{showLog ? "Hide transcript" : `Full transcript (${scene.lines.length} lines)`}</span>
        </button>
        {!live && scene.summary && <span className="scene-foot-summary">Turned up: {scene.summary}</span>}
      </div>

      {showLog && (
        <div className="scene-lines">
          {scene.lines.map((l) => (
            <LineRow key={l.id} line={l} cast={cast} clues={clues} voiceOn={voiceOn} />
          ))}
          {live && thinking && <ThinkingRow speaker={thinking} cast={cast} />}
        </div>
      )}
    </article>
  );
}

interface StagePanelProps {
  thread: OfficerId;
  scenes: LiveScene[];
  cast: CastIndex;
  clues: Record<string, ClueView>;
  thinking: string | null;
  focus: OfficerId;
  phase: string;
  voiceOn: boolean;
  onListen: (officer: OfficerId) => void;
}

export function StagePanel({ thread, scenes, cast, clues, thinking, focus, phase, voiceOn, onListen }: StagePanelProps) {
  const [showAll, setShowAll] = useState(false);
  const scrollRef = useStickToBottom<HTMLDivElement>(thread);
  useEffect(() => setShowAll(false), [thread]);
  const hidden = showAll ? 0 : Math.max(0, scenes.length - VISIBLE_SCENES);
  const visible = scenes.slice(hidden);
  const lastClosed = [...visible].reverse().find((s) => s.status !== "active")?.id;
  const listening = focus === thread;
  const name = firstNameOf(cast, thread);
  const hasActive = scenes.some((s) => s.status === "active");

  return (
    <section className="stage" aria-label={`${name}'s investigation`}>
      <header className="stage-head">
        <div className="stage-title">
          <Avatar name={nameOf(cast, thread)} color={colorOf(cast, thread)} size={28} />
          <div>
            <h2>{name}'s line</h2>
            <p>
              {listening
                ? voiceOn
                  ? "You're listening to this line."
                  : "Your headset is on this line. Turn voices on to hear it."
                : "You're watching. Voices here stay off your headset."}
            </p>
          </div>
        </div>
        {listening ? (
          <span className="listening-pill">
            <Headphones size={14} /> Listening
          </span>
        ) : (
          <button type="button" className="btn btn-small" onClick={() => onListen(thread)} disabled={phase === "ended"}>
            <Headphones size={14} /> Listen to {name}
          </button>
        )}
      </header>
      <div className="stage-scroll" ref={scrollRef}>
        {hidden > 0 && (
          <button type="button" className="btn btn-ghost btn-block" onClick={() => setShowAll(true)}>
            Show {hidden} earlier scene{hidden === 1 ? "" : "s"}
          </button>
        )}
        {visible.length === 0 && (
          <div className="stage-empty">
            <Radio size={28} />
            <p>{phase === "briefing" ? "The squad is waiting for your word." : `${name} is between leads.`}</p>
          </div>
        )}
        {visible.map((scene) => (
          <SceneCard
            key={scene.id}
            scene={scene}
            cast={cast}
            clues={clues}
            thinking={scene.status === "active" ? thinking : null}
            openByDefault={scene.status === "active" || scene.id === lastClosed}
            voiceOn={voiceOn}
          />
        ))}
        {!hasActive && thinking && <ThinkingRow speaker={thinking} cast={cast} />}
      </div>
    </section>
  );
}
