-- Schema version 2 (PRAGMA user_version = 2). persistence/db.py rebuilds older databases.

CREATE TABLE IF NOT EXISTS case_files (
  id TEXT PRIMARY KEY,
  title TEXT NOT NULL,
  tagline TEXT NOT NULL DEFAULT '',
  source TEXT NOT NULL,
  theme TEXT NOT NULL DEFAULT '',
  case_json TEXT NOT NULL,
  meta_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
  id TEXT PRIMARY KEY,
  join_code TEXT UNIQUE NOT NULL,
  case_id TEXT NOT NULL,
  variant_id TEXT NOT NULL,
  seed INTEGER NOT NULL,
  chief_name TEXT NOT NULL,
  chief_address TEXT NOT NULL,
  phase TEXT NOT NULL DEFAULT 'briefing',
  focus_id TEXT NOT NULL DEFAULT 'hero',
  paused INTEGER NOT NULL DEFAULT 0,
  mode TEXT NOT NULL DEFAULT 'sim',
  call_sid TEXT,
  caller_number TEXT,
  sms_number TEXT,
  settings_json TEXT NOT NULL DEFAULT '{}',
  vault_json TEXT NOT NULL DEFAULT '{"visible":false,"attempts":0,"locked_until":null,"unlocked":false}',
  tip_json TEXT,
  guess_json TEXT,
  closing_json TEXT,
  outcome_json TEXT,
  started_g REAL,
  created_at TEXT NOT NULL,
  started_at TEXT,
  ended_at TEXT
);

CREATE TABLE IF NOT EXISTS character_state (
  session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
  character_id TEXT NOT NULL,
  stress REAL NOT NULL DEFAULT 0,
  trust REAL NOT NULL DEFAULT 0,
  lawyered_until REAL,
  active_lies_json TEXT NOT NULL DEFAULT '[]',
  broken_lies_json TEXT NOT NULL DEFAULT '[]',
  observed_json TEXT,
  last_active_g REAL,
  PRIMARY KEY (session_id, character_id)
);

-- A conversation is one scene on one officer's thread (or the Chief's radio channel).
CREATE TABLE IF NOT EXISTS conversations (
  id TEXT PRIMARY KEY,
  session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
  kind TEXT NOT NULL,
  thread_id TEXT NOT NULL,
  title TEXT NOT NULL DEFAULT '',
  participants_json TEXT NOT NULL,
  task_id TEXT,
  status TEXT NOT NULL,
  summary TEXT,
  started_at TEXT NOT NULL,
  ended_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_conv_session ON conversations(session_id, thread_id);

CREATE TABLE IF NOT EXISTS utterances (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
  conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
  seq INTEGER NOT NULL,
  speaker_id TEXT NOT NULL,
  addressee_id TEXT,
  kind TEXT NOT NULL,
  text_full TEXT NOT NULL,
  segments_json TEXT NOT NULL DEFAULT '[]',
  tactic TEXT,
  meta_json TEXT NOT NULL DEFAULT '{}',
  duration_s REAL,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_utt_conv ON utterances(conversation_id, seq);
CREATE INDEX IF NOT EXISTS idx_utt_session ON utterances(session_id, id);

CREATE TABLE IF NOT EXISTS memories (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
  owner_id TEXT NOT NULL,
  kind TEXT NOT NULL,
  content TEXT NOT NULL,
  counterpart_id TEXT,
  conversation_id TEXT,
  utterance_id INTEGER,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_mem_owner ON memories(session_id, owner_id, id);

CREATE TABLE IF NOT EXISTS knowledge (
  session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
  holder_id TEXT NOT NULL,
  item_id TEXT NOT NULL,
  item_type TEXT NOT NULL,
  source_kind TEXT NOT NULL,
  source_ref TEXT,
  speaker_id TEXT,
  learned_at TEXT NOT NULL,
  seq INTEGER NOT NULL,
  PRIMARY KEY (session_id, holder_id, item_id)
);

CREATE TABLE IF NOT EXISTS disclosures (
  session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
  npc_id TEXT NOT NULL,
  item_id TEXT NOT NULL,
  listener_id TEXT NOT NULL,
  utterance_id INTEGER,
  created_at TEXT NOT NULL,
  PRIMARY KEY (session_id, npc_id, item_id, listener_id)
);

-- An assignment for one officer, issued by Aryan's planner ('lead') or by the Chief ('chief').
CREATE TABLE IF NOT EXISTS tasks (
  id TEXT PRIMARY KEY,
  session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
  officer_id TEXT NOT NULL,
  type TEXT NOT NULL,
  source TEXT NOT NULL,
  spec_json TEXT NOT NULL,
  instruction_text TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL,
  result_json TEXT NOT NULL DEFAULT '{}',
  error TEXT,
  created_at TEXT NOT NULL,
  started_at TEXT,
  finished_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_tasks_session ON tasks(session_id, officer_id, status);

CREATE TABLE IF NOT EXISTS reports (
  id TEXT PRIMARY KEY,
  session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
  task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
  officer_id TEXT NOT NULL,
  report_json TEXT NOT NULL,
  status TEXT NOT NULL,
  created_at TEXT NOT NULL,
  delivered_at TEXT
);

CREATE TABLE IF NOT EXISTS guesses (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
  suspect_id TEXT NOT NULL,
  progress REAL NOT NULL,
  phase TEXT NOT NULL,
  at_g REAL NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS contradictions_found (
  session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
  contradiction_id TEXT NOT NULL,
  found_at TEXT NOT NULL,
  PRIMARY KEY (session_id, contradiction_id)
);

CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
  type TEXT NOT NULL,
  visibility TEXT NOT NULL,
  payload_json TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_events_session ON events(session_id, id);
