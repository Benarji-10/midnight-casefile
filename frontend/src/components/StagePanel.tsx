import { useCallback, useEffect, useRef, useState, type CSSProperties } from "react";
import { ChevronDown, ChevronRight, Headphones, MessageSquareText, Radio, Square, Volume2 } from "lucide-react";
import type { ClueView, OfficerId } from "../types";
import type { LiveLine, LiveScene } from "../state/store";
import { useStickToBottom } from "../state/useStickToBottom";
import { clockTimeWithSeconds, colorOf, cx, firstNameOf, humanize, nameOf, SCENE_LABELS, sceneTimeRange, type CastIndex } from "../lib/format";
import { castUtterance, speechSupported } from "../voice_sdk/simVoices";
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

function speakOneLine(line: LiveLine, cast: CastIndex, onEnd?: () => void): SpeechSynthesisUtterance | null {
  if (!speechSupported() || !line.text.trim()) {
    onEnd?.();
    return null;
  }
  const u = new SpeechSynthesisUtterance(line.text);
  const voice = cast[line.speaker_id]?.voice ?? { gender: "male" as const, lang: "en-IN", pitch: 1, rate: 1 };
  castUtterance(u, line.speaker_id, voice);
  u.onend = () => onEnd?.();
  u.onerror = () => onEnd?.();
  window.speechSynthesis.speak(u);
  return u;
}

export function LineRow({
  line,
  cast,
  clues,
  voiceOn = false,
  onSpeak,
}: {
  line: LiveLine;
  cast: CastIndex;
  clues: Record<string, ClueView>;
  voiceOn?: boolean;
  onSpeak?: () => void;
}) {
  const color = colorOf(cast, line.speaker_id);
  const name = nameOf(cast, line.speaker_id, line.speaker_name);
  const stamp = clockTimeWithSeconds(line.created_at);
  if (line.kind === "narration") {
    return (
      <div className="line line-narration">
        <LineText line={line} />
        {stamp && <span className="line-time">{stamp}</span>}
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
          {stamp && <span className="line-time">{stamp}</span>}
          {onSpeak && (
            <button type="button" className="line-speak-btn" onClick={onSpeak} title="Play this line's voice" aria-label={`Play ${name}'s line`}>
              <Volume2 size={12} />
            </button>
          )}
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
 * Full-width animated dual-character (or squad) conversation image card with movie-style subtitles,
 * accurate start–end/per-line timestamps, and click-to-play voice replay for any scene.
 */
function AnimatedSceneFrame({
  scene,
  cast,
  clues,
  thinking,
  voiceOn,
  playingIdx,
  onTogglePlay,
  onEnsureFocus,
}: {
  scene: LiveScene;
  cast: CastIndex;
  clues: Record<string, ClueView>;
  thinking: string | null;
  voiceOn: boolean;
  playingIdx: number | null;
  onTogglePlay: () => void;
  onEnsureFocus: () => void;
}) {
  const live = scene.status === "active";
  const shownLine =
    playingIdx !== null && scene.lines[playingIdx]
      ? scene.lines[playingIdx]
      : scene.lines.length
      ? scene.lines[scene.lines.length - 1]
      : null;
  const activeSpeaker = shownLine?.speaker_id ?? null;
  const backdrop = SCENE_BACKDROPS[scene.kind] ?? "/assets/intro_liaison.jpg";

  // Show both conversants (up to 4 for the arrest confrontation).
  const shownParticipants = scene.participants.filter((p) => p !== "control" && p !== "chief").slice(0, 4);
  if (shownParticipants.length === 0 && activeSpeaker) shownParticipants.push(activeSpeaker);

  const refs = shownLine ? shownLine.refs.filter((r) => clues[r]) : [];
  const badge = shownLine ? KIND_BADGES[shownLine.kind] : undefined;
  const speakerColor = shownLine ? colorOf(cast, shownLine.speaker_id) : "var(--gold)";
  const rangeText = sceneTimeRange(scene.started_at, scene.ended_at, live);
  const lineStamp = shownLine ? clockTimeWithSeconds(shownLine.created_at) : "";
  const isReplaying = playingIdx !== null;
  const speakerPulse = isReplaying || (live && !!shownLine && !shownLine.done);

  return (
    <div
      className={cx("conv-stage", live && "conv-stage-live", `conv-kind-${scene.kind}`, shownParticipants.length >= 3 && "conv-multi")}
      onClick={onEnsureFocus}
      role="group"
      aria-label={scene.title || scene.participant_names.join(" & ")}
    >
      <img src={backdrop} alt="" className="conv-backdrop" aria-hidden="true" draggable={false} />
      <div className="conv-vignette" />
      <div className="conv-scanline" />

      <div className="conv-top-bar">
        <span className="conv-kind-pill">{SCENE_LABELS[scene.kind] ?? scene.kind}</span>
        <span className="conv-title-text">{scene.title || scene.participant_names.join(" & ")}</span>
        <div className="conv-top-right">
          {scene.lines.length > 0 && (
            <button
              type="button"
              className={cx("conv-play-btn", isReplaying && "conv-play-on")}
              onClick={(e) => {
                e.stopPropagation();
                onEnsureFocus();
                onTogglePlay();
              }}
              title={isReplaying ? "Stop voice replay" : "Listen to this conversation with character voices"}
            >
              {isReplaying ? <Square size={11} /> : <Volume2 size={12} />}
              {isReplaying ? "Stop" : "Play voice"}
            </button>
          )}
          {live && <span className="live-pill">live</span>}
          {rangeText && <span className="conv-time-pill">{rangeText}</span>}
        </div>
      </div>

      {/* Both characters visibly present inside the animated scene */}
      <div className="conv-actors" style={{ "--actors": Math.max(1, shownParticipants.length) } as CSSProperties}>
        {shownParticipants.map((pid, idx) => {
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
                isLatest && speakerPulse && "conv-actor-talking",
                activeSpeaker && !isLatest && "conv-actor-listen"
              )}
              style={{ "--ac": pColor } as CSSProperties}
            >
              <CharacterVisual id={pid} name={pName} color={pColor} speaking={isLatest && speakerPulse} />
              <div className="conv-actor-label">
                <span className="conv-actor-dot" />
                <span>{firstNameOf(cast, pid)}</span>
                {isThinking && <span className="conv-actor-think">…</span>}
                {isLatest && speakerPulse && (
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
        {shownLine ? (
          <>
            <div className="conv-sub-meta">
              <span className="conv-sub-speaker" style={{ color: speakerColor }}>
                {shownLine.kind === "narration" ? "Control" : firstNameOf(cast, shownLine.speaker_id, shownLine.speaker_name)}
              </span>
              {badge && <span className="tag">{badge}</span>}
              {shownLine.tactic && shownLine.tactic !== "neutral" && OFFICERS.has(shownLine.speaker_id) && (
                <span className="tag tag-tactic">{humanize(shownLine.tactic)}</span>
              )}
              {shownLine.emotion && !OFFICERS.has(shownLine.speaker_id) && (
                <span className="tag tag-emotion">{shownLine.emotion}</span>
              )}
              {isReplaying && (
                <span className="tag tag-replaying">
                  {playingIdx! + 1} / {scene.lines.length}
                </span>
              )}
              {!isReplaying && !shownLine.done && shownLine.audible && voiceOn && <Headphones size={12} className="line-audible" />}
              {lineStamp && <span className="conv-sub-time">{lineStamp}</span>}
            </div>
            <p className="conv-sub-text">
              {isReplaying ? shownLine.text : <LineText line={shownLine} />}
            </p>
            {shownLine.done && refs.length > 0 && (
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
  voiceOn,
  listening,
  onEnsureFocus,
}: {
  scene: LiveScene;
  cast: CastIndex;
  clues: Record<string, ClueView>;
  thinking: string | null;
  voiceOn: boolean;
  listening: boolean;
  onEnsureFocus: () => void;
}) {
  const live = scene.status === "active";
  const [showLog, setShowLog] = useState(false);
  const [playingIdx, setPlayingIdx] = useState<number | null>(null);
  const runToken = useRef(0);
  const others = scene.participants.filter((p) => !OFFICERS.has(p) && p !== "control");
  const accent = colorOf(cast, others[0] ?? scene.thread_id);

  const stopReplay = useCallback(() => {
    runToken.current += 1;
    setPlayingIdx(null);
    if (speechSupported()) window.speechSynthesis.cancel();
  }, []);

  useEffect(() => () => stopReplay(), [stopReplay]);

  const startReplay = useCallback(
    (fromIndex = 0) => {
      if (!scene.lines.length) return;
      stopReplay();
      const token = runToken.current;
      const playNext = (i: number) => {
        if (runToken.current !== token || i >= scene.lines.length) {
          if (runToken.current === token) setPlayingIdx(null);
          return;
        }
        setPlayingIdx(i);
        speakOneLine(scene.lines[i], cast, () => {
          if (runToken.current === token) window.setTimeout(() => playNext(i + 1), 220);
        });
      };
      playNext(fromIndex);
    },
    [scene.lines, cast, stopReplay]
  );

  const togglePlay = useCallback(() => {
    if (playingIdx !== null) stopReplay();
    else startReplay(0);
  }, [playingIdx, stopReplay, startReplay]);

  return (
    <article className={cx("scene scene-animated", live && "scene-live", `scene-${scene.kind}`)} style={{ "--c": accent } as CSSProperties}>
      <AnimatedSceneFrame
        scene={scene}
        cast={cast}
        clues={clues}
        thinking={thinking}
        voiceOn={voiceOn && listening}
        playingIdx={playingIdx}
        onTogglePlay={togglePlay}
        onEnsureFocus={onEnsureFocus}
      />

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
          {scene.lines.map((l, idx) => (
            <LineRow
              key={l.id}
              line={l}
              cast={cast}
              clues={clues}
              voiceOn={voiceOn && listening}
              onSpeak={() => startReplay(idx)}
            />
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
                  ? "You're listening live to this officer's conversations."
                  : "Your headset is on this line. Turn voices on or press Play voice on any card."
                : "Watching silently — click Listen or Play voice on any card to hear it."}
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
            voiceOn={voiceOn}
            listening={listening}
            onEnsureFocus={() => {
              if (!listening && phase !== "ended") onListen(thread);
            }}
          />
        ))}
        {!hasActive && thinking && <ThinkingRow speaker={thinking} cast={cast} />}
      </div>
    </section>
  );
}
