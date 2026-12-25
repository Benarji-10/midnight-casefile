// Browser speechSynthesis voice casting for the simulator: one distinct, stable voice per character.
import type { SimVoice } from "../types";

type Gender = "female" | "male";

const FEMALE_NAMES = [
  "zira", "aria", "jenny", "heera", "neerja", "hazel", "susan", "libby", "sonia", "maisie", "natasha", "clara",
  "samantha", "karen", "moira", "tessa", "veena", "fiona", "victoria", "allison", "ava", "serena", "kate", "emma",
  "olivia", "amy", "joanna", "kendra", "kimberly", "salli", "ivy", "raveena", "aditi", "kajal", "priya", "isha",
  "michelle", "elizabeth", "nancy", "jane", "sara", "catherine", "shelley", "sandy", "flo", "ana", "emily", "zoe",
  "linda", "heather", "swara", "kalpana", "ananya", "aashi", "neha", "jessa", "ashley", "cora", "monica", "nova",
];

const MALE_NAMES = [
  "david", "mark", "guy", "ravi", "prabhat", "george", "ryan", "thomas", "william", "daniel", "alex", "fred", "tom",
  "oliver", "arthur", "rishi", "aaron", "gordon", "lee", "james", "matthew", "brian", "joey", "justin", "kevin",
  "russell", "eric", "christopher", "roger", "steffan", "andrew", "brandon", "liam", "connor", "mitchell", "hemant",
  "madhur", "kunal", "rehaan", "aarav", "arjun", "davis", "tony", "jason", "reed", "ralph", "rocko", "grandpa",
];

const ALWAYS_FEMALE = ["google us english", "google uk english female", "google english (india)"];
const ALWAYS_MALE = ["google uk english male"];

export function guessGender(voiceName: string): Gender | null {
  const name = voiceName.toLowerCase();
  if (/\bfemale\b|\bwoman\b/.test(name)) return "female";
  if (/\bmale\b|\bman\b/.test(name)) return "male";
  if (ALWAYS_MALE.some((n) => name.includes(n))) return "male";
  if (ALWAYS_FEMALE.some((n) => name.includes(n))) return "female";
  const words = name.split(/[^a-z]+/).filter(Boolean);
  if (words.some((w) => FEMALE_NAMES.includes(w))) return "female";
  if (words.some((w) => MALE_NAMES.includes(w))) return "male";
  return null;
}

const normLang = (lang: string) => lang.replace("_", "-").toLowerCase();
const baseLang = (lang: string) => normLang(lang).split("-")[0];

let cachedVoices: SpeechSynthesisVoice[] = [];
const assigned = new Map<string, string>();
const reuseIndex = new Map<string, number>();
const usage = new Map<string, number>();

export function speechSupported(): boolean {
  return typeof window !== "undefined" && "speechSynthesis" in window && "SpeechSynthesisUtterance" in window;
}

function refreshVoices(): SpeechSynthesisVoice[] {
  if (!speechSupported()) return [];
  const list = window.speechSynthesis.getVoices();
  if (list.length) cachedVoices = list;
  return cachedVoices;
}

/** Voices load asynchronously in Chrome; ask early so they are ready by the first line. */
export function warmUpVoices(): void {
  if (!speechSupported()) return;
  refreshVoices();
  window.speechSynthesis.addEventListener("voiceschanged", () => {
    refreshVoices();
    for (const [speaker, uri] of assigned) {
      if (!cachedVoices.some((v) => v.voiceURI === uri)) {
        assigned.delete(speaker);
        reuseIndex.delete(speaker);
        usage.set(uri, Math.max(0, (usage.get(uri) ?? 1) - 1));
      }
    }
  });
}

function scoreVoice(voice: SpeechSynthesisVoice, spec: SimVoice): number {
  const gender = guessGender(voice.name);
  const genderScore = gender === spec.gender ? 12 : gender === null ? 4 : 0;
  const exactLang = normLang(voice.lang) === normLang(spec.lang) ? 4 : 0;
  const used = usage.get(voice.voiceURI) ?? 0;
  const distinct = used === 0 ? 5 : -2 * used;
  const quality = /natural|neural|online|premium|enhanced/i.test(voice.name) ? 1.5 : 0;
  const local = voice.localService ? 0.5 : 0;
  return genderScore + exactLang + distinct + quality + local;
}

/** Picks (once) and returns the voice for a character: language first, then gender, then distinctness. */
export function voiceFor(speakerId: string, spec: SimVoice): { voice: SpeechSynthesisVoice | null; reuse: number } {
  const voices = refreshVoices();
  if (!voices.length) return { voice: null, reuse: 0 };
  const previous = assigned.get(speakerId);
  if (previous) {
    const voice = voices.find((v) => v.voiceURI === previous);
    if (voice) return { voice, reuse: reuseIndex.get(speakerId) ?? 0 };
  }
  const sameLanguage = voices.filter((v) => baseLang(v.lang) === baseLang(spec.lang));
  const pool = sameLanguage.length ? sameLanguage : voices;
  let best = pool[0];
  let bestScore = -Infinity;
  for (const voice of pool) {
    const score = scoreVoice(voice, spec);
    if (score > bestScore) {
      best = voice;
      bestScore = score;
    }
  }
  const reuse = usage.get(best.voiceURI) ?? 0;
  assigned.set(speakerId, best.voiceURI);
  reuseIndex.set(speakerId, reuse);
  usage.set(best.voiceURI, reuse + 1);
  return { voice: best, reuse };
}

const clamp = (value: number, min: number, max: number) => Math.min(max, Math.max(min, value));

/** Applies the character's voice, pitch and rate; characters sharing a voice get nudged pitches. */
export function castUtterance(utterance: SpeechSynthesisUtterance, speakerId: string, spec: SimVoice): void {
  const { voice, reuse } = voiceFor(speakerId, spec);
  if (voice) {
    utterance.voice = voice;
    utterance.lang = voice.lang;
  } else {
    utterance.lang = spec.lang || "en-US";
  }
  const shift = reuse === 0 ? 0 : (reuse % 2 === 1 ? 0.14 : -0.14) * Math.ceil(reuse / 2);
  utterance.pitch = clamp((spec.pitch || 1) + shift, 0.1, 2);
  utterance.rate = clamp(spec.rate || 1, 0.5, 2);
  utterance.volume = 1;
}

export function describeVoice(speakerId: string): string {
  const uri = assigned.get(speakerId);
  const voice = uri ? cachedVoices.find((v) => v.voiceURI === uri) : undefined;
  return voice ? `${voice.name} (${voice.lang})` : "browser default voice";
}

// ---- chunking & timing ------------------------------------------------------------------------------------

export interface SpeechChunk {
  text: string;
  /** Offset of `text` inside the full token, so boundary indexes map back to the token. */
  start: number;
}

const MAX_CHUNK = 190;

function splitLong(token: string, start: number, end: number, out: SpeechChunk[]): void {
  let cursor = start;
  while (end - cursor > MAX_CHUNK) {
    const slice = token.slice(cursor, cursor + MAX_CHUNK);
    let cut = Math.max(slice.lastIndexOf(", "), slice.lastIndexOf("; "), slice.lastIndexOf(": "), slice.lastIndexOf(" - "));
    if (cut < MAX_CHUNK / 3) cut = slice.lastIndexOf(" ");
    if (cut <= 0) cut = MAX_CHUNK;
    else cut += 1;
    const piece = token.slice(cursor, cursor + cut);
    const trimmed = piece.trim();
    if (trimmed) out.push({ text: trimmed, start: cursor + piece.indexOf(trimmed) });
    cursor += cut;
  }
  const rest = token.slice(cursor, end);
  const trimmed = rest.trim();
  if (trimmed) out.push({ text: trimmed, start: cursor + rest.indexOf(trimmed) });
}

/**
 * Splits a reply into sentence-sized chunks. Short utterances avoid Chrome's long-utterance cutoff and
 * give precise progress at every chunk boundary even when a voice never fires `boundary` events.
 */
export function chunkText(token: string): SpeechChunk[] {
  const sentences: SpeechChunk[] = [];
  const re = /[^.!?…]+(?:[.!?…]+["'”’)\]]*)?|[.!?…]+/g;
  let match: RegExpExecArray | null;
  while ((match = re.exec(token)) !== null) {
    const raw = match[0];
    const trimmed = raw.trim();
    if (!trimmed) continue;
    const start = match.index + raw.indexOf(trimmed);
    const previous = sentences[sentences.length - 1];
    if (previous && (trimmed.length < 14 || previous.text.length < 14)) {
      previous.text = token.slice(previous.start, start + trimmed.length);
    } else {
      sentences.push({ text: trimmed, start });
    }
  }
  const out: SpeechChunk[] = [];
  for (const s of sentences) {
    if (s.text.length > MAX_CHUNK) splitLong(token, s.start, s.start + s.text.length, out);
    else out.push(s);
  }
  if (!out.length && token.trim()) out.push({ text: token.trim(), start: token.indexOf(token.trim()) });
  return out;
}

/** Rough playback estimate matching the backend tracker (≈2.6 words/s at rate 1). */
export function estimateSpeechMs(text: string, rate = 1): number {
  const words = Math.max(1, text.trim().split(/\s+/).length);
  return (words / (2.6 * Math.max(0.5, rate))) * 1000 + 250;
}

/** Moves an index back to the start of the word it falls in. */
export function snapToWordStart(text: string, index: number): number {
  let i = Math.max(0, Math.min(index, text.length));
  if (i >= text.length) return text.length;
  while (i > 0 && !/\s/.test(text[i - 1])) i -= 1;
  return i;
}
