import { useCallback, useEffect, useState, type FormEvent } from "react";
import { BookOpen, FolderOpen, Loader2, PlayCircle, Sparkles, Wand2 } from "lucide-react";
import { api, errorMessage } from "../api";
import type { CaseLibrary, CreateSessionResponse, GenerationJob, Health } from "../types";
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
const THEME_IDEAS = [
  "a poisoning at a Darjeeling tea estate",
  "a missing painting during a Kolkata Durga Puja",
  "a sabotaged rocket test in Sriharikota",
  "a stolen cricket trophy in a Mumbai club",
];

function modelLine(health: Health | null): string {
  if (!health) return "";
  const llm = health.llm;
  if (llm.provider === "mock") return "Offline storyteller: no LLM key set, so lines are scripted.";
  const model = llm.models.dialogue ?? "";
  const thinking = llm.thinking.dialogue;
  return `${llm.provider} · ${model}${thinking ? ` · ${thinking} thinking` : ""}`;
}

export function LobbyPage({ health, healthError, saved, onOpen, onResume }: LobbyPageProps) {
  const [name, setName] = useState("DCP Sharma");
  const [address, setAddress] = useState("Chief");
  const [customAddress, setCustomAddress] = useState("");
  const [sms, setSms] = useState("");
  const [theme, setTheme] = useState("");
  const [suspects, setSuspects] = useState<3 | 4>(4);
  const [library, setLibrary] = useState<CaseLibrary | null>(null);
  const [job, setJob] = useState<GenerationJob | null>(null);
  const [opening, setOpening] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadLibrary = useCallback(() => {
    api
      .cases()
      .then(setLibrary)
      .catch((err) => setError(errorMessage(err)));
  }, []);

  useEffect(() => loadLibrary(), [loadLibrary]);

  useEffect(() => {
    if (!job || job.status !== "running") return;
    const id = window.setInterval(() => {
      api
        .job(job.job_id)
        .then((next) => {
          setJob(next);
          if (next.status === "done") loadLibrary();
        })
        .catch((err) => {
          setJob(null);
          setError(errorMessage(err));
        });
    }, 1200);
    return () => window.clearInterval(id);
  }, [job, loadLibrary]);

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

  const generate = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    try {
      setJob(await api.generateCase(theme.trim(), suspects));
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  const writing = job?.status === "running";

  return (
    <div className="lobby">
      <header className="lobby-hero">
        <div className="brand brand-big">
          <span className="brand-mark" aria-hidden="true" />
          <span className="brand-name">Midnight Casefile</span>
        </div>
        <h1>Your squad works the case. You call the culprit.</h1>
        <p className="lobby-sub">
          You're the commanding officer. Inspector Aryan Sen, Inspector Meera Iyer and Sub-Inspector Kabir Malhotra investigate on
          their own: questioning suspects, calling experts, radioing each other. Listen in, give orders, and name the culprit before
          they make the arrest.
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
        <h2 className="panel-title">You</h2>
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
              <span>Your mobile (the anonymous tip arrives by SMS)</span>
              <input value={sms} onChange={(e) => setSms(e.target.value)} maxLength={20} inputMode="tel" placeholder="+91…" />
            </label>
          )}
        </div>
      </section>

      <div className="lobby-cases">
        <form className="panel lobby-generate" onSubmit={generate}>
          <h2 className="panel-title">
            <Wand2 size={18} /> Write me a new case
          </h2>
          <p className="small muted">The storyteller invents a crime, the suspects, their lies and the evidence, then checks the case can be solved.</p>
          <label className="field">
            <span>Theme (optional)</span>
            <input value={theme} onChange={(e) => setTheme(e.target.value)} maxLength={200} placeholder={THEME_IDEAS[0]} disabled={writing} />
          </label>
          <div className="theme-ideas">
            {THEME_IDEAS.map((t) => (
              <button key={t} type="button" className="chip chip-button" onClick={() => setTheme(t)} disabled={writing}>
                {t}
              </button>
            ))}
          </div>
          <div className="row">
            <div className="segmented" role="group" aria-label="Number of suspects">
              {[3, 4].map((n) => (
                <button key={n} type="button" className={cx("seg", suspects === n && "seg-on")} onClick={() => setSuspects(n as 3 | 4)} disabled={writing}>
                  {n} suspects
                </button>
              ))}
            </div>
            <button type="submit" className="btn btn-accent" disabled={writing}>
              {writing ? <Loader2 size={16} className="spin" /> : <Sparkles size={16} />} {writing ? "Writing…" : "Write the case"}
            </button>
          </div>
          {job && (
            <div className={cx("job", `job-${job.status}`)} role="status">
              {job.status === "running" && (
                <p>
                  <Loader2 size={14} className="spin" /> {job.stage}
                </p>
              )}
              {job.status === "failed" && <p className="error">The storyteller failed: {job.error}</p>}
              {job.status === "done" && job.case_id && (
                <div className="job-done">
                  <div>
                    <p className="job-title">{job.title}</p>
                    <p className="small muted">{job.tagline}</p>
                    {job.fallback === "sample" && (
                      <p className="small warn">
                        The LLM couldn't write this one, so it's a ready-made case from the shelf.
                        {job.reason && <span className="muted"> Reason: {job.reason}</span>}
                      </p>
                    )}
                  </div>
                  <button type="button" className="btn btn-accent" onClick={() => open(job.case_id as string)} disabled={!!opening}>
                    <FolderOpen size={16} /> Open the case file
                  </button>
                </div>
              )}
            </div>
          )}
        </form>

        <section className="panel lobby-library">
          <h2 className="panel-title">
            <BookOpen size={18} /> Case files
          </h2>
          {!library && !error && <p className="muted small">Loading…</p>}
          {library?.classic.map((c) => (
            <div key={c.id} className="case-row">
              <div>
                <p className="case-title">{c.title}</p>
                <p className="small muted">{c.tagline}</p>
                <p className="small">Classic · {c.suspects} suspects</p>
              </div>
              <button type="button" className="btn" onClick={() => open(c.id)} disabled={!!opening}>
                {opening === c.id ? <Loader2 size={16} className="spin" /> : <FolderOpen size={16} />} Open
              </button>
            </div>
          ))}
          {library && library.generated.length > 0 && <h3 className="small muted">Written for you</h3>}
          {library?.generated.map((c) => (
            <div key={c.id} className="case-row">
              <div>
                <p className="case-title">{c.title}</p>
                <p className="small muted">{c.tagline}</p>
                <p className="small">
                  {c.theme ? `“${c.theme}”` : "Any theme"} · {clockTime(c.created_at)}
                  {c.fallback === "sample" ? " · ready-made" : ""}
                </p>
              </div>
              <button type="button" className="btn" onClick={() => open(c.id)} disabled={!!opening}>
                {opening === c.id ? <Loader2 size={16} className="spin" /> : <FolderOpen size={16} />} Open
              </button>
            </div>
          ))}
        </section>
      </div>
      {error && <p className="error center">{error}</p>}
    </div>
  );
}
