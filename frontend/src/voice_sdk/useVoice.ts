import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { Call, Device } from "@twilio/voice-sdk";
import { api, errorMessage, wsUrl } from "../api";
import type { SimServerFrame, SimTextFrame } from "../types";
import { castUtterance, chunkText, estimateSpeechMs, snapToWordStart, speechSupported, type SpeechChunk } from "./simVoices";

export type VoiceMode = "off" | "connecting" | "sim" | "live";

/** What the simulator is saying right now (drives captions, speaking pulses and barge-in). */
export interface NowSpeaking {
  itemId: string;
  speaker: string;
  speakerName: string;
  token: string;
  /** Characters already spoken (end of the current word when the voice reports boundaries). */
  spokenIndex: number;
  interruptible: boolean;
  silent: boolean;
}

interface PlayingItem {
  frame: SimTextFrame;
  chunks: SpeechChunk[];
  chunkIndex: number;
  startedAt: number;
  /** The part of the current chunk being played: absolute start index, text and local start time. */
  segStart: number;
  segText: string;
  segStartedAt: number;
  /** From `boundary` events: start of the word being spoken (barge-in prefix) and its end (captions). */
  wordStart: number | null;
  wordEnd: number | null;
  /** The voice engine has begun producing sound for the current chunk (`onstart`). */
  voiced: boolean;
  silent: boolean;
  utterance: SpeechSynthesisUtterance | null;
  timer: number | undefined;
}

export interface BargeCut {
  prefix: string;
  ms: number;
}

/** Where a line is in the browser's speech queue; lets the board type text in step with the voice. */
export interface SpeechProgress {
  state: "queued" | "playing" | "done" | "unknown";
  /** Characters spoken so far (only meaningful while `playing`). */
  index: number;
}

const FINISHED_MEMORY = 300;
const VOICE_START_GRACE_MS = 1500;

function firstWords(text: string, count = 1): string {
  return text.trim().split(/\s+/).slice(0, count).join(" ");
}

/**
 * Plays simulator text frames one at a time through speechSynthesis (or silently when muted), tracking how
 * much of each reply was actually heard so a barge-in can report the exact spoken prefix.
 */
class SpeechQueue {
  private queue: SimTextFrame[] = [];
  private playing: PlayingItem | null = null;
  private muted = false;
  private held = false;
  private ticker: number | undefined;
  private finished = new Set<string>();
  onDrained: (() => void) | null = null;
  /** Tells the server when a line starts and finishes being spoken, so it paces the show by the real voice. */
  report: ((itemId: string, state: "started" | "ended") => void) | null = null;

  constructor(private readonly notify: () => void) {}

  get queued(): number {
    return this.queue.length;
  }

  get busy(): boolean {
    return this.playing !== null || this.queue.length > 0;
  }

  get canBargeIn(): boolean {
    if (this.playing) return this.playing.frame.interruptible;
    return this.queue.length > 0 && this.queue[0].interruptible;
  }

  private spokenIndex(p: PlayingItem): number {
    const estimate = this.heardIndex(p);
    const spoken = p.wordEnd !== null && !p.silent ? Math.max(p.wordEnd, estimate) : estimate;
    return Math.min(p.frame.token.length, spoken);
  }

  private remember(itemId: string): void {
    this.finished.add(itemId);
    if (this.finished.size > FINISHED_MEMORY) this.finished.delete(this.finished.values().next().value as string);
  }

  progress(itemId: string): SpeechProgress {
    if (this.playing && this.playing.frame.item_id === itemId) return { state: "playing", index: this.spokenIndex(this.playing) };
    if (this.queue.some((f) => f.item_id === itemId)) return { state: "queued", index: 0 };
    if (this.finished.has(itemId)) return { state: "done", index: Number.MAX_SAFE_INTEGER };
    return { state: "unknown", index: 0 };
  }

  current(): NowSpeaking | null {
    const p = this.playing;
    if (!p) return null;
    return {
      itemId: p.frame.item_id,
      speaker: p.frame.speaker,
      speakerName: p.frame.speaker_name,
      token: p.frame.token,
      spokenIndex: this.spokenIndex(p),
      interruptible: p.frame.interruptible,
      silent: p.silent,
    };
  }

  enqueue(frame: SimTextFrame): void {
    const voice = frame.voice ?? { gender: "female", lang: "en-US", pitch: 1, rate: 1 };
    this.queue.push({ ...frame, voice, interruptible: frame.interruptible !== false });
    this.pump();
    this.notify();
  }

  setMuted(muted: boolean): void {
    if (this.muted === muted) return;
    this.muted = muted;
    const p = this.playing;
    if (p && muted && !p.silent) {
      // Keep the rest of the current chunk "playing" silently so the server's notion of heard text still holds.
      const heard = this.heardIndex(p);
      const chunk = p.chunks[p.chunkIndex];
      window.clearTimeout(p.timer);
      p.utterance = null;
      window.speechSynthesis.cancel();
      p.silent = true;
      if (chunk) {
        const end = chunk.start + chunk.text.length;
        p.segStart = Math.min(Math.max(heard, chunk.start), end);
        p.segText = p.frame.token.slice(p.segStart, end);
        p.segStartedAt = Date.now();
        p.timer = window.setTimeout(() => this.chunkDone(p, null), estimateSpeechMs(p.segText, p.frame.voice.rate));
      }
    }
    this.notify();
  }

  /** While the microphone listens we hold new speech so the recogniser does not hear the speakers. */
  setHeld(held: boolean): void {
    this.held = held;
    if (!held) this.pump();
  }

  /** Stops playback and drops the queue; returns what the hero heard of the interrupted reply. */
  bargeIn(): BargeCut | null {
    const p = this.playing;
    if (p) {
      if (!p.frame.interruptible) return null;
      const index = p.wordStart !== null && !p.silent ? p.wordStart : this.heardIndex(p);
      const prefix = p.frame.token.slice(0, index).trim() || firstWords(p.frame.token);
      const cut = { prefix, ms: Math.max(0, Date.now() - p.startedAt) };
      this.stopAll();
      return cut;
    }
    if (this.queue.length && this.queue[0].interruptible) {
      const cut = { prefix: firstWords(this.queue[0].token), ms: 0 };
      this.stopAll();
      return cut;
    }
    return null;
  }

  stopAll(): void {
    const p = this.playing;
    const dropped = [...this.queue];
    this.playing = null;
    this.queue = [];
    // Cut lines show their full text; the server learns of the cut through the interrupt frame or the closed socket.
    if (p) this.remember(p.frame.item_id);
    dropped.forEach((f) => this.remember(f.item_id));
    if (p) {
      window.clearTimeout(p.timer);
      p.utterance = null;
    }
    if (speechSupported()) window.speechSynthesis.cancel();
    this.stopTicker();
    this.notify();
  }

  private pump(): void {
    if (this.playing || this.held) return;
    const next = this.queue.shift();
    if (!next) return;
    const now = Date.now();
    const chunks = chunkText(next.token);
    this.playing = {
      frame: next,
      chunks,
      chunkIndex: 0,
      startedAt: now,
      segStart: 0,
      segText: "",
      segStartedAt: now,
      wordStart: null,
      wordEnd: null,
      voiced: false,
      silent: this.muted,
      utterance: null,
      timer: undefined,
    };
    this.report?.(next.item_id, "started");
    this.startTicker();
    this.playChunk(this.playing);
  }

  private playChunk(p: PlayingItem): void {
    if (this.playing !== p) return;
    const chunk = p.chunks[p.chunkIndex];
    if (!chunk) {
      this.finish(p);
      return;
    }
    p.segStart = chunk.start;
    p.segText = chunk.text;
    p.segStartedAt = Date.now();
    p.wordStart = null;
    p.wordEnd = null;
    p.voiced = false;
    p.silent = this.muted || !speechSupported();
    if (p.silent) {
      p.timer = window.setTimeout(() => this.chunkDone(p, null), estimateSpeechMs(chunk.text, p.frame.voice.rate));
      return;
    }
    const u = new SpeechSynthesisUtterance(chunk.text);
    castUtterance(u, p.frame.speaker, p.frame.voice);
    u.onstart = () => {
      if (this.playing === p && p.utterance === u) {
        p.segStartedAt = Date.now();
        p.voiced = true;
      }
    };
    u.onboundary = (ev) => {
      if (this.playing !== p || p.utterance !== u) return;
      if (ev.name && ev.name !== "word") return;
      const start = chunk.start + ev.charIndex;
      const length = ev.charLength || (/^\S+/.exec(p.frame.token.slice(start))?.[0].length ?? 0);
      p.wordStart = start;
      p.wordEnd = start + length;
      this.notify();
    };
    u.onend = () => this.chunkDone(p, u);
    u.onerror = () => this.chunkDone(p, u);
    p.utterance = u;
    // Watchdog: some engines never fire `end` (or drop the utterance entirely).
    p.timer = window.setTimeout(() => this.chunkDone(p, u), estimateSpeechMs(chunk.text, u.rate) * 2.5 + 4000);
    const synth = window.speechSynthesis;
    if (synth.paused) synth.resume();
    synth.speak(u);
  }

  private chunkDone(p: PlayingItem, u: SpeechSynthesisUtterance | null): void {
    if (this.playing !== p) return;
    if (u !== null && p.utterance !== u) return;
    window.clearTimeout(p.timer);
    p.utterance = null;
    p.chunkIndex += 1;
    this.playChunk(p);
  }

  private finish(p: PlayingItem): void {
    if (this.playing !== p) return;
    this.playing = null;
    this.remember(p.frame.item_id);
    this.stopTicker();
    this.report?.(p.frame.item_id, "ended");
    this.notify();
    this.pump();
    if (!this.busy && this.onDrained) this.onDrained();
  }

  /** Best estimate of how many characters of the token have been heard. */
  private heardIndex(p: PlayingItem): number {
    const token = p.frame.token;
    const chunk = p.chunks[p.chunkIndex];
    if (!chunk) return token.length;
    if (!p.silent && p.wordStart !== null) return p.wordStart;
    // Real voices take a moment to start: hold the text back until sound begins (or the engine never says so).
    if (!p.silent && !p.voiced && Date.now() - p.segStartedAt < VOICE_START_GRACE_MS) return chunk.start;
    const total = estimateSpeechMs(p.segText, p.frame.voice.rate);
    const fraction = Math.min(1, Math.max(0, (Date.now() - p.segStartedAt) / total));
    const index = p.segStart + Math.floor(fraction * p.segText.length);
    return fraction >= 1 ? index : snapToWordStart(token, index);
  }

  private startTicker(): void {
    if (this.ticker !== undefined) return;
    this.ticker = window.setInterval(() => this.notify(), 300);
  }

  private stopTicker(): void {
    window.clearInterval(this.ticker);
    this.ticker = undefined;
  }
}

// ---- Web Speech API (not in lib.dom) ------------------------------------------------------------------------

interface RecognitionAlternative {
  transcript: string;
}
interface RecognitionResult {
  readonly isFinal: boolean;
  readonly length: number;
  [index: number]: RecognitionAlternative;
}
interface RecognitionEvent {
  readonly resultIndex: number;
  readonly results: { readonly length: number; [index: number]: RecognitionResult };
}
interface Recognition {
  lang: string;
  interimResults: boolean;
  continuous: boolean;
  maxAlternatives: number;
  onresult: ((ev: RecognitionEvent) => void) | null;
  onerror: ((ev: { error: string }) => void) | null;
  onend: (() => void) | null;
  start(): void;
  stop(): void;
  abort(): void;
}
type RecognitionCtor = new () => Recognition;

function recognitionCtor(): RecognitionCtor | null {
  if (typeof window === "undefined") return null;
  const w = window as unknown as { SpeechRecognition?: RecognitionCtor; webkitSpeechRecognition?: RecognitionCtor };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null;
}

function recognitionLang(): string {
  const lang = typeof navigator !== "undefined" ? navigator.language : "";
  return lang && lang.toLowerCase().startsWith("en") ? lang : "en-US";
}

// ---- hook ---------------------------------------------------------------------------------------------------------

export interface MicHandle {
  supported: boolean;
  listening: boolean;
  interim: string;
  start: () => void;
  stop: () => void;
}

export interface VoiceHandle {
  mode: VoiceMode;
  liveAvailable: boolean;
  notice: string | null;
  clearNotice: () => void;
  /** Simulator: speakers muted (text keeps flowing). */
  audioMuted: boolean;
  setAudioMuted: (muted: boolean) => void;
  /** Live call: microphone muted. */
  micMuted: boolean;
  toggleMicMuted: () => void;
  nowSpeaking: NowSpeaking | null;
  /** Where a line is in the browser's speech queue (drives text that follows the voice). */
  speechProgress: (itemId: string) => SpeechProgress;
  queued: number;
  canBargeIn: boolean;
  /** The server closed the case and ended the call. */
  callEnded: boolean;
  connectSim: () => void;
  connectLive: () => Promise<void>;
  hangUp: () => void;
  say: (text: string) => void;
  /** Sends one or more keypad keys, in order, through the active transport. */
  sendDigits: (digits: string) => void;
  bargeIn: () => boolean;
  mic: MicHandle;
}

interface UseVoiceOptions {
  sid: string;
  token: string;
  liveReady: boolean;
}

/** Simulator (/ws/sim) and live (Twilio Voice SDK) transports behind one interface. */
export function useVoice({ sid, token, liveReady }: UseVoiceOptions): VoiceHandle {
  const [mode, setModeState] = useState<VoiceMode>("off");
  const modeRef = useRef<VoiceMode>("off");
  const [notice, setNotice] = useState<string | null>(null);
  const [audioMuted, setAudioMutedState] = useState(false);
  const [micMuted, setMicMuted] = useState(false);
  const [callEnded, setCallEnded] = useState(false);
  const [tick, setTick] = useState(0);
  const [listening, setListening] = useState(false);
  const [interim, setInterim] = useState("");

  const queueRef = useRef<SpeechQueue | null>(null);
  if (queueRef.current === null) queueRef.current = new SpeechQueue(() => setTick((t) => (t + 1) % 1_000_000));
  const queue = queueRef.current;

  const simRef = useRef<WebSocket | null>(null);
  const deviceRef = useRef<Device | null>(null);
  const callRef = useRef<Call | null>(null);
  const recRef = useRef<Recognition | null>(null);
  const endedRef = useRef(false);
  // Bumped by every live connect/hang-up so a slow token fetch cannot resurrect an abandoned call.
  const liveGenRef = useRef(0);

  const setMode = useCallback((next: VoiceMode) => {
    modeRef.current = next;
    setModeState(next);
  }, []);

  const simOpen = useCallback(() => simRef.current !== null && simRef.current.readyState === WebSocket.OPEN, []);

  const sendSim = useCallback((frame: Record<string, unknown>): boolean => {
    const ws = simRef.current;
    if (!ws || ws.readyState !== WebSocket.OPEN) return false;
    ws.send(JSON.stringify(frame));
    return true;
  }, []);

  const bargeIn = useCallback((): boolean => {
    if (!simOpen()) return false;
    const cut = queue.bargeIn();
    if (!cut) return false;
    sendSim({ type: "interrupt", utteranceUntilInterrupt: cut.prefix, durationUntilInterruptMs: cut.ms });
    return true;
  }, [queue, sendSim, simOpen]);

  const destroyDevice = useCallback(() => {
    const device = deviceRef.current;
    deviceRef.current = null;
    if (device) {
      try {
        device.destroy();
      } catch {
        // already torn down
      }
    }
  }, []);

  const hangUpLive = useCallback(() => {
    liveGenRef.current += 1;
    const call = callRef.current;
    callRef.current = null;
    if (call) {
      try {
        call.disconnect();
      } catch {
        // already disconnected
      }
    }
    destroyDevice();
    setMicMuted(false);
  }, [destroyDevice]);

  const closeSim = useCallback(() => {
    const ws = simRef.current;
    simRef.current = null;
    queue.onDrained = null;
    queue.report = null;
    if (ws) {
      try {
        ws.close(1000, "hangup");
      } catch {
        // ignore
      }
    }
    queue.stopAll();
  }, [queue]);

  const stopMic = useCallback(() => {
    const rec = recRef.current;
    if (rec) {
      try {
        rec.abort();
      } catch {
        // ignore
      }
    }
  }, []);

  const connectSim = useCallback(() => {
    const existing = simRef.current;
    if (existing && (existing.readyState === WebSocket.CONNECTING || existing.readyState === WebSocket.OPEN)) return;
    hangUpLive();
    setNotice(null);
    setCallEnded(false);
    endedRef.current = false;
    setMode("connecting");
    const ws = new WebSocket(wsUrl(`/ws/sim/${encodeURIComponent(sid)}`, { token }));
    simRef.current = ws;
    ws.onopen = () => {
      if (simRef.current !== ws) return;
      queue.report = (itemId, state) => sendSim({ type: "played", item_id: itemId, state });
      ws.send(JSON.stringify({ type: "setup", callSid: `SIM-${Date.now()}`, playbackAcks: true }));
      setMode("sim");
    };
    ws.onmessage = (ev) => {
      if (simRef.current !== ws) return;
      let frame: SimServerFrame;
      try {
        frame = JSON.parse(String(ev.data)) as SimServerFrame;
      } catch {
        return;
      }
      if (frame.type === "text" && typeof frame.token === "string") {
        queue.enqueue(frame);
      } else if (frame.type === "end") {
        endedRef.current = true;
        setCallEnded(true);
        queue.onDrained = () => {
          queue.onDrained = null;
          if (simRef.current === ws) {
            closeSim();
            setMode("off");
          }
        };
        if (!queue.busy) queue.onDrained();
      }
    };
    ws.onclose = (ev) => {
      if (simRef.current !== ws) return;
      simRef.current = null;
      queue.onDrained = null;
      queue.report = null;
      queue.stopAll();
      setMode("off");
      if (ev.code === 1008) setNotice("The simulator line was refused: this case file is no longer valid.");
      else if (!endedRef.current) setNotice("The simulator line dropped. Reconnect from the top bar.");
    };
  }, [closeSim, hangUpLive, queue, setMode, sid, token]);

  const fallbackToSim = useCallback(
    (message: string) => {
      setMode("off");
      connectSim();
      setNotice(message);
    },
    [connectSim, setMode]
  );

  const connectLive = useCallback(async () => {
    if (modeRef.current === "live" || (modeRef.current === "connecting" && (deviceRef.current || callRef.current))) return;
    closeSim();
    hangUpLive();
    const gen = liveGenRef.current;
    setNotice(null);
    setCallEnded(false);
    endedRef.current = false;
    setMode("connecting");
    let device: Device | null = null;
    try {
      const grant = await api.twilioToken(sid, token);
      if (gen !== liveGenRef.current) return;
      if (!grant.configured || !grant.token) throw new Error(grant.reason || "live calling is not configured");
      const { Device: TwilioDevice } = await import("@twilio/voice-sdk");
      if (gen !== liveGenRef.current) return;
      const created = new TwilioDevice(grant.token, { logLevel: 1 });
      device = created;
      deviceRef.current = created;
      created.on("tokenWillExpire", () => {
        api
          .twilioToken(sid, token)
          .then((fresh) => {
            if (fresh.token && deviceRef.current === created) created.updateToken(fresh.token);
          })
          .catch(() => undefined);
      });
      const call = await created.connect({ params: { sessionId: sid } });
      if (gen !== liveGenRef.current) {
        call.disconnect();
        created.destroy();
        return;
      }
      callRef.current = call;
      let accepted = false;
      const ended = () => {
        if (callRef.current !== call) return;
        callRef.current = null;
        destroyDevice();
        setMicMuted(false);
        setMode("off");
      };
      call.on("accept", () => {
        accepted = true;
        if (callRef.current === call) setMode("live");
      });
      call.on("disconnect", ended);
      call.on("cancel", ended);
      call.on("reject", ended);
      call.on("error", (err: { message?: string }) => {
        if (accepted) {
          setNotice(`Twilio call error: ${err?.message ?? "unknown error"}`);
          return;
        }
        if (callRef.current !== call) return;
        callRef.current = null;
        destroyDevice();
        fallbackToSim(`Live call failed (${err?.message ?? "error"}). Switched to the simulator.`);
      });
    } catch (err) {
      if (gen !== liveGenRef.current) {
        device?.destroy();
        return;
      }
      callRef.current = null;
      destroyDevice();
      fallbackToSim(`Live call unavailable: ${errorMessage(err)}. Switched to the simulator.`);
    }
  }, [closeSim, destroyDevice, fallbackToSim, hangUpLive, setMode, sid, token]);

  const hangUp = useCallback(() => {
    stopMic();
    closeSim();
    hangUpLive();
    setMode("off");
  }, [closeSim, hangUpLive, setMode, stopMic]);

  const say = useCallback(
    (text: string) => {
      const line = text.trim();
      if (!line) return;
      if (simOpen()) {
        bargeIn();
        sendSim({ type: "prompt", voicePrompt: line, last: true });
        return;
      }
      api.command(sid, token, { type: "say", text: line }).catch((err) => setNotice(errorMessage(err)));
    },
    [bargeIn, sendSim, sid, simOpen, token]
  );

  const sayRef = useRef(say);
  sayRef.current = say;

  const sendDigits = useCallback(
    (digits: string) => {
      const keys = digits.split("").filter((d) => /^[0-9*#]$/.test(d));
      if (!keys.length) return;
      const call = callRef.current;
      if (call && modeRef.current === "live") {
        call.sendDigits(keys.join(""));
        return;
      }
      if (simOpen()) {
        // Like ConversationRelay with interruptible="any": a key press cuts the current speech.
        bargeIn();
        for (const digit of keys) sendSim({ type: "dtmf", digit });
        return;
      }
      void (async () => {
        for (const digit of keys) {
          try {
            await api.command(sid, token, { type: "dtmf", digit });
          } catch (err) {
            setNotice(errorMessage(err));
            return;
          }
        }
      })();
    },
    [bargeIn, sendSim, sid, simOpen, token]
  );

  const startMic = useCallback(() => {
    const Ctor = recognitionCtor();
    if (!Ctor) {
      setNotice("Voice input needs Chrome or Edge. Type your line or tap a sample instead.");
      return;
    }
    if (recRef.current) return;
    bargeIn();
    queue.setHeld(true);
    const rec = new Ctor();
    rec.lang = recognitionLang();
    rec.interimResults = true;
    rec.continuous = false;
    rec.maxAlternatives = 1;
    let finalText = "";
    rec.onresult = (ev) => {
      let pending = "";
      for (let i = ev.resultIndex; i < ev.results.length; i += 1) {
        const result = ev.results[i];
        const transcript = result[0]?.transcript ?? "";
        if (result.isFinal) finalText += `${transcript} `;
        else pending += transcript;
      }
      setInterim(`${finalText}${pending}`.trim());
    };
    rec.onerror = (ev) => {
      if (ev.error !== "no-speech" && ev.error !== "aborted") setNotice(`Microphone: ${ev.error}`);
    };
    rec.onend = () => {
      recRef.current = null;
      setListening(false);
      setInterim("");
      const line = finalText.trim();
      if (line) sayRef.current(line);
      queue.setHeld(false);
    };
    recRef.current = rec;
    try {
      rec.start();
      setListening(true);
    } catch (err) {
      recRef.current = null;
      queue.setHeld(false);
      setNotice(`Microphone unavailable: ${errorMessage(err)}`);
    }
  }, [bargeIn, queue]);

  const finishMic = useCallback(() => {
    const rec = recRef.current;
    if (rec) {
      try {
        rec.stop();
      } catch {
        // ignore
      }
    }
  }, []);

  const setAudioMuted = useCallback(
    (muted: boolean) => {
      setAudioMutedState(muted);
      queue.setMuted(muted);
    },
    [queue]
  );

  const toggleMicMuted = useCallback(() => {
    setMicMuted((prev) => {
      const next = !prev;
      callRef.current?.mute(next);
      return next;
    });
  }, []);

  const clearNotice = useCallback(() => setNotice(null), []);

  useEffect(() => () => hangUp(), [hangUp]);

  const nowSpeaking = useMemo(() => queue.current(), [queue, tick]);
  const speechProgress = useCallback((itemId: string) => queue.progress(itemId), [queue]);

  const mic = useMemo<MicHandle>(
    () => ({ supported: recognitionCtor() !== null, listening, interim, start: startMic, stop: finishMic }),
    [finishMic, interim, listening, startMic]
  );

  return {
    mode,
    liveAvailable: liveReady,
    notice,
    clearNotice,
    audioMuted,
    setAudioMuted,
    micMuted,
    toggleMicMuted,
    nowSpeaking,
    speechProgress,
    queued: queue.queued,
    canBargeIn: mode === "sim" && queue.canBargeIn,
    callEnded,
    connectSim,
    connectLive,
    hangUp,
    say,
    sendDigits,
    bargeIn,
    mic,
  };
}
