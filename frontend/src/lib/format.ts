import type { CastMember, ClueView } from "../types";

export function cx(...classes: (string | false | null | undefined)[]): string {
  return classes.filter(Boolean).join(" ");
}

export function formatElapsed(totalSeconds: number): string {
  const s = Math.max(0, Math.floor(totalSeconds));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const sec = s % 60;
  const mm = String(m).padStart(2, "0");
  const ss = String(sec).padStart(2, "0");
  return h > 0 ? `${h}:${mm}:${ss}` : `${mm}:${ss}`;
}

/** Local wall-clock time for a server ISO timestamp. */
export function clockTime(iso: string | null | undefined): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

/** Local wall-clock time with seconds for clear conversation & subtitle timestamps. */
export function clockTimeWithSeconds(iso: string | null | undefined): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

/** Readable start–end timestamp range for a scene card (with duration when closed). */
export function sceneTimeRange(startedAt: string | null | undefined, endedAt: string | null | undefined, live: boolean): string {
  const start = clockTimeWithSeconds(startedAt);
  if (!start) return "";
  if (live || !endedAt) return `Started ${start}`;
  const end = clockTimeWithSeconds(endedAt);
  const sMs = startedAt ? new Date(startedAt).getTime() : NaN;
  const eMs = new Date(endedAt).getTime();
  if (!Number.isNaN(sMs) && !Number.isNaN(eMs) && eMs >= sMs) {
    const secs = Math.round((eMs - sMs) / 1000);
    const dur = secs >= 60 ? `${Math.floor(secs / 60)}m ${secs % 60}s` : `${secs}s`;
    return `${start} – ${end} · ${dur}`;
  }
  return `${start} – ${end}`;
}

export type CastIndex = Record<string, CastMember>;

export function indexCast(cast: CastMember[]): CastIndex {
  const out: CastIndex = {};
  for (const member of cast) out[member.id] = member;
  return out;
}

export function firstNameOf(cast: CastIndex, id: string | null | undefined, fallback = "someone"): string {
  if (!id) return fallback;
  return cast[id]?.first_name ?? id;
}

export function nameOf(cast: CastIndex, id: string | null | undefined, fallback = "someone"): string {
  if (!id) return fallback;
  return cast[id]?.name ?? id;
}

export function colorOf(cast: CastIndex, id: string | null | undefined, fallback = "#cccccc"): string {
  if (!id) return fallback;
  return cast[id]?.color ?? fallback;
}

/** "#e58fb1" -> "rgba(229, 143, 177, a)" for glows and tints. */
export function tint(hex: string, alpha: number): string {
  const m = /^#?([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/i.exec(hex.trim());
  if (!m) return `rgba(200, 200, 200, ${alpha})`;
  return `rgba(${parseInt(m[1], 16)}, ${parseInt(m[2], 16)}, ${parseInt(m[3], 16)}, ${alpha})`;
}

/** Two-letter avatar initials ("Inspector Meera Iyer" -> "MI", "Control Room" -> "CR"). */
export function initials(name: string): string {
  const titles = new Set(["inspector", "sub-inspector", "si", "dr.", "dr", "mr.", "mrs.", "ms.", "dcp", "acp", "constable", "officer"]);
  const words = name.split(/\s+/).filter((w) => w && !titles.has(w.toLowerCase()));
  const picked = words.length >= 2 ? [words[0], words[words.length - 1]] : words.slice(0, 1);
  return picked.map((w) => w[0]?.toUpperCase() ?? "").join("") || "?";
}

/** Story times run through the night: 18:00 sorts before 02:00. */
export function storyTimeKey(time: string | null | undefined): number {
  if (!time) return 99;
  const [h, m] = time.split(":").map((x) => parseInt(x, 10));
  if (Number.isNaN(h)) return 99;
  return (h >= 12 ? h : h + 24) + (Number.isNaN(m) ? 0 : m / 60);
}

/** Where a clue came from, from the Chief's point of view. */
export function sourceLabel(clue: ClueView, cast: CastIndex): string {
  const by = firstNameOf(cast, clue.found_by, "the squad");
  const origin = clue.origin && clue.origin !== clue.found_by ? firstNameOf(cast, clue.origin, "") : "";
  switch (clue.source_kind) {
    case "briefing":
      return "Case briefing";
    case "heard":
      return origin ? `${by} heard it from ${origin}` : `${by} heard it`;
    case "report":
      return origin ? `${origin} reported it` : `Reported to ${by}`;
    case "whisper":
      return origin ? `${origin} radioed it in` : "Radioed in";
    case "assignment":
      return `Aryan briefed ${by}`;
    case "chief":
      return "You passed it on";
    case "sms":
      return "Anonymous tip";
    case "vault":
      return "DVR archive";
    default:
      return clue.source_kind;
  }
}

export const CATEGORY_LABELS: Record<string, string> = {
  timeline: "Timeline",
  means: "Means",
  opportunity: "Opportunity",
  motive: "Motive",
  access: "Access",
  identity: "Identity",
  alibi: "Alibi",
  misc: "Other",
  statement: "Statement",
};

export const TACTIC_LABELS: Record<string, string> = {
  empathy: "Go gently",
  rapport: "Build rapport",
  pressure: "Lean on them",
  evidence: "Confront with evidence",
};

export const SCENE_LABELS: Record<string, string> = {
  interrogation: "Interrogation",
  consult: "Consultation",
  radio: "Radio",
  plan: "Planning",
  report: "Report",
  vault: "Archive",
  arrest: "The arrest",
  chief: "Your channel",
};

export function humanize(value: string): string {
  return value.replace(/_/g, " ");
}

export function percent(value: number | null | undefined): number {
  if (value === null || value === undefined || Number.isNaN(value)) return 0;
  return Math.round(Math.max(0, Math.min(1, value)) * 100);
}
