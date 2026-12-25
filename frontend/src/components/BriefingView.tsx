import { useState, type CSSProperties, type FormEvent } from "react";
import { Headphones, Mic, MicOff, PhoneCall, PhoneOutgoing, Play, Sparkles } from "lucide-react";
import type { Snapshot } from "../types";
import type { MicHandle, VoiceMode } from "../voice_sdk/useVoice";
import { cx, type CastIndex } from "../lib/format";
import { CharacterVisual } from "./CharacterVisual";

const SETTING_LABELS: Record<string, string> = {
  location: "Where",
  night_of: "When",
  crime_time: "Time of the crime",
  stolen_item: "What was taken",
  crime: "The crime",
};

interface BriefingViewProps {
  snap: Snapshot;
  cast: CastIndex;
  voiceMode: VoiceMode;
  liveAvailable: boolean;
  twilioConfigured: boolean;
  phoneNumber: string;
  mic: MicHandle;
  onListen: () => void;
  onLive: () => void;
  onCallMe: (toNumber: string) => Promise<void>;
  onStart: (text: string) => void;
}

/** The case file Aryan brings you, and the order that sets the squad loose. */
export function BriefingView({
  snap,
  cast,
  voiceMode,
  liveAvailable,
  twilioConfigured,
  phoneNumber,
  mic,
  onListen,
  onLive,
  onCallMe,
  onStart,
}: BriefingViewProps) {
  const s = snap.session;
  const hero = cast.hero;
  const [order, setOrder] = useState(`${hero?.first_name ?? "Aryan"}, take the case. Find out who did this.`);
  const [phone, setPhone] = useState("");
  const [calling, setCalling] = useState(false);

  const start = (e: FormEvent) => {
    e.preventDefault();
    onStart(order.trim() || `${hero?.first_name ?? "Aryan"}, take the case.`);
  };

  const callMe = async () => {
    if (!phone.trim()) return;
    setCalling(true);
    try {
      await onCallMe(phone.trim());
    } finally {
      setCalling(false);
    }
  };

  const settingRows = Object.entries(s.setting ?? {}).filter(([k, v]) => SETTING_LABELS[k] && v);

  return (
    <div className="briefing">
      <article className="casefile">
        <div className="casefile-stamp">Case file</div>
        <p className="kicker">
          {s.source === "generated" ? (
            <>
              <Sparkles size={13} /> Written for you{s.theme ? ` · “${s.theme}”` : ""}
            </>
          ) : (
            "Classic case"
          )}
        </p>
        <h1 className="casefile-title">{s.case_title}</h1>
        <p className="casefile-tagline">{s.tagline}</p>
        {settingRows.length > 0 && (
          <dl className="casefile-setting">
            {settingRows.map(([k, v]) => (
              <div key={k}>
                <dt>{SETTING_LABELS[k]}</dt>
                <dd>{v}</dd>
              </div>
            ))}
          </dl>
        )}
        <blockquote className="casefile-brief">
          {hero && (
            <div className="brief-portrait-sm">
              <CharacterVisual id={hero.id} name={hero.name} color={hero.color} />
            </div>
          )}
          <div>
            <p className="small muted">{hero?.name}, on the line</p>
            <p>{s.briefing}</p>
          </div>
        </blockquote>
        <h2 className="casefile-h">The suspects</h2>
        <div className="casefile-people">
          {snap.suspects.map((p) => (
            <div key={p.id} className="person" style={{ "--c": p.color } as CSSProperties}>
              <div className="brief-portrait-sm">
                <CharacterVisual id={p.id} name={p.name} color={p.color} />
              </div>
              <div>
                <p className="person-name">{p.name}</p>
                <p className="small muted">{p.role}</p>
                <p className="small">{p.public}</p>
              </div>
            </div>
          ))}
        </div>
        {snap.experts.length > 0 && (
          <>
            <h2 className="casefile-h">Experts on call</h2>
            <div className="casefile-people casefile-experts">
              {snap.experts.map((p) => (
                <div key={p.id} className="person" style={{ "--c": p.color } as CSSProperties}>
                  <div className="brief-portrait-xs">
                    <CharacterVisual id={p.id} name={p.name} color={p.color} />
                  </div>
                  <div>
                    <p className="person-name">{p.name}</p>
                    <p className="small muted">{p.role}</p>
                  </div>
                </div>
              ))}
            </div>
          </>
        )}
      </article>

      <aside className="briefing-side">
        <section className="panel">
          <h2 className="panel-title">Your squad</h2>
          {snap.officers.map((o) => (
            <div key={o.id} className="person" style={{ "--c": o.color } as CSSProperties}>
              <div className="brief-portrait-sm">
                <CharacterVisual id={o.id} name={o.name} color={o.color} />
              </div>
              <div>
                <p className="person-name">{o.name}</p>
                <p className="small muted">{o.role}</p>
                <p className="small">{cast[o.id]?.public}</p>
              </div>
            </div>
          ))}
          <p className="small muted">
            You are {s.chief_name}, their commanding officer. They work the case on their own; you listen in, send them after
            people, and make your own call on who did it.
          </p>
        </section>

        <section className="panel">
          <h2 className="panel-title">Listen in</h2>
          <div className="voice-options">
            <button type="button" className={cx("btn", voiceMode === "sim" && "btn-active")} onClick={onListen} disabled={voiceMode !== "off"}>
              <Headphones size={16} /> {voiceMode === "sim" ? "Voices on in this browser" : "Hear it in this browser"}
            </button>
            {liveAvailable && (
              <button type="button" className={cx("btn", voiceMode === "live" && "btn-active")} onClick={onLive} disabled={voiceMode !== "off"}>
                <PhoneCall size={16} /> {voiceMode === "live" ? "On a live Twilio call" : "Live call (Twilio, in browser)"}
              </button>
            )}
          </div>
          {twilioConfigured && (
            <div className="callme">
              <label className="field">
                <span>Or ring my phone (the anonymous tip arrives there as an SMS)</span>
                <div className="row">
                  <input value={phone} onChange={(e) => setPhone(e.target.value)} placeholder="+91 98xxxxxxx" inputMode="tel" maxLength={20} />
                  <button type="button" className="btn" onClick={callMe} disabled={calling || phone.trim().length < 6}>
                    <PhoneOutgoing size={16} /> Call me
                  </button>
                </div>
              </label>
              {phoneNumber && (
                <p className="small muted">
                  Or dial {phoneNumber} and enter join code <b>{s.join_code}</b>.
                </p>
              )}
            </div>
          )}
          {voiceMode === "off" && <p className="small muted">You can also just read along: every line appears on the board.</p>}
        </section>

        <form className="panel go" onSubmit={start}>
          <h2 className="panel-title">Give {hero?.first_name ?? "Aryan"} the word</h2>
          <div className="row">
            <button
              type="button"
              className={cx("mic", mic.listening && "mic-on")}
              onClick={() => (mic.listening ? mic.stop() : mic.start())}
              disabled={!mic.supported}
              title={mic.supported ? "Say it out loud" : "Voice input needs Chrome or Edge"}
              aria-label="Speak your order"
            >
              {mic.listening ? <MicOff size={18} /> : <Mic size={18} />}
            </button>
            <input
              className="command-input"
              value={mic.listening ? mic.interim : order}
              onChange={(e) => setOrder(e.target.value)}
              disabled={mic.listening}
              maxLength={300}
              aria-label="Your order to Aryan"
            />
          </div>
          <button type="submit" className="btn btn-accent btn-block btn-big">
            <Play size={18} /> Start the investigation
          </button>
        </form>
      </aside>
    </div>
  );
}
