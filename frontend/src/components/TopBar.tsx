import { CircleHelp, Headphones, LogOut, Mic, MicOff, PhoneCall, PhoneOff, Volume2, VolumeX, Wifi, WifiOff } from "lucide-react";
import type { Phase, Snapshot } from "../types";
import type { LinkState } from "../state/useSession";
import type { VoiceHandle } from "../voice_sdk/useVoice";
import { cx, formatElapsed, percent } from "../lib/format";

const PHASE_LABELS: Record<Phase, string> = {
  briefing: "Briefing",
  investigation: "Investigating",
  closing: "Last call",
  arrest: "Arrest",
  ended: "Case closed",
};

interface TopBarProps {
  snap: Snapshot;
  elapsed: number;
  link: LinkState;
  voice: VoiceHandle;
  onHelp: () => void;
  onLeave: () => void;
}

export function TopBar({ snap, elapsed, link, voice, onHelp, onLeave }: TopBarProps) {
  const s = snap.session;
  const strength = percent(snap.progress);
  return (
    <header className="topbar">
      <div className="brand" title="Midnight Casefile">
        <span className="brand-mark" aria-hidden="true" />
        <span className="brand-name">Midnight Casefile</span>
      </div>
      <div className="topbar-case">
        <span className="topbar-title">{s.case_title}</span>
        <span className={cx("phase-pill", `phase-${s.phase}`)}>{s.paused && s.phase !== "ended" ? "Paused" : PHASE_LABELS[s.phase]}</span>
        {s.held && !s.paused && s.phase !== "ended" && <span className="phase-pill phase-held">Listening to you</span>}
      </div>
      <div className="topbar-stats">
        <span className="clock" title="Time since you gave the word">
          {formatElapsed(elapsed)}
        </span>
        <span className="strength" title="How much of the key evidence the squad has found">
          <span className="strength-label">Case</span>
          <span className="strength-track">
            <span className="strength-fill" style={{ width: `${strength}%` }} />
          </span>
          <span className="strength-value">{strength}%</span>
        </span>
      </div>
      <div className="topbar-voice">
        {voice.mode === "off" && (
          <>
            <button type="button" className="btn btn-small" onClick={voice.connectSim} disabled={s.phase === "ended"}>
              <Headphones size={14} /> Voices on
            </button>
            {voice.liveAvailable && (
              <button type="button" className="btn btn-small" onClick={() => void voice.connectLive()} disabled={s.phase === "ended"}>
                <PhoneCall size={14} /> Live call
              </button>
            )}
          </>
        )}
        {voice.mode === "connecting" && <span className="muted small">Connecting…</span>}
        {voice.mode === "sim" && (
          <>
            <button
              type="button"
              className="btn btn-small"
              onClick={() => voice.setAudioMuted(!voice.audioMuted)}
              title={voice.audioMuted ? "Unmute the voices" : "Mute the voices (text keeps flowing)"}
            >
              {voice.audioMuted ? <VolumeX size={14} /> : <Volume2 size={14} />} {voice.audioMuted ? "Muted" : "Voices on"}
            </button>
            <button type="button" className="icon-btn" onClick={voice.hangUp} title="Stop listening" aria-label="Stop listening">
              <PhoneOff size={16} />
            </button>
          </>
        )}
        {voice.mode === "live" && (
          <>
            <span className="live-pill">on the line</span>
            <button type="button" className="icon-btn" onClick={voice.toggleMicMuted} title={voice.micMuted ? "Unmute your mic" : "Mute your mic"}>
              {voice.micMuted ? <MicOff size={16} /> : <Mic size={16} />}
            </button>
            <button type="button" className="icon-btn" onClick={voice.hangUp} title="Hang up" aria-label="Hang up">
              <PhoneOff size={16} />
            </button>
          </>
        )}
        {s.call_active && voice.mode === "off" && <span className="live-pill" title="A phone call is connected to this case">phone</span>}
      </div>
      <div className="topbar-tools">
        <span className={cx("link", link === "open" ? "link-ok" : "link-down")} title={link === "open" ? "Live updates connected" : "Reconnecting…"}>
          {link === "open" ? <Wifi size={14} /> : <WifiOff size={14} />}
        </span>
        <button type="button" className="icon-btn" onClick={onHelp} title="How to play" aria-label="How to play">
          <CircleHelp size={18} />
        </button>
        <button type="button" className="icon-btn" onClick={onLeave} title="Back to the lobby" aria-label="Back to the lobby">
          <LogOut size={18} />
        </button>
      </div>
    </header>
  );
}
