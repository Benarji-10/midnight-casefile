import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ChevronLeft, ChevronRight, Pause, Play, RotateCcw, SkipForward, Volume2, VolumeX } from "lucide-react";
import { cx } from "../lib/format";

interface IntroStat {
  label: string;
  value: string;
}

interface IntroSlide {
  id: string;
  image: string;
  speaker: string;
  speakerRole: string;
  kicker: string;
  title: string;
  subtitle: string;
  durationMs: number;
  motion: "zoom-in" | "pan-right" | "zoom-out" | "pan-left";
  stats?: IntroStat[];
  particles: "embers" | "dust" | "rain" | "smoke";
  accent: string;
  emphasis?: boolean;
}

interface IntroVideoProps {
  chiefName: string;
  address: string;
  caseTitle: string;
  onComplete: () => void;
}

function buildSlides(chiefName: string, address: string): IntroSlide[] {
  return [
    {
      id: "crime",
      image: "/assets/intro_vault.jpg",
      speaker: "SP Raghav Menon",
      speakerRole: "Crime Branch Liaison · Intro Briefing",
      kicker: "Meridian Reserve · 01:42 AM",
      title: "The Breach Nobody Saw Coming",
      subtitle: `${address}, at zero-one-forty-two this morning, Meridian Reserve's inner vault was opened without a single broken wire. Forty crores in bearer bonds and a sealed audit drive vanished. You need someone who thinks faster than ghosts.`,
      durationMs: 11000,
      motion: "zoom-in",
      particles: "embers",
      accent: "#f59e0b",
    },
    {
      id: "liaison",
      image: "/assets/intro_liaison.jpg",
      speaker: "SP Raghav Menon",
      speakerRole: "Crime Branch Liaison · Intro Briefing",
      kicker: "Confidential Recommendation",
      title: "One Name On Every Closed File",
      subtitle: `${chiefName}, I don't handle field ops on this one — my job is just to put the right blade in your hand. There is only one officer in the department with the track record to crack a clean inside job. Inspector Aryan Sen.`,
      durationMs: 11500,
      motion: "pan-right",
      particles: "dust",
      accent: "#38bdf8",
    },
    {
      id: "record",
      image: "/assets/aryan.jpg",
      speaker: "SP Raghav Menon",
      speakerRole: "Crime Branch Liaison · Intro Briefing",
      kicker: "Department Track Record · Classified Dossier",
      title: "Inspector Aryan Sen",
      subtitle: "Forty-one high-stakes cases assigned. Ninety-six percent closed. Three President's Gallantry Medals. When syndicates bury evidence and witnesses lock down, HQ stops asking politely and calls Sen.",
      durationMs: 11500,
      motion: "zoom-out",
      stats: [
        { label: "Cases Closed", value: "41 / 43" },
        { label: "Solve Rate", value: "96%" },
        { label: "Gallantry Medals", value: "03" },
        { label: "Active Unit", value: "UNIT 09" },
      ],
      particles: "embers",
      accent: "#f5b041",
    },
    {
      id: "elevation",
      image: "/assets/intro_elevation.jpg",
      speaker: "SP Raghav Menon",
      speakerRole: "Crime Branch Liaison · Intro Briefing",
      kicker: "Field Profile · Elevation File",
      title: "Unmatched In The Shadows",
      subtitle: "He cracked the Malabar Port cartel in seventy-two hours, pulled the Colaba ledger out of a burning warehouse, and never once dropped a lead. The criminals know his silhouette before they hear the sirens.",
      durationMs: 11000,
      motion: "pan-left",
      particles: "rain",
      accent: "#4cc9f0",
    },
    {
      id: "warning",
      image: "/assets/intro_smoke.jpg",
      speaker: "SP Raghav Menon",
      speakerRole: "Crime Branch Liaison · Intro Briefing",
      kicker: "Statutory Warning",
      title: "Handle With Eyes Wide Open",
      subtitle: "He is like the smoking warning before a movie — the content is perfect, but the visuals are too disturbing.",
      durationMs: 8500,
      motion: "zoom-in",
      particles: "smoke",
      accent: "#ef4444",
      emphasis: true,
    },
    {
      id: "handoff",
      image: "/assets/poster.jpg",
      speaker: "SP Raghav Menon",
      speakerRole: "Crime Branch Liaison · Intro Briefing",
      kicker: "Command Handoff",
      title: "Three Officers. One Truth.",
      subtitle: `Aryan leads alongside Inspector Meera Iyer and Sub-Inspector Kabir Malhotra. You command the three of them from this desk — watch every conversation, verify every claim, and trust nobody until the evidence locks. Over to you, ${address}.`,
      durationMs: 12000,
      motion: "zoom-in",
      particles: "embers",
      accent: "#38bdf8",
    },
  ];
}

function pickVoice(): SpeechSynthesisVoice | null {
  if (typeof window === "undefined" || !("speechSynthesis" in window)) return null;
  const voices = window.speechSynthesis.getVoices();
  if (!voices.length) return null;
  return (
    voices.find((v) => /en-IN/i.test(v.lang) && /male|ravi|prabhat|rishabh|google/i.test(v.name)) ||
    voices.find((v) => /en-IN/i.test(v.lang)) ||
    voices.find((v) => /en-GB/i.test(v.lang) && /male|daniel|george|ryan/i.test(v.name)) ||
    voices.find((v) => /^en/i.test(v.lang)) ||
    null
  );
}

/** Cinematic image-by-image animated intro briefing with voiceover, subtitles, track record HUD and particle FX. */
export function IntroVideo({ chiefName, address, caseTitle, onComplete }: IntroVideoProps) {
  const slides = useMemo(() => buildSlides(chiefName, address), [chiefName, address]);
  const [index, setIndex] = useState(0);
  const [playing, setPlaying] = useState(true);
  const [muted, setMuted] = useState(false);
  const [elapsed, setElapsed] = useState(0);
  const [flashKey, setFlashKey] = useState(0);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const utterRef = useRef<SpeechSynthesisUtterance | null>(null);
  const speechDoneRef = useRef(false);
  const current = slides[index];

  const stopSpeech = useCallback(() => {
    if (typeof window !== "undefined" && "speechSynthesis" in window) {
      window.speechSynthesis.cancel();
    }
    utterRef.current = null;
  }, []);

  const advance = useCallback(() => {
    if (index + 1 >= slides.length) {
      stopSpeech();
      onComplete();
      return;
    }
    setIndex((i) => i + 1);
    setElapsed(0);
    setFlashKey((k) => k + 1);
  }, [index, slides.length, onComplete, stopSpeech]);

  const goBack = useCallback(() => {
    setIndex((i) => Math.max(0, i - 1));
    setElapsed(0);
    setFlashKey((k) => k + 1);
  }, []);

  const replay = useCallback(() => {
    stopSpeech();
    setIndex(0);
    setElapsed(0);
    setFlashKey((k) => k + 1);
    setPlaying(true);
  }, [stopSpeech]);

  // Voice narration synchronized to each slide.
  useEffect(() => {
    speechDoneRef.current = false;
    stopSpeech();
    if (!playing || muted || typeof window === "undefined" || !("speechSynthesis" in window)) {
      return;
    }
    const u = new SpeechSynthesisUtterance(current.subtitle);
    const v = pickVoice();
    if (v) u.voice = v;
    u.lang = v?.lang || "en-IN";
    u.rate = current.emphasis ? 0.88 : 0.96;
    u.pitch = 0.86;
    u.onend = () => {
      if (utterRef.current === u) {
        speechDoneRef.current = true;
      }
    };
    u.onerror = () => {
      if (utterRef.current === u) speechDoneRef.current = true;
    };
    utterRef.current = u;
    try {
      window.speechSynthesis.speak(u);
    } catch {
      speechDoneRef.current = true;
    }
    return () => {
      if (utterRef.current === u) stopSpeech();
    };
  }, [current, playing, muted, stopSpeech]);

  // Slide progress timer (also lets narration finish gracefully).
  useEffect(() => {
    if (!playing) return;
    const step = 100;
    const id = window.setInterval(() => {
      setElapsed((prev) => {
        const next = prev + step;
        const speechActive = !muted && typeof window !== "undefined" && "speechSynthesis" in window && window.speechSynthesis.speaking && !speechDoneRef.current;
        if (next >= current.durationMs && (!speechActive || next >= current.durationMs + 6000)) {
          window.clearInterval(id);
          window.setTimeout(() => advance(), 0);
          return current.durationMs;
        }
        return next;
      });
    }, step);
    return () => window.clearInterval(id);
  }, [playing, current.durationMs, muted, advance]);

  // Ambient particles (embers / dust / rain / smoke).
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    const mode = current.particles;
    const count = mode === "rain" ? 72 : mode === "embers" ? 36 : 24;
    const pts = Array.from({ length: count }, () => ({
      x: Math.random(),
      y: Math.random(),
      r: mode === "smoke" ? 18 + Math.random() * 28 : 1 + Math.random() * 2.4,
      vx: mode === "rain" ? -0.14 : (Math.random() - 0.5) * 0.03,
      vy: mode === "rain" ? 0.95 + Math.random() * 0.45 : mode === "embers" || mode === "smoke" ? -(0.04 + Math.random() * 0.09) : (Math.random() - 0.5) * 0.02,
      a: mode === "smoke" ? 0.08 + Math.random() * 0.1 : 0.35 + Math.random() * 0.55,
    }));

    const resize = () => {
      const r = canvas.getBoundingClientRect();
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      canvas.width = Math.max(1, Math.floor(r.width * dpr));
      canvas.height = Math.max(1, Math.floor(r.height * dpr));
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    };
    resize();
    window.addEventListener("resize", resize);
    let raf = 0;
    let last = performance.now();
    const render = (now: number) => {
      const dt = Math.min(0.05, (now - last) / 1000);
      last = now;
      const w = canvas.clientWidth;
      const h = canvas.clientHeight;
      if (playing && w > 0 && h > 0) {
        ctx.clearRect(0, 0, w, h);
        for (const p of pts) {
          p.x += p.vx * dt;
          p.y += p.vy * dt;
          if (p.y < -0.12) { p.y = 1.08; p.x = Math.random(); }
          if (p.y > 1.08) { p.y = -0.08; p.x = Math.random(); }
          if (p.x < -0.1) p.x = 1.05;
          if (p.x > 1.1) p.x = -0.05;
          const px = p.x * w;
          const py = p.y * h;
          if (mode === "rain") {
            ctx.strokeStyle = `rgba(176, 224, 248, ${p.a * 0.42})`;
            ctx.lineWidth = 1;
            ctx.beginPath();
            ctx.moveTo(px, py);
            ctx.lineTo(px - 6, py + 24);
            ctx.stroke();
          } else if (mode === "smoke") {
            const g = ctx.createRadialGradient(px, py, 0, px, py, p.r * 2);
            g.addColorStop(0, `rgba(220, 210, 200, ${p.a})`);
            g.addColorStop(1, "rgba(220, 210, 200, 0)");
            ctx.fillStyle = g;
            ctx.beginPath();
            ctx.arc(px, py, p.r * 2, 0, Math.PI * 2);
            ctx.fill();
          } else if (mode === "embers") {
            const g = ctx.createRadialGradient(px, py, 0, px, py, p.r * 3.5);
            g.addColorStop(0, `rgba(255, 226, 158, ${p.a})`);
            g.addColorStop(0.5, `rgba(245, 118, 42, ${p.a * 0.5})`);
            g.addColorStop(1, "rgba(245, 90, 24, 0)");
            ctx.fillStyle = g;
            ctx.beginPath();
            ctx.arc(px, py, p.r * 3.5, 0, Math.PI * 2);
            ctx.fill();
          } else {
            ctx.fillStyle = `rgba(130, 220, 250, ${p.a * 0.65})`;
            ctx.beginPath();
            ctx.arc(px, py, p.r, 0, Math.PI * 2);
            ctx.fill();
          }
        }
      }
      raf = requestAnimationFrame(render);
    };
    raf = requestAnimationFrame(render);
    return () => {
      cancelAnimationFrame(raf);
      window.removeEventListener("resize", resize);
    };
  }, [current.particles, playing]);

  useEffect(() => () => stopSpeech(), [stopSpeech]);

  const progressPct = Math.min(100, (elapsed / current.durationMs) * 100);
  const shownChars = Math.min(
    current.subtitle.length,
    Math.floor((elapsed / Math.max(1, current.durationMs * 0.82)) * current.subtitle.length)
  );

  return (
    <section className="intro-shell" style={{ "--intro-accent": current.accent } as React.CSSProperties} aria-label="Case briefing video">
      <div className="intro-topbar">
        <div>
          <p className="kicker">Intro Briefing · {caseTitle}</p>
          <p className="small muted">
            Scene {index + 1} of {slides.length} · {current.speaker} ({current.speakerRole})
          </p>
        </div>
        <div className="intro-controls">
          <button type="button" className="btn btn-small" onClick={() => setMuted((m) => !m)} title={muted ? "Unmute voice" : "Mute voice"}>
            {muted ? <VolumeX size={15} /> : <Volume2 size={15} />} {muted ? "Muted" : "Voice on"}
          </button>
          <button type="button" className="btn btn-small" onClick={replay} title="Replay intro">
            <RotateCcw size={15} /> Replay
          </button>
          <button type="button" className="btn btn-small btn-accent" onClick={() => { stopSpeech(); onComplete(); }}>
            <SkipForward size={15} /> Enter Investigation
          </button>
        </div>
      </div>

      <div className={cx("intro-stage", !playing && "intro-paused", current.emphasis && "intro-emphasis")}>
        <div key={current.id} className={cx("intro-frame", `intro-motion-${current.motion}`)}>
          <img src={current.image} alt={current.title} className={cx("intro-img", current.id === "record" && "intro-img-portrait")} />
        </div>
        <canvas ref={canvasRef} className="intro-fx" />
        <div key={`flash-${flashKey}`} className="intro-flash" />
        <div className="intro-vignette" />
        <div className="intro-letterbox intro-letterbox-top" />
        <div className="intro-letterbox intro-letterbox-bot" />

        <div className="intro-hud">
          <p className="intro-kicker">{current.kicker}</p>
          <h2 className="intro-title">{current.title}</h2>
          {current.stats && (
            <div className="intro-stats">
              {current.stats.map((st) => (
                <div key={st.label} className="intro-stat">
                  <span className="intro-stat-val">{st.value}</span>
                  <span className="intro-stat-lbl">{st.label}</span>
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="intro-subtitles" role="status" aria-live="polite">
          <span className="intro-speaker">{current.speaker}</span>
          <p className={cx("intro-sub-text", current.emphasis && "intro-sub-quote")}>
            {current.subtitle.slice(0, Math.max(shownChars, playing ? 18 : current.subtitle.length))}
          </p>
        </div>
      </div>

      <div className="intro-footer">
        <div className="intro-timeline">
          {slides.map((s, i) => (
            <button
              key={s.id}
              type="button"
              className={cx("intro-pip", i < index && "intro-pip-done", i === index && "intro-pip-active")}
              onClick={() => { setIndex(i); setElapsed(0); setFlashKey((k) => k + 1); }}
              aria-label={`Jump to scene ${i + 1}: ${s.title}`}
            >
              <span style={{ width: i < index ? "100%" : i === index ? `${progressPct}%` : "0%" }} />
            </button>
          ))}
        </div>
        <div className="intro-nav">
          <button type="button" className="btn btn-small" onClick={goBack} disabled={index === 0}>
            <ChevronLeft size={16} /> Back
          </button>
          <button type="button" className="btn btn-small" onClick={() => setPlaying((p) => !p)}>
            {playing ? <Pause size={15} /> : <Play size={15} />} {playing ? "Pause" : "Play"}
          </button>
          <button type="button" className="btn btn-small btn-accent" onClick={advance}>
            {index + 1 >= slides.length ? "Start Investigation" : "Next"} <ChevronRight size={16} />
          </button>
        </div>
      </div>
    </section>
  );
}
