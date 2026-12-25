import { useCallback, useEffect, useState } from "react";
import { Loader2, Play, PlayCircle, ShieldAlert } from "lucide-react";
import { api, errorMessage } from "../api";
import type { CaseLibrary, CreateSessionResponse, Health } from "../types";
// casegen disabled:
// import type { GenerationJob } from "../types";
// import type { FormEvent } from "react";
import type { SavedSession } from "../state/savedSession";
import { clockTime, cx } from "../lib/format";

interface LobbyPageProps {
  health: Health | null;
  healthError: string | null;
  saved: SavedSession | null;
  onOpen: (res: CreateSessionResponse) => void;
  onResume: () => void;
}

const ADDRESSES = ["Chief", "Sir", "Ma'am"];

const SQUAD_PREVIEW = [
  { id: "hero", name: "Aryan Sen", role: "Lead · Undercover", img: "/assets/aryan.jpg", color: "#f5b041" },
  { id: "meera", name: "Meera Iyer", role: "Inspector · Partner", img: "/assets/meera.jpg", color: "#ec7fa9" },
  { id: "kabir", name: "Kabir Malhotra", role: "Sub-Inspector · Cyber", img: "/assets/kabir.jpg", color: "#4cc9f0" },
];

function modelLine(health: Health | null): string {
  if (!health) return "";
  const voiceTag = health.live_ready
    ? "Twilio Live Phone Call Ready"
    : health.twilio_configured
    ? "Twilio SMS/Dial-In Ready"
    : "Browser Voice Call Mode";
  if (health.llm.provider === "mock") return `${voiceTag} · AI Backend: Mock fallback (set LLM_API_KEY for live persona AI)`;
  const model = health.llm.models.dialogue ?? "";
  const thinking = health.llm.thinking.dialogue;
  return `${voiceTag} · Live AI: ${health.llm.provider} · ${model}${thinking ? ` · ${thinking} thinking` : ""}`;
}

export function LobbyPage({ health, healthError, saved, onOpen, onResume }: LobbyPageProps) {
  const [name, setName] = useState("DCP Sharma");
  const [address, setAddress] = useState("Chief");
  const [customAddress, setCustomAddress] = useState("");
  const [sms, setSms] = useState("");
  const [library, setLibrary] = useState<CaseLibrary | null>(null);
  const [selectedCase, setSelectedCase] = useState<string | null>(null);
  const [opening, setOpening] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  // casegen disabled: single offline story mode
  // const [theme, setTheme] = useState("");
  // const [suspects, setSuspects] = useState<3 | 4>(4);
  // const [job, setJob] = useState<GenerationJob | null>(null);

  const loadLibrary = useCallback(() => {
    api
      .cases()
      .then(setLibrary)
      .catch((err) => setError(errorMessage(err)));
  }, []);

  useEffect(() => loadLibrary(), [loadLibrary]);

  const open = async (caseId: string) => {
    setOpening(caseId);
    setError(null);
    try {
      const res = await api.createSession({
        case_id: caseId,
        chief_name: name.trim() || "DCP Sharma",
        address: (address === "custom" ? customAddress.trim() : address) || "Chief",
        sms_number: sms.trim() || undefined,
      });
      onOpen(res);
    } catch (err) {
      setError(errorMessage(err));
      setOpening(null);
    }
  };

  // casegen disabled:
  // const generate = async (e: FormEvent) => {
  //   e.preventDefault();
  //   setError(null);
  //   try {
  //     setJob(await api.generateCase(theme.trim(), suspects));
  //   } catch (err) {
  //     setError(errorMessage(err));
  //   }
  // };

  const primaryCase = library?.classic[0] ?? null;
  const revealed = !!primaryCase && selectedCase === primaryCase.id;

  return (
    <div className="lobby">
      <header className="lobby-hero">
        <div className="brand brand-big">
          <span className="brand-mark" aria-hidden="true" />
          <span className="brand-name">Midnight Casefile</span>
        </div>
        <h1>Voice-First NPC Thriller. Trust no badge.</h1>
        <p className="lobby-sub">
          Pair live phone calls with reactive AI personas. Call in, interrogate Aryan Sen, Meera Iyer and Kabir Malhotra by voice
          or keypad, watch every dual-character conversation live, and uncover who really crossed the line.
        </p>
        {health && <p className={cx("model-line", health.llm.provider === "mock" && "model-mock")}>{modelLine(health)}</p>}
        {healthError && <p className="error">{healthError}</p>}
      </header>

      {saved && (
        <section className="panel resume">
          <div>
            <p className="kicker">Case in progress</p>
            <p className="resume-title">{saved.case_title ?? saved.session_id}</p>
            {saved.saved_at && <p className="small muted">Opened at {clockTime(saved.saved_at)}</p>}
          </div>
          <button type="button" className="btn btn-accent" onClick={onResume}>
            <PlayCircle size={16} /> Back to the case
          </button>
        </section>
      )}

      <section className="panel lobby-you">
        <h2 className="panel-title">Your Command Profile</h2>
        <div className="row wrap">
          <label className="field">
            <span>Your name and rank</span>
            <input value={name} onChange={(e) => setName(e.target.value)} maxLength={60} />
          </label>
          <label className="field">
            <span>The squad calls you</span>
            <select value={address} onChange={(e) => setAddress(e.target.value)}>
              {ADDRESSES.map((a) => (
                <option key={a} value={a}>
                  {a}
                </option>
              ))}
              <option value="custom">Something else…</option>
            </select>
          </label>
          {address === "custom" && (
            <label className="field">
              <span>Form of address</span>
              <input value={customAddress} onChange={(e) => setCustomAddress(e.target.value)} maxLength={24} placeholder="Boss" />
            </label>
          )}
          {health?.twilio_configured && (
            <label className="field">
              <span>Your mobile (optional SMS tip)</span>
              <input value={sms} onChange={(e) => setSms(e.target.value)} maxLength={20} inputMode="tel" placeholder="+91…" />
            </label>
          )}
        </div>
      </section>

      {/* Single offline story card: click card to reveal Start button */}
      <section className="story-stage" aria-label="Case file">
        {!primaryCase && !error && <p className="muted small center">Loading case file…</p>}
        {primaryCase && (
          <article
            className={cx("story-card", revealed && "story-card-selected")}
            role="button"
            tabIndex={0}
            aria-expanded={revealed}
            onClick={() => setSelectedCase(primaryCase.id)}
            onKeyDown={(e) => {
              if (e.key === "Enter" || e.key === " ") {
                e.preventDefault();
                setSelectedCase(primaryCase.id);
              }
            }}
          >
            <div className="story-poster">
              <img src="/assets/poster.jpg" alt={primaryCase.title} className="story-poster-img" />
              <div className="story-poster-vignette" />
              <div className="story-poster-glint" />
              <div className="story-badge">
                <ShieldAlert size={14} /> Offline Case File · Click card to unlock briefing
              </div>
              <div className="story-poster-copy">
                <p className="story-kicker">Meridian Reserve · 01:42 AM · 3 Officers · 5 Case Characters</p>
                <h2 className="story-title">{primaryCase.title}</h2>
                <p className="story-tagline">{primaryCase.tagline}</p>
              </div>
            </div>

            <div className="story-body">
              <div className="squad-mini-grid">
                {SQUAD_PREVIEW.map((m) => (
                  <div key={m.id} className="squad-mini-card" style={{ "--c": m.color } as React.CSSProperties}>
                    <img src={m.img} alt={m.name} className="squad-mini-img" />
                    <div className="squad-mini-overlay" />
                    <div className="squad-mini-info">
                      <span className="squad-mini-name">{m.name}</span>
                      <span className="squad-mini-role">{m.role}</span>
                    </div>
                  </div>
                ))}
              </div>

              <div className="story-cta">
                {!revealed ? (
                  <p className="small muted center">Tap this story card to reveal the briefing launch control.</p>
                ) : (
                  <button
                    type="button"
                    className="btn btn-accent btn-big story-start-btn"
                    onClick={(e) => {
                      e.stopPropagation();
                      void open(primaryCase.id);
                    }}
                    disabled={!!opening}
                  >
                    {opening === primaryCase.id ? <Loader2 size={18} className="spin" /> : <Play size={18} />}
                    {opening === primaryCase.id ? "Opening dossier…" : "Start Briefing"}
                  </button>
                )}
              </div>
            </div>
          </article>
        )}
      </section>

      {/*
        casegen disabled:
        <form className="panel lobby-generate" onSubmit={generate}>
          ... Write me a new case UI removed for single offline story mode ...
        </form>
      */}

      {error && <p className="error center">{error}</p>}
    </div>
  );
}
