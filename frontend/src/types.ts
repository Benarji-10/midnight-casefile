// The v2 backend contract: api/http_routes.py, case_engine/projection.py and the events emitted by case_engine/show.py.

export type Gender = "female" | "male";

export interface SimVoice {
  gender: Gender;
  lang: string;
  pitch: number;
  rate: number;
}

// ---- REST ------------------------------------------------------------------------------------------------------------
export interface LlmInfo {
  provider: string;
  models: Record<string, string | null>;
  thinking: Record<string, string | null>;
}

export interface Health {
  ok: boolean;
  twilio_configured: boolean;
  voice_sdk_configured: boolean;
  public_url_ready: boolean;
  live_ready: boolean;
  voice_strategy: string;
  llm: LlmInfo;
  phone_number: string;
  cases: string[];
}

export interface ClassicCase {
  id: string;
  title: string;
  tagline: string;
  source: string;
  suspects: number;
  theme: string | null;
}

export interface GeneratedCase {
  id: string;
  title: string;
  tagline: string;
  source: string;
  theme: string | null;
  created_at: string;
  fallback: string | null;
}

export interface CaseLibrary {
  classic: ClassicCase[];
  generated: GeneratedCase[];
}

export interface GenerationJob {
  job_id: string;
  status: "running" | "done" | "failed";
  stage: string;
  case_id: string | null;
  title: string | null;
  tagline: string | null;
  fallback: string | null;
  reason: string | null;
  error: string | null;
  theme: string;
}

export interface CreateSessionRequest {
  case_id: string;
  chief_name: string;
  address: string;
  sms_number?: string;
}

export interface CreateSessionResponse {
  session_id: string;
  join_code: string;
  ui_token: string;
  snapshot: Snapshot;
}

export interface CallResponse {
  mode: "live" | "simulated";
  call_sid?: string;
  status?: string;
  to?: string;
  reason?: string;
}

export interface TwilioToken {
  configured: boolean;
  identity?: string;
  token?: string;
  reason?: string;
}

export interface CommandResult {
  accepted: boolean;
}

export type Tactic = "neutral" | "empathy" | "rapport" | "pressure" | "evidence" | "accusation" | "small_talk";

export type UiCommand =
  | { type: "say"; text: string }
  | { type: "dtmf"; digit: string }
  | { type: "start"; text?: string }
  | { type: "order"; officer: OfficerId; target: string; objective?: string; tactic?: Tactic | null; text?: string }
  | { type: "status"; officer?: OfficerId; text?: string }
  | { type: "question"; officer?: OfficerId; text: string }
  | { type: "focus"; officer: OfficerId }
  | { type: "guess"; suspect_id: string }
  | { type: "wrap_up" }
  | { type: "proceed" }
  | { type: "pause" }
  | { type: "resume" }
  | { type: "forward_tip" };

// ---- snapshot ----------------------------------------------------------------------------------------------------------
export type Phase = "briefing" | "investigation" | "closing" | "arrest" | "ended";
export type OfficerId = "hero" | "meera" | "kabir";
export type CharacterKind = "chief" | "lead" | "partner" | "suspect" | "precinct" | "control";

export interface SessionInfo {
  id: string;
  case_id: string;
  case_title: string;
  tagline: string;
  source: string;
  theme: string | null;
  setting: Record<string, string>;
  briefing: string;
  phase: Phase;
  focus: OfficerId;
  paused: boolean;
  held: boolean;
  mode: string | null;
  join_code: string;
  chief_name: string;
  address: string;
  call_active: boolean;
  elapsed_s: number;
  closing: { reason: string | null; deadline_in_s: number | null } | null;
}

export interface CastMember {
  id: string;
  name: string;
  first_name: string;
  role: string;
  kind: CharacterKind;
  dtmf: string | null;
  color: string;
  public: string;
  voice: SimVoice | null;
}

export interface QueuedOrder {
  id: string;
  label: string;
  source: string;
}

export interface OfficerView {
  id: OfficerId;
  name: string;
  first_name: string;
  role: string;
  color: string;
  status: "busy" | "idle";
  activity: string;
  target_id: string | null;
  scene_id: string | null;
  focus: boolean;
  dtmf: string | null;
  guessed?: boolean;
  queue: QueuedOrder[];
}

export interface SuspectView {
  id: string;
  name: string;
  first_name: string;
  role: string;
  public: string;
  dtmf: string | null;
  color: string;
  stress: number | null;
  trust: number | null;
  observed_at: string | null;
  statements: number;
  contradicted: boolean;
  broken: boolean;
  questioned: number;
  with_officer: string | null;
  guessed: boolean;
}

export interface ExpertView {
  id: string;
  name: string;
  first_name: string;
  role: string;
  public: string;
  color: string;
}

export type SceneKind = "interrogation" | "consult" | "radio" | "plan" | "report" | "vault" | "arrest" | "chief";

export interface SceneView {
  id: string;
  kind: SceneKind;
  thread_id: string;
  title: string;
  participants: string[];
  participant_names: string[];
  status: "active" | "closed";
  summary: string | null;
  task_id: string | null;
  started_at: string;
  ended_at: string | null;
}

export interface LineView {
  id: number;
  scene_id: string;
  thread_id: string;
  speaker_id: string;
  speaker_name: string;
  addressee_id: string | null;
  kind: string;
  text: string;
  tactic: string | null;
  emotion: string | null;
  refs: string[];
  duration_s: number | null;
  created_at: string;
}

export interface SceneWithLines extends SceneView {
  lines: LineView[];
}

export type ClueSource = "briefing" | "heard" | "report" | "whisper" | "assignment" | "chief" | "sms" | "vault" | string;

export interface ClueView {
  id: string;
  kind: "fact" | "evidence" | "claim";
  title: string;
  text: string;
  category: string;
  story_time: string | null;
  speaker: string | null;
  status: "open" | "contradicted" | "broken" | null;
  importance?: number;
  found_by: string;
  origin: string | null;
  source_kind: ClueSource;
  with_aryan: boolean;
  learned_at: string;
}

export interface ContradictionView {
  id: string;
  claim_id: string;
  claim_text: string;
  speaker_id: string;
  refuted_by: { id: string; title: string }[];
  severity: "hard" | "soft";
  explanation: string;
  found_at: string;
}

export interface TimelineEntry {
  item_id: string;
  time: string;
  title: string;
}

export interface VaultView {
  label: string;
  visible: boolean;
  unlocked: boolean;
}

export interface TipView {
  body: string;
  via: "sms" | "board";
  sms_status: string | null;
  sent_at: string;
  forwarded_at: string | null;
  forwarded_by: string | null;
}

export interface GuessView {
  suspect_id: string;
  name: string;
  progress: number | null;
  phase: Phase | null;
  locked_at: string | null;
}

export interface Pillar {
  id: string;
  label: string;
  established: boolean;
}

export interface Outcome {
  outcome: "correct_strong" | "correct_weak" | "wrong";
  accused_id: string;
  culprit_id: string;
  accused_name: string;
  culprit_name: string;
  pillars: Pillar[];
  established: number;
  required: number;
  guess: (GuessView & { correct: boolean }) | null;
  score: number;
  rank: "S" | "A" | "B" | "C" | "D" | "-";
  score_parts: { correct: number; early_bonus: number; before_closing: number };
  timeline_truth: { time: string; text: string }[];
  llm_usage: Record<string, number>;
}

export interface Snapshot {
  session: SessionInfo;
  cast: CastMember[];
  officers: OfficerView[];
  suspects: SuspectView[];
  experts: ExpertView[];
  scenes: SceneWithLines[];
  radio: LineView[];
  clues: ClueView[];
  contradictions: ContradictionView[];
  timeline: TimelineEntry[];
  vault: VaultView | null;
  tip: TipView | null;
  guess: GuessView | null;
  progress: number;
  outcome: Outcome | null;
}

export interface DirectorsCut {
  session_id: string;
  phase: Phase;
  culprit_id: string;
  culprit_name: string;
  pillars: Pillar[];
  timeline_truth: { time: string; text: string }[];
  outcome: Outcome | null;
  scenes: (SceneView & { lines: (LineView & { segments: unknown[]; meta: Record<string, unknown> | null })[] })[];
  tasks: {
    id: string;
    officer_id: string;
    source: string;
    type: string;
    status: string;
    instruction: string | null;
    spec: Record<string, unknown> | null;
    result: Record<string, unknown> | null;
    error: string | null;
  }[];
  guesses: { suspect_id: string; progress: number; phase: string; created_at?: string }[];
  llm_calls: Record<string, unknown>[];
  llm_usage: Record<string, number>;
}

// ---- live events (/ws/ui) -------------------------------------------------------------------------------------------
export type UiEvent = { at?: string } & (
  | { type: "snapshot"; snapshot: Snapshot }
  | { type: "line.started"; line: LineView; duration_s: number; audible: boolean }
  | { type: "line.finished"; line_id: number; scene_id: string; thread_id: string }
  | { type: "scene.started"; scene: SceneView }
  | { type: "scene.ended"; scene: SceneView }
  | { type: "thinking"; thread_id: string; speaker_id: string; on: boolean }
  | { type: "officer.updated"; officer: OfficerView }
  | { type: "suspect.updated"; suspect: SuspectView }
  | { type: "clue.added"; clue: ClueView }
  | { type: "clue.updated"; clue: ClueView }
  | { type: "claim.updated"; claim_id: string; status: "open" | "contradicted" | "broken" }
  | { type: "contradiction.found"; contradiction: ContradictionView }
  | { type: "progress.updated"; progress: number }
  | { type: "tip.received"; tip: TipView }
  | { type: "tip.forwarded"; tip: TipView }
  | { type: "guess.updated"; guess: GuessView | null }
  | { type: "focus.changed"; focus: OfficerId }
  | { type: "run.changed"; paused: boolean; held: boolean }
  | { type: "phase.changed"; phase: Phase; reason?: string }
  | { type: "closing.started"; reason: string; deadline_in_s: number }
  | { type: "game.ended"; outcome: Outcome }
  | { type: "call.status"; active: boolean; mode: string }
  | { type: "vault.updated"; vault: VaultView | null }
);

// ---- browser simulator line (/ws/sim) --------------------------------------------------------------------------------
export interface SimTextFrame {
  type: "text";
  token: string;
  last: boolean;
  interruptible: boolean;
  speaker: string;
  speaker_name: string;
  voice: SimVoice;
  item_id: string;
  thread: string;
}

export interface SimEndFrame {
  type: "end";
  handoffData?: string;
}

export type SimServerFrame = SimTextFrame | SimEndFrame;
