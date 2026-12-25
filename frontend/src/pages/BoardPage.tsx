import { useCallback, useEffect, useMemo, useRef, useState, type CSSProperties } from "react";
import { Crosshair, Pause, Play } from "lucide-react";
import { api, errorMessage } from "../api";
import type { Health, OfficerId, Snapshot, UiCommand } from "../types";
import { useSession } from "../state/useSession";
import { activeScene, closingSecondsLeft, elapsedSeconds, latestLine, scenesOf } from "../state/store";
import { useNow } from "../state/useNow";
import { useToasts } from "../state/useToasts";
import { useVoice } from "../voice_sdk/useVoice";
import { indexCast, firstNameOf } from "../lib/format";
import { TopBar } from "../components/TopBar";
import { BriefingView } from "../components/BriefingView";
import { IntroVideo } from "../components/IntroVideo";
import { OfficerCard } from "../components/OfficerCard";
import { SuspectCard } from "../components/SuspectCard";
import { StagePanel } from "../components/StagePanel";
import { RadioPanel } from "../components/RadioPanel";
import { EvidenceBoard } from "../components/EvidenceBoard";
import { CommandBar } from "../components/CommandBar";
import { ClosingBanner } from "../components/ClosingBanner";
import { OrderDialog, type OrderPreset } from "../components/OrderDialog";
import { HelpDialog } from "../components/HelpDialog";
import { Modal } from "../components/Modal";
import { Toasts } from "../components/Toasts";
import { VoiceSyncContext, type VoiceSync } from "../components/LineText";
import { VerdictPage } from "./VerdictPage";

// Twilio's TTS takes about this long to start speaking after we send a line (matches TTS_START_S on the server).
const PHONE_TTS_START_MS = 600;

interface BoardPageProps {
  sid: string;
  token: string;
  initial: Snapshot | null;
  health: Health | null;
  onLeave: () => void;
  onNewCase: () => void;
}

export function BoardPage({ sid, token, initial, health, onLeave, onNewCase }: BoardPageProps) {
  const { state, link, fatal, warning } = useSession(sid, token, initial);
  const voice = useVoice({ sid, token, liveReady: !!health?.live_ready });
  const { toasts, push, dismiss } = useToasts();
  const now = useNow(500);
  const snap = state.snapshot;
  const phase = snap?.session.phase ?? "briefing";
  const focus = snap?.session.focus ?? "hero";

  const [watch, setWatch] = useState<OfficerId | null>(null);
  const [order, setOrder] = useState<OrderPreset | null>(null);
  const [helpOpen, setHelpOpen] = useState(false);
  const [guessFor, setGuessFor] = useState<string | null>(null);
  const [review, setReview] = useState(false);
  const [introDone, setIntroDone] = useState(false);

  const cast = useMemo(() => indexCast(snap?.cast ?? []), [snap?.cast]);
  const clues = useMemo(() => Object.fromEntries((snap?.clues ?? []).map((c) => [c.id, c])), [snap?.clues]);
  const syncMode: VoiceSync["mode"] = voice.mode === "sim" ? "sim" : voice.mode === "live" || snap?.session.call_active ? "lead" : "off";
  const voiceSync = useMemo<VoiceSync>(
    () => ({ mode: syncMode, speechProgress: voice.speechProgress, leadMs: PHONE_TTS_START_MS }),
    [syncMode, voice.speechProgress]
  );
  const thread: OfficerId = watch ?? focus;

  const command = useCallback(
    async (cmd: UiCommand): Promise<boolean> => {
      try {
        await api.command(sid, token, cmd);
        return true;
      } catch (err) {
        push(errorMessage(err), "error");
        return false;
      }
    },
    [push, sid, token]
  );

  // ---- notices ------------------------------------------------------------------------------------------------------
  const { notice: voiceNotice, clearNotice } = voice;
  useEffect(() => {
    if (!voiceNotice) return;
    push(voiceNotice, "warn");
    clearNotice();
  }, [push, voiceNotice, clearNotice]);

  const seenContradictions = useRef<number | null>(null);
  useEffect(() => {
    const list = snap?.contradictions ?? [];
    if (seenContradictions.current === null) {
      seenContradictions.current = list.length;
      return;
    }
    if (list.length > seenContradictions.current) {
      const latest = list[list.length - 1];
      push(`Contradiction: ${firstNameOf(cast, latest.speaker_id)}'s story doesn't hold. ${latest.explanation}`, "warn");
    }
    seenContradictions.current = list.length;
  }, [snap?.contradictions, cast, push]);

  const seenTip = useRef<string | null | undefined>(undefined);
  useEffect(() => {
    const sent = snap?.tip?.sent_at ?? null;
    if (seenTip.current === undefined) {
      seenTip.current = sent;
      return;
    }
    if (sent && sent !== seenTip.current && !snap?.tip?.forwarded_at) {
      push(snap?.tip?.via === "sms" ? "An anonymous text just landed on your phone." : "An anonymous tip just came in.", "info");
    }
    seenTip.current = sent;
  }, [snap?.tip, push]);

  useEffect(() => {
    if (phase === "arrest") setWatch(null);
  }, [phase]);

  // ---- actions -------------------------------------------------------------------------------------------------------
  const listen = useCallback(
    (officer: OfficerId) => {
      setWatch(null);
      if (officer !== focus) void command({ type: "focus", officer });
    },
    [command, focus]
  );

  const watchThread = useCallback(
    (officer: OfficerId) => {
      setWatch(officer === focus ? null : officer);
      // Also patch live audio onto whichever officer's conversations the Chief clicks to watch.
      if (officer !== focus && phase !== "ended") void command({ type: "focus", officer });
    },
    [command, focus, phase]
  );

  const say = useCallback((text: string) => voice.say(text), [voice]);

  const start = useCallback(
    (text: string) => {
      if (voice.mode === "sim") voice.say(text);
      else void command({ type: "start", text });
    },
    [command, voice]
  );

  const callMe = useCallback(
    async (toNumber: string) => {
      try {
        const res = await api.callMe(sid, token, toNumber);
        push(res.mode === "live" ? `Calling ${toNumber}…` : "Twilio isn't configured here, so that call was only simulated.", res.mode === "live" ? "info" : "warn");
      } catch (err) {
        push(errorMessage(err), "error");
      }
    },
    [push, sid, token]
  );

  const guess = useCallback(
    (suspectId: string) => {
      if (phase === "closing") void command({ type: "guess", suspect_id: suspectId });
      else setGuessFor(suspectId);
    },
    [command, phase]
  );

  // ---- render --------------------------------------------------------------------------------------------------------
  if (fatal) {
    return (
      <div className="center-screen">
        <p className="error">{fatal}</p>
        <button type="button" className="btn btn-accent" onClick={onNewCase}>
          Back to the lobby
        </button>
      </div>
    );
  }
  if (!snap) {
    return (
      <div className="center-screen">
        <p className="muted">{warning ?? "Opening the case file…"}</p>
      </div>
    );
  }

  const outcome = snap.outcome;
  const speaking = new Set<string>();
  for (const o of snap.officers) {
    const line = latestLine(state, o.id);
    if (line && !line.done) speaking.add(line.speaker_id);
  }
  const canOrder = phase === "investigation";
  const canAsk = phase === "investigation" || phase === "closing";
  const canGuess = phase === "investigation" || phase === "closing";
  const guessTarget = guessFor
    ? snap.suspects.find((s) => s.id === guessFor) ?? snap.officers.find((o) => o.id === guessFor)
    : undefined;
  const freeOfficer = (): OfficerId =>
    snap.officers.find((o) => o.id !== "hero" && o.status === "idle")?.id ??
    snap.officers.find((o) => o.status === "idle")?.id ??
    (activeScene(state, "meera") ? "kabir" : "meera");

  return (
    <VoiceSyncContext.Provider value={voiceSync}>
    <div className="app">
      <TopBar snap={snap} elapsed={elapsedSeconds(state, now)} link={link} voice={voice} onHelp={() => setHelpOpen(true)} onLeave={onLeave} />

      {phase === "briefing" && !introDone ? (
        <IntroVideo
          chiefName={snap.session.chief_name}
          address={snap.session.address}
          caseTitle={snap.session.case_title}
          onComplete={() => {
            setIntroDone(true);
            // If Twilio live browser calling isn't configured, jump straight into browser voices so callers hear NPCs right away.
            if (!health?.live_ready) voice.connectSim();
          }}
        />
      ) : phase === "briefing" ? (
        <BriefingView
          snap={snap}
          cast={cast}
          voiceMode={voice.mode}
          liveAvailable={voice.liveAvailable}
          twilioConfigured={!!health?.twilio_configured}
          phoneNumber={health?.phone_number ?? ""}
          mic={voice.mic}
          onListen={voice.connectSim}
          onLive={() => void voice.connectLive()}
          onCallMe={callMe}
          onStart={start}
        />
      ) : outcome && !review ? (
        <VerdictPage
          snap={snap}
          outcome={outcome}
          state={state}
          cast={cast}
          sid={sid}
          token={token}
          onReview={() => setReview(true)}
          onNewCase={onNewCase}
        />
      ) : (
        <main className="board-layout">
          <aside className="col-squad" aria-label="Your squad">
            {snap.officers.map((o) => (
              <OfficerCard
                key={o.id}
                officer={o}
                cast={cast}
                latest={latestLine(state, o.id)}
                thinking={state.thinking[o.id] ?? null}
                watching={thread === o.id}
                canOrder={canOrder}
                canAsk={canAsk}
                canGuess={canGuess}
                onWatch={() => watchThread(o.id)}
                onListen={() => listen(o.id)}
                onOrder={() => setOrder({ mode: "order", officer: o.id })}
                onAsk={() => setOrder({ mode: "ask", officer: o.id })}
                onGuess={() => guess(o.id)}
              />
            ))}
          </aside>

          <section className="col-stage">
            {outcome && review && (
              <div className="notice">
                The case is closed.{" "}
                <button type="button" className="btn btn-small btn-accent" onClick={() => setReview(false)}>
                  See the verdict
                </button>
              </div>
            )}
            <div className="suspect-strip" aria-label="Suspects" style={{ "--n": snap.suspects.length } as CSSProperties}>
              {snap.suspects.map((s) => (
                <SuspectCard
                  key={s.id}
                  suspect={s}
                  cast={cast}
                  speaking={speaking.has(s.id)}
                  canGuess={canGuess}
                  canOrder={canOrder}
                  onGuess={() => guess(s.id)}
                  onOrder={() => setOrder({ mode: "order", target: s.id, officer: freeOfficer() })}
                />
              ))}
            </div>
            <ClosingBanner
              phase={phase}
              address={snap.session.address}
              reason={snap.session.closing?.reason ?? null}
              secondsLeft={closingSecondsLeft(state, now)}
              paused={snap.session.paused}
              guess={snap.guess}
              suspects={snap.suspects}
              officers={snap.officers}
              onProceed={() => void command({ type: "proceed" })}
              onGuess={(id) => void command({ type: "guess", suspect_id: id })}
            />
            {snap.session.paused && phase === "investigation" && (
              <div className="notice notice-paused">
                <Pause size={16} /> The investigation is paused.
                <button type="button" className="btn btn-small" onClick={() => void command({ type: "resume" })}>
                  <Play size={14} /> Resume
                </button>
              </div>
            )}
            <StagePanel
              thread={thread}
              scenes={scenesOf(state, thread)}
              cast={cast}
              clues={clues}
              thinking={state.thinking[thread] ?? null}
              focus={focus}
              phase={phase}
              voiceOn={voice.mode === "sim" || voice.mode === "live" || snap.session.call_active}
              onListen={listen}
            />
            <CommandBar
              phase={phase}
              paused={snap.session.paused}
              mic={voice.mic}
              onSay={say}
              onOrder={() => setOrder({ mode: "order", officer: thread })}
              onStatus={() => void command({ type: "status", officer: "hero", text: "Status update?" })}
              onWrapUp={() => void command({ type: "wrap_up" })}
              onProceed={() => void command({ type: "proceed" })}
              onPause={(p) => void command({ type: p ? "pause" : "resume" })}
            />
          </section>

          <aside className="col-case">
            <RadioPanel lines={state.radio} cast={cast} tip={snap.tip} phase={phase} onForwardTip={() => void command({ type: "forward_tip" })} />
            <EvidenceBoard clues={snap.clues} contradictions={snap.contradictions} cast={cast} fresh={state.fresh} vault={snap.vault} />
          </aside>
        </main>
      )}

      <OrderDialog
        preset={order}
        officers={snap.officers}
        suspects={snap.suspects}
        experts={snap.experts}
        onClose={() => setOrder(null)}
        onSubmit={command}
      />
      <HelpDialog open={helpOpen} snap={snap} onClose={() => setHelpOpen(false)} />
      <Modal
        open={!!guessTarget}
        kicker="Your call"
        title={guessTarget ? `Lock in ${guessTarget.name}?` : ""}
        onClose={() => setGuessFor(null)}
        footer={
          <>
            <button type="button" className="btn btn-ghost" onClick={() => setGuessFor(null)}>
              Not yet
            </button>
            <button
              type="button"
              className="btn btn-accent"
              onClick={() => {
                if (guessTarget) void command({ type: "guess", suspect_id: guessTarget.id });
                setGuessFor(null);
              }}
            >
              <Crosshair size={16} /> Lock it in
            </button>
          </>
        }
      >
        <p>
          The earlier you make the right call, the higher you score. You can change your mind until Aryan makes the arrest, but the
          score counts from your final call.
        </p>
      </Modal>
      <Toasts toasts={toasts} onDismiss={dismiss} />
    </div>
    </VoiceSyncContext.Provider>
  );
}
