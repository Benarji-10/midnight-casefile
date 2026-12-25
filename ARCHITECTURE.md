# Midnight Casefile v2: Architecture and Implementation Guide

> **Status:** as built (v2). The backend, frontend and 81 automated tests are in this repository and pass.
> This document is written so a person or another LLM can understand, rebuild or extend the project without
> reading the whole codebase first. File paths are relative to `track_2/`.

## Contents
0. How to use this document
1. Product summary
2. Requirements and how they are met
3. Game design
4. System architecture
5. Case model
6. Case generation (LLM-written cases)
7. Knowledge, time and visibility
8. The investigation engine
9. Voice layer
10. LLM layer (Gemini 4 Hydrogen)
11. Persistence
12. API and protocols
13. Frontend
14. Configuration
15. Testing
16. Implementation plan (step by step)
17. Known limits and next steps

---

## 0. How to use this document

* **Code is the source of truth.** Each section names the module that implements it.
* **Vocabulary.** *Chief* = the player. *Squad / officers* = Aryan (lead), Meera and Kabir. *NPCs* = suspects and experts.
  A *scene* is one conversation (stored in `conversations`); a *line* is one utterance (stored in `utterances`).
  A *thread* is the stream of scenes that belongs to one officer (`hero`, `meera`, `kabir`) plus the Chief's own
  channel (`chief`).
* **Game time vs. real time.** Everything inside the story runs on a game clock (`case_engine/clock.py`).
  `GAME_TIME_SCALE` maps game seconds to real seconds (1.0 in production, 0.01 in tests).
* When extending, follow §16. Keep the invariants in §7.4.

---

## 1. Product summary

Midnight Casefile is a voice-first detective game built on Twilio ConversationRelay.

* **You are the Chief**, the commanding officer of Inspector **Aryan Sen**. You do not interrogate anyone yourself.
* At the start you give Aryan the word ("Aryan, take the case"). From then on the investigation runs **without you**:
  * **Aryan** (lead), his girlfriend **Inspector Meera Iyer** and his friend **Sub-Inspector Kabir Malhotra** pick
    their own leads, question suspects, consult experts (forensics, CCTV), radio each other, deliver reports to
    Aryan and confront liars with contradictions.
  * You **watch every conversation live as animated cards** and **listen** to one officer at a time (browser voices or
    a real phone call).
* At any moment you may step in:
  * **Orders**: "Meera, talk to Tara about the cameras, go easy on her."
  * **Questions**: "Kabir, what do you make of Rahul?", "Status?"
  * **Listening**: "Patch me into Meera."
  * **The tip**: forward an anonymous tip that arrives on your phone.
  * **Pause** and **resume** the investigation.
* Your goal is to **name the culprit** ("I think it's Nisha") before Aryan makes the arrest.
  * You can change your call until the arrest.
  * A correct call scores more the earlier you locked it in.
* **Cases are written by the LLM** (optionally from a theme you type), compiled into a strict case file, validated, and
  **simulated headlessly to prove they are solvable** before you get them. A hand-written classic case
  (`vault_breach`) and an offline sample case are always available.
* **Models.** All LLM roles default to **Gemini 4 Hydrogen** (`gemini-4-hydrogen`) with **high thinking**, the same
  `google-genai` integration style as Track 1. Without an API key, a deterministic mock provider plays every role,
  so the whole game works offline.

---

## 2. Requirements and how they are met

| # | Requirement | Where it is met |
|---|---|---|
| R1 | The user is a higher officer, not the hero; the investigation runs without them | `show.py` (Show), `crew.py` (Crew), `planner.py`; the crew starts on the Chief's first order and never waits for input |
| R2 | The LLM writes the crime | `case_engine/casegen/*`, `POST /api/cases/generate` |
| R3 | The user's intro tells Aryan to investigate | Briefing phase. Any speech/text except "pause" starts the case (`turn_analyzer.fast_path`), or the UI `start` command |
| R4 | The user observes/listens; mostly viewing animated cards | Frontend board (§13), `line.started` with real-time `duration_s` drives typewriter lines; audio follows the focused officer (§9.4) |
| R5 | The user may give tasks to the hero and friends on any topic | `order` intent (voice/text) or the Order dialog; Chief orders jump the queue and preempt the officer's current scene at the next turn (§8.2) |
| R6 | Officers converse with each other and with suspects; partners report to Aryan | Radio briefs (Aryan → partner), interviews, whispers (partner → Aryan mid-scene), reports (partner → Aryan), Aryan's asides to the Chief (§8.5) |
| R7 | The user can see the other officers' conversations as cards, or ask them what is happening | Squad cards with live captions + "Watch"; `question`/`status` intents answered on the Chief's radio channel |
| R8 | The user can guess who committed the crime | `guess` intent / "Make my call" / keypad `*` key `#`; changeable until the arrest; timed score (§3.6) |
| R9 | Use Gemini Hydrogen/Helium, as in Track 1 | `llm/gateway.py`: provider `gemini`, default model `gemini-4-hydrogen`, thinking level `high`; Helium works via `LLM_MODEL` (§10) |
| R10 | Twilio voice (phone and browser) | ConversationRelay TwiML + `/ws/relay`, Voice SDK token for browser calls, outbound "call me", inbound dial-in with join code, SMS tip (§9) |
| R11 | Nothing secret leaks to the browser before the end | `projection.py` is the only path to the UI; golden-path test asserts no culprit/secret ids in events before the confession |

Interpretation decisions (confirmed with the user):
* partners are visible as **live side cards**;
* guesses are **changeable with a timed score**;
* cases come from the **LLM with an optional theme, falling back to the classic case/sample**;
* voice works over **phone and browser**;
* the model is **"gemini hydrogen with high thinking"**, so `gemini-4-hydrogen` with `thinking_level=high`.

---

## 3. Game design

### 3.1 Cast (`backend/cases/squad.json` + the case file)
| id | Name | kind | Keypad | Role in play |
|---|---|---|---|---|
| `chief` | the player (e.g. "DCP Sharma") | chief | – | gives orders, asks questions, makes the call |
| `hero` | Inspector Aryan Sen | lead | 9 | leads; takes partners' reports; makes the arrest |
| `meera` | Inspector Meera Iyer | partner | 7 | empathetic interviewer (Aryan's girlfriend) |
| `kabir` | Sub-Inspector Kabir Malhotra | partner | 8 | records/CCTV/forensics liaison, presses hard (Aryan's friend) |
| `control` | Control Room | control | – | narrator/dispatcher on the Chief's channel |
| suspects | 2–4 per case | suspect | 1–4 (shuffled per generated case) | one is the culprit |
| experts | e.g. forensics, CCTV & records | precinct | – | give evidence; some results arrive after a delay |

The squad's personas live in `squad.json`, which holds these line pools:
* `start_line`, `chief_ack_lines`, `busy_ack`, `idle_line`;
* `report_acks` (Aryan);
* `take_lines` (partners).

The case file never redefines the squad.

### 3.2 Phases (`sessions.phase`)
```
briefing ──(Chief: "take the case")──▶ investigation ──(Aryan ready | time cap | leads exhausted | Chief: "wrap it up")──▶ closing
closing ──(Chief: "go ahead" | countdown ends)──▶ arrest ──(confession/denial, verdict)──▶ ended
```
* **briefing**: Aryan reads the briefing (TwiML welcome greeting on a call; a radio line in the browser). Nothing
  moves until the Chief speaks.
* **investigation**: the crew works; the Chief may interject at any time.
* **closing**: the squad finishes current scenes (bounded wait). Aryan then says he is ready, and a countdown
  (`GAME_CLOSING_WINDOW_S`, default 30 s) starts for the Chief to lock or change their call. Pause freezes the
  countdown.
* **arrest**: Aryan, Meera and Kabir confront the accused (the planner's `arrest_target`). A strong case gives an
  LLM-written confession, a weak case a denial, and a wrong suspect a wrong-accusation line.
* **ended**: verdict, score, the true timeline, then the Director's Cut unlocks. Control closes the call.

### 3.3 What the Chief sees and hears
* **Board**: three squad cards (activity, live caption, queued orders), suspect cards (observed stress/trust,
  "story contradicted/broken", who is with them now, your call), the main stage (the watched officer's scenes, lines
  typing at speech pace), the Chief's radio channel, and the evidence board (clues, contradictions, timeline).
* **Audio**: only lines on the **focused thread** (the officer you "listen to") and the **Chief's channel** are voiced;
  everything else is shown silently. Focus: "Patch me into Meera", the Listen button, or keys 7/8/9.

### 3.4 Chief controls
| Say / type | Button | Keypad | Effect |
|---|---|---|---|
| "Aryan, take the case." | Start the investigation | – | starts the investigation (briefing only) |
| "Meera, talk to Tara about the cameras. Go easy on her." | Order dialog / "Send someone" | – | order: officer, target, topics, tactic |
| "Status?" / "Kabir, how's it going?" | Status update | 0 | spoken status from that officer |
| "Aryan, what do you make of Rahul?" | Ask | – | question answered on the radio |
| "Patch me into Kabir." | Listen | 7/8/9 | change audio focus |
| "I think it's Nisha." | Make my call | `*`, key, `#` | lock/change your call |
| "Pass the tip to Aryan." | Pass it to Aryan | – | forward the anonymous tip |
| "Wrap it up." / "Go ahead." | Wrap it up / Go ahead | – | start closing / arrest now |
| "Pause." / "Resume." | Pause / Resume | `#` | freeze/unfreeze the investigation (and countdown) |
| – | – | 1–4 | Control reads that suspect's card |

### 3.5 The anonymous tip
When the team has learned the tip's prerequisite items (`game_rules.tip_due`), the tip is delivered to the Chief:
* by **SMS** if a number is known (the caller's number or the lobby's SMS number); otherwise
* to the board ("at the desk").

Control announces it. The Chief learns it (holder `chief`) and can forward it by voice, by button, or by an order that
references it. Otherwise Control forwards it after `GAME_TIP_FALLBACK_S` (180 s).

### 3.6 Scoring (`game_rules.score`)
* Correct final call: **50**.
* Early bonus: **+ round(40 × (1 − progress at lock))**.
* **+10** if locked during the investigation (before the closing window).
* Ranks: S ≥ 90, A ≥ 75, B ≥ 60, otherwise C. A wrong call is D (0); no call is "–".
* *Progress* = fraction of key items (importance ≥ 2, excluding `never`/briefing items) known by the team.
* Changing your call re-locks it at the current progress.

---

## 4. System architecture

### 4.1 Context
```
 Browser (React board) ──REST /api──────────────▶ FastAPI (backend/main.py)
        │  ▲ /ws/ui (projection events)                │
        │  └─────────────────────────────────────────── │  SessionRuntime per session ─▶ Show (single writer)
        │ /ws/sim (browser voices: text frames out,      │        ├─ Crew (3 workers) ─▶ OfficerGraph ─▶ SceneRunner ─▶ NpcAgent
        │          prompt/dtmf/interrupt in)             │        ├─ Planner (leads)       │
 Phone / Twilio Voice SDK ─▶ Twilio ConversationRelay ─▶ /ws/relay (same frames as /ws/sim)
                                                        │        └─ LLMGateway (Gemini) · SQLite (persistence/)
```

### 4.2 Repository layout
```
track_2/
  ARCHITECTURE.md  README.md  Dockerfile  render.yaml  start_local.ps1  docs/spike-notes.md
  backend/
    main.py  settings.py  pyproject.toml
    api/            http_routes.py  twiml_routes.py  ws_routes.py  auth.py
    voice_core/     twiml.py  relay_protocol.py  security.py  twilio_client.py  voice_sdk_token.py  barge_in.py  relay_ws.py
    persistence/    schema.sql  db.py  repo.py
    cases/          squad.json  vault_breach.json
    case_engine/
      models.py case_loader.py case_validator.py case_generator.py      # case model, loading, variants
      casegen/ blueprint.py compiler.py generator.py simulate.py samples/sangeet_necklace.json
      session_setup.py session_runtime.py deps.py events.py clock.py locks.py
      show.py crew.py planner.py officer_graph.py scene_runner.py stage.py audio.py
      npc_graph.py disclosure.py psych.py memory.py knowledge.py contradictions.py
      turn_analyzer.py dtmf.py templates.py voice_router.py game_rules.py projection.py
      llm/ gateway.py schemas.py mock.py prompts/*.md
    tests/          conftest.py test_*.py
    scripts/        voice_spike.py
  frontend/         Vite + React + TypeScript (src/…; see §13)
```

### 4.3 Runtime and concurrency model
* **One `SessionRuntime` per session** (`session_runtime.py`). It owns an `Inbox` (`events.py`) and a `Show`. The
  `Registry` loads sessions lazily, so a restarted server resumes them (`Show._resume`).
* **The Show is the single writer** of phase, focus, pause/hold and the Chief's channel. Everything external (speech,
  keypad, UI commands, timers, relay frames) is posted to the inbox and handled **sequentially** in `Show.run`.
* **The Crew runs three asyncio workers** (one per officer) that run scenes concurrently. Scenes call back into the Show
  through the `Stage` protocol (`stage.py`): `perform(line)`, `scene_started/ended`, `thinking`, `officer_changed`,
  `wait_running`, `winding_down`, `preempt_requested`.
* **The gate.** An `asyncio.Event` is open when the phase is investigation/closing/arrest, not paused and not held.
  Every non-Chief line waits on it, so pausing or holding freezes all scenes at the next line boundary.
* **Character locks** (`locks.py`). One officer at a time per NPC. `acquire` waits up to 30 game-s, otherwise the
  assignment is skipped.
* **Lookahead.** While one line is being performed, the next one is generated (LLM call in a task), so speech is
  continuous. In-world effects (knowledge, NPC state) are committed when a line is generated; UI clue events fire when
  it finishes playing.

### 4.4 Key flows (one sentence each)
* **Start**: Chief speaks → `ChiefSpeech` → hold → record the Chief's line → analyze → `start_case` → phase
  investigation, Aryan's start line, `crew.start()`.
* **Autonomous loop**: each worker waits on the gate.
  1. Aryan first delivers queued partner reports.
  2. The worker takes the next queued task (Chief orders first) or asks `planner.choose`.
  3. The task runs through `OfficerGraph` (brief → acquire → act → debrief).
* **Order**: intent `order` → `give_order` → task queued with source `chief`. The officer's current scene is
  preempted at the next turn, and the officer acks on the radio ("Wrapping up with Rahul; Tara is next").
* **Whisper**: during Aryan's interview, a suspect's claim contradicts something a partner knows → the partner radios it
  into Aryan's scene immediately.
* **Report**: a partner's findings → `Debrief` → `reports` row → Aryan's worker delivers it as a `report` scene on his
  thread ("Aryan, Meera here…" + Aryan's ack).
* **Closing → arrest → verdict**: see §8.8.

---

## 5. Case model (`case_engine/models.py`)

A `CaseFile` (JSON) contains:
* `id, title, tagline, source (classic|generated), theme`
* `setting`: `{location, night_of, crime_time, stolen_item | crime}`
* `briefing`: `{greeting, items}`. The greeting is Aryan speaking to `{address}`.
* `characters`: suspects and experts (`kind` suspect|precinct), each with:
  * `persona` (bio, speech style, `public` description, greetings, `wrong_accusation_line`, …);
  * `voice` (`sim` voice for the browser, ElevenLabs voice ids / language slot for Twilio);
  * `psych` (initial stress/trust, thresholds);
  * `knowledge` (rules: `item`, `level` free|guarded|secret|never, topics, `requires_broken`, `available_after_s`, …).
* `items`: facts/evidence with `kind`, `category` (timeline, means, motive, opportunity, identity, alibi, access, misc),
  `importance` 1–3, `story_time`, `board_title`, topics.
* `lies`: a speaker's false claim, what it `covers`, `on_break.reveals`, and conditions to break.
* `contradictions`: `claim` (a lie id) `refuted_by` items, `severity` hard|soft, `explanation`.
* `variants`:
  * `culprit`;
  * `pillars` (presence/means/identity/motive, each `any_of` item combos);
  * `required_pillars`;
  * `timeline_truth`;
  * `endings` (confession must-mention items, fallback lines, weak/wrong lines, wrap-up, Control close);
  * optional `tip` (`item`, `sms_body`, prerequisites).
* optional `vault` (a locked archive whose code halves are held by NPCs; an officer opens it when the code is known).

`LoadedCase` (built by `case_loader.load_case` / `load_any_case`) adds indexes and helpers:
* `hero`, `officers`, `partners`, `suspects`, `precinct`;
* `is_officer`, `is_npc`, `name_of`, `first_of`;
* `implicates[item] → {npc ids}`, built with `_naming_aliases` (first name, full name, multi-word aliases; never bare
  surnames);
* `interview_topics(cid)`, `topic_vocabulary`, `lies_by_speaker`, `label(id)`.

The validator (`case_validator.py`) enforces:
* exactly one `lead` officer `hero` with keypad 9;
* 2–4 suspects;
* officers hold no case knowledge;
* references resolve;
* every pillar is reachable.

`case_generator.py` picks the seeded variant and, when a vault exists and `GAME_RANDOMIZE_CODE` is on, randomizes its
code.

---

## 6. Case generation (`case_engine/casegen/`)

1. **Blueprint (LLM).** `generator.CaseGenerator.generate(theme, suspects)` calls the `casegen` role with the
   `Blueprint` schema (`blueprint.py`: setting, people, clues, lies, timeline, culprit, motive, tip) and the
   `case_blueprint_*` prompts. It uses `strict=True`, so failures raise instead of falling back to the mock.
2. **Compile.** `compiler.compile_blueprint(bp, squad, case_id, theme)` turns the loose blueprint into a strict
   `CaseFile`:
   * suspect keypad keys are shuffled per case id;
   * clue levels become knowledge rules (hidden/revealed → `secret` with `requires_broken`; guarded → trust 45 / stress
     60);
   * expert clues are free; the first expert clue in means/identity becomes available after 90 s;
   * the culprit's lie must be breakable, and the liar's first name and topics are wired into the clues that break it;
   * a guilt item with leak patterns is created;
   * pillars are single-clue combos with `required = min(3, n_pillars)` (at least 2);
   * the `{address}` greeting prefix is added;
   * the result is validated.

   `CompileError` explains what is wrong.
3. **Simulate.** `simulate.simulate_case` runs a headless investigation on an in-memory DB with a `ManualClock`, the
   mock LLM and auto-forwarded tip, for at most 45 scenes. The case must reach `case_ready`. The classic case solves in
   about 9 scenes and the sample in about 8, roughly 0.6 s each.
4. **Retry or fall back.** Compile errors or an unsolvable simulation are fed back to the model, for up to 2 attempts.
   After that the offline sample (`samples/sangeet_necklace.json`, a Jaipur wedding necklace theft) is used. With the
   mock provider the sample is used directly (`meta.fallback = "sample"`).
5. **Store.** The case is saved to `case_files`. Jobs (`CaseJobs`) run in the background, and the lobby polls
   `GET /api/cases/jobs/{id}` for `stage` text.

---

## 7. Knowledge, time and visibility

### 7.1 Holders and sources (`knowledge.py`, table `knowledge`)
* Holders are officers, NPCs and the Chief.
* Each learned item records `source_kind`:
  * `briefing`, `heard` (in a scene), `report`, `whisper`, `assignment` (Aryan briefing a partner);
  * `chief` (passed on by the Chief), `sms` (the tip), `vault`.
* **Team knowledge** = union of the three officers.
* **Pillars and arrest evidence** use **Aryan's** knowledge, so partners must report what they find.
* The UI shows each clue's source and a "not with Aryan yet" tag.

### 7.2 Lines and time
* `audio.AudioChannel.duration(text) = TTS_START_S + words / WORDS_PER_S` (game seconds).
* `Show.perform` emits `line.started` with `duration_s` in **real** seconds and `audible`, then waits for either:
  * the playback estimate, if the line is audible and a transport exists; or
  * a silent `clock.sleep` of the same length.

  It then waits `GAME_LINE_GAP_MS` and emits `line.finished`.

### 7.3 Commit at generation, show at performance
* `SceneRunner.commit` writes the utterance, memories, knowledge and disclosures when a line is generated (so the next
  line can be generated in parallel).
* The snapshot only includes lines whose `duration_s` is set, i.e. lines that have started playing; the Chief's own
  lines get 0.
* `clue.added` events fire after the line finishes.

### 7.4 Invariants (keep these when changing code)
1. `projection.py` is the **only** path from state to the browser. It never exposes:
   * the culprit, pillars or `never` items;
   * unspoken secrets or the true timeline;
   * the vault code (until it is spoken in-world).
2. Only the Show changes phase, focus, pause or hold. Scenes ask the Stage.
3. Every non-Chief line passes the gate. Chief-channel lines are ordered by chaining (`Show.radio` awaits the previous
   radio task).
4. Officers only cite items they know. NPC replies are filtered by the disclosure policy.
5. Generated cases must pass `validate` **and** the headless simulation before they are offered.

---

## 8. The investigation engine

### 8.1 Show (`show.py`)
* **`perform(line)`**:
  1. Wait on the gate (unless it is a Chief-channel line).
  2. Set `duration_s` and emit `line.started`.
  3. Play the audio if it is audible and a transport exists; otherwise sleep.
  4. Wait the gap, emit `line.finished`, then run `_after_line`:
     * `suspect.updated`;
     * `clue.added`/`clue.updated`;
     * `after_knowledge` (contradictions, claim status, vault visibility, `progress.updated`, `CaseCheck`).
* **`radio(speaker, text, kind)`** plays a line on the Chief's channel: always audible, never gated, played in order.
  **`record_chief(text)`** stores what the Chief said.
* **Holds**:
  * When the Chief speaks: hold → record → analyze → dispatch → release after the reply finishes (safety release after
    20 game-s).
  * Twilio barge-in (`Interrupt`) cuts audio and holds for 6 s.
* **`dispatch(intent)`** routes intents with phase rules (see §8.7):
  * in briefing, only `start_case`;
  * orders only in investigation;
  * anything in ended gets Control's "ended" line.

  UI commands for `order`/`status`/`question` are routed through `dispatch` too.
* **`officer_changed`** emits `officer.updated`. It also re-sends any suspect whose current interviewer changed, so
  "with Meera now" stays accurate.
* **Keypad**: `dtmf.DtmfMachine` (`7/8/9` focus, `0` status, `1–4` suspect card, `*` → suspect key → `#` confirm or
  `*` cancel, `#` alone pause/resume; select timeout 8 s, confirm 10 s).

### 8.2 Crew (`crew.py`)
* There is one worker per officer, and each officer has a task queue in the `tasks` table.
* `order()` queues a Chief task. If the officer is mid-assignment, it sets `preempt`, and `SceneRunner` ends the scene
  at the next turn boundary.
* Idle workers re-check every 8 game-s and post `CaseCheck`.
* `wind_down()` preempts everyone for closing. `wait_quiet()` waits (bounded, 45 s real) for scenes to finish.
  `stop()` cancels the workers.
* Aryan's worker delivers ready partner reports before taking new work (`deliver_report`).

### 8.3 Planner (`planner.py`)
* Builds **leads** from current knowledge, scored by priority:

  | Lead | When | Score |
  |---|---|---|
  | confront | a found contradiction whose claim still stands | 300 (+20 if hard); tactic rotates evidence → empathy → pressure, at most 3 confronts |
  | vault | the vault is visible and its code is known | 260 |
  | implicate | an item names an NPC who has not disclosed it | 200 + 15 × importance |
  | probe vault code | – | 170 |
  | interview | an unvisited suspect | 150 |
  | consult | an unvisited expert | 140 |
  | revisit | a pending/delayed result | 120 (after 60 s) |
  | soften | topics the NPC evaded | 95 − 15 × visits |
  | probe | topics nobody has asked about | 60 |

* `FIT` adds per-officer bonuses: Aryan confronts/implicates; Meera softens and confronts with empathy; Kabir consults,
  revisits, opens the vault and applies pressure.
* A target is skipped if it is locked or already queued for another officer. Visits are capped at 4.
* **`choose(officer)`**: the LLM (`planner` role, `PlanChoice` schema) picks among the top 3 leads and phrases Aryan's
  line. The mock picks the first.
* **`case_ready()`**: established pillars ≥ required, on Aryan's knowledge.
* **`waiting_on_time()`**: delayed results are still pending.
* **`suspicion()`** scores each suspect.
* **`arrest_target()`**: the culprit if at least max(2, required − 1) pillars are established; otherwise the
  most-suspected suspect. A weak case can therefore arrest the wrong person.

### 8.4 OfficerGraph (`officer_graph.py`, LangGraph)
Each assignment runs `brief → acquire → act → debrief`.
* **brief**:
  * Chief task: the officer learns any items the Chief referenced (source `chief`).
  * Aryan's own lead: a `plan` scene where Aryan tells the Chief his next move (kind `aside`).
  * Partner lead: a `radio` scene where Aryan briefs the partner and the partner answers with a take line.
* **acquire**: lock the target (wait up to 30 game-s); if it can't, the task is `skipped`.
* **act**: `SceneRunner.interview` (or the vault scene).
* **debrief**: a partner with findings writes a `Debrief` (headline, spoken report, hunch) into `reports`. The task
  result records findings, turns and how the scene ended.

### 8.5 SceneRunner (`scene_runner.py`)
* **`interview(task, officer, target, spec)`**:
  1. Opens an `interrogation` or `consult` scene, and the NPC greets.
  2. For each turn, up to `MAX_TURNS[kind]` capped by `GAME_SCENE_MAX_TURNS`:
     * the officer's question (`officer_turn` prompt, `OfficerTurn` schema: utterance, tactic, topics, referenced
       items, end flag) is committed and performed while the NPC's answer is generated;
     * the answer is committed (`commit_answer`: psych state, observed stress/trust, disclosures, findings) while the
       next question is generated;
     * an optional **whisper** follows.
  3. The scene stops on: refused, two dry turns, preempted, or max turns.
  4. A closing line, then, for Aryan's scenes with findings, an `aside` to the Chief.
* **`debrief()`** produces a partner's report (`Debrief`) or Aryan's aside.
* **`report_ack`**: Aryan's thanks lines.
* Whisper cooldown: 60 game-s per partner.
* `MAX_TURNS`: interview 6, confront 4, implicate 4, consult 4, revisit 3, soften 5, probe 4, chief 5.

### 8.6 NPC agent (`npc_graph.py`, `disclosure.py`, `psych.py`, `memory.py`)
* **Perception**: tactic, topics and referenced items.
* **Psych**: stress and trust move with the officer's style; confrontation spikes stress.
* **Disclosure** decides which items may be said:
  * free items need topic relevance;
  * guarded items open with trust or stress thresholds;
  * secret items need broken lies or time;
  * `never` items are never said.
* **Lies**: they double down until the conditions to break them are met, then break and reveal.
* The NPC LLM (`dialogue` role, `npc_system/user` prompts, `NpcReply` schema) phrases the permitted content.
* The NPC's memory includes what it said and heard.

### 8.7 Chief analyzer (`turn_analyzer.py`)
A regex **fast path** (no LLM) handles almost everything, checked in this order:
1. help;
2. briefing → start (anything but "pause");
3. closing → proceed;
4. pause/resume;
5. guess (exactly one named suspect + guess/guilt words, no task verb);
6. wrap up;
7. focus;
8. forward the tip (only when a tip is pending);
9. status (10 words or fewer);
10. order (task verb plus a vocative, an NPC or topics; the target is the first NPC named or the best topic match;
    tactic words: gentle → empathy, push/lean on → pressure, show/confront → evidence);
11. question.

Anything left goes to the LLM (`router` role, `ChiefIntent` schema), which `normalize` sanitizes.

### 8.8 Closing, arrest and verdict (`show.py`, `game_rules.py`)
* **`on_case_check`** begins closing when any of these is true:
  * `case_ready`;
  * the time cap `GAME_MAX_MINUTES` is reached;
  * the crew is exhausted (all idle, no options, not waiting on time).
* "Wrap it up" begins closing on the Chief's order.
* **`begin_closing`**: phase closing, unpause, `crew.wind_down`, then `_closing_flow`:
  1. wait for quiet;
  2. Aryan's closing line;
  3. `_arm_closing(window)`, which emits `closing.started` and schedules a `ClosingTimeout`.

  Pausing stores the remaining time and invalidates the timer; resuming re-arms it.
* **`proceed`** ("Go ahead"): Aryan's "Going in now" ack, then `start_arrest`.
* **`_arrest_flow`**:
  1. Stop the crew and open the `arrest` scene: Control narration, Aryan's accusation with the evidence he holds.
  2. The accused responds: an LLM confession (must mention the key facts; fallback lines exist) for a strong case, a
     denial for a weak one, or the wrong-accusation line.
  3. Wrap-up line.
  4. Verdict and score: `game.ended` (outcome, pillars, timeline truth, score parts, LLM usage).
  5. Control's closing line, then the `end` frame (hangs up the call).

---

## 9. Voice layer

### 9.1 TwiML (`api/twiml_routes.py`, `voice_core/twiml.py`)
* `POST /twiml/browser` (Voice SDK, `sessionId` parameter) and `POST /twiml/session/{sid}` (the outbound "call me")
  return `<Connect><ConversationRelay>` with:
  * `welcomeGreeting` = Aryan's briefing (or "welcome back" mid-case);
  * `dtmfDetection="true"`, interruptible speech;
  * `hints` (cast names);
  * language/voice config.

  `POST /twiml/relay-ended` handles the relay's action callback.
* `POST /twiml/inbound` gathers a 4-digit join code (3 attempts) and then connects the same relay.
* Twilio signatures are enforced when `TWILIO_VALIDATE_SIGNATURE=true` (HTTP and the relay WebSocket).

### 9.2 Relay frames (`api/ws_routes.py`, `voice_core/relay_protocol.py`)
* **Inbound**:
  * `setup` → `Setup` (the browser simulator adds `playbackAcks: true`);
  * `prompt` (final) → `ChiefSpeech`;
  * `dtmf` → `ChiefDtmf`;
  * `interrupt` → `Interrupt`;
  * `played {item_id, state: started|ended}` (simulator only) → `Show.on_played`;
  * `info`/`error`.
* **Outbound**: `text` (`last: true`), voice switches, and `end` (`handoffData`). `validate_outbound` rejects
  undocumented keys on the Twilio socket.
* `/ws/sim` is the browser simulator. It uses the same inbound frames, and outbound `text` frames carry extra fields:
  `speaker`, `speaker_name`, `voice` (gender/lang/pitch/rate for browser TTS), `item_id` and `thread`.

### 9.2a Keeping text and voice in step
* **Browser voices (exact).** With `playbackAcks`, the simulator reports when each line starts and finishes being
  spoken. `Show.perform` waits for that `ended` message (the estimate only bounds a lost ack at 3× + 15 s) instead
  of guessing, so lines never queue up behind slower speech. A barge-in, hang-up or shutdown releases the waiters.
  On screen, `LineText` types each audible line by the speech queue's real progress (word boundaries, held back until
  the engine's `onstart`), so text and voice start and end together (measured within about 50 ms).
* **Twilio calls (estimated).** ConversationRelay sends no "playback finished" message, so the server paces lines by
  `TTS_START_S + words / WORDS_PER_S`, and the board starts the text `TTS_START_S` after the audio is sent. If your
  voice speaks faster or slower, tune `WORDS_PER_S`.

### 9.3 Multiple voices (`voice_router.py`)
* `config_switch` (default) sends a voice-config frame whenever the speaker changes.
* `lang_slots` maps characters to language slots (fallback on config errors).
* The simulator strategy sends the browser voice spec instead.

### 9.4 What is audible
A line is voiced only if it is on the **focus thread** or the **Chief's channel** and a transport is attached (a Twilio
call or `/ws/sim`). Every other line is still shown with the same pacing.

### 9.5 SMS and calls (`voice_core/twilio_client.py`)
`send_sms` is used for the tip and `place_outbound_call` for "call me". Both are simulated when Twilio is not
configured, so the game still works.

---

## 10. LLM layer (`case_engine/llm/`)

### 10.1 Roles and models (`gateway.py`)
| Role | Used for | Model setting | Thinking setting |
|---|---|---|---|
| `dialogue` | officer questions, NPC replies, debriefs, confession | `LLM_MODEL_DIALOGUE` → `LLM_MODEL` → provider default | `LLM_THINKING_LEVEL` |
| `chat` | officers answering the Chief (priority) | as dialogue | `LLM_THINKING_LEVEL` |
| `planner` | picking the next lead | `LLM_MODEL_PLANNER` | `LLM_THINKING_LEVEL` |
| `router` | parsing the Chief when the fast path cannot (priority) | `LLM_MODEL_ROUTER` | `LLM_THINKING_ROUTER` or `LLM_THINKING_LEVEL` |
| `casegen` | writing case blueprints | `LLM_MODEL_CASEGEN` | `LLM_THINKING_CASEGEN` or `LLM_THINKING_LEVEL` |

* **Provider defaults**:
  * `gemini` → `gemini-4-hydrogen` (all roles);
  * `groq`, `openai` and `nvidia` are also supported, through OpenAI-compatible chat completions.
* **Gemini specifics** (`google-genai`, one cached async client):
  * `thinking_level` is sent per role. `clamp_thinking` maps `minimal` to `low` for Hydrogen, which rejects
    `minimal`; Helium accepts every level.
  * `max_output_tokens` is raised to a floor per level (minimal 2048, low 4096, medium 8192, high 16384,
    xhigh 32768), because thinking tokens count toward it.
  * temperature/top_p/top_k are not sent to Gemini 4 / Helium models.
  * `response_json_schema = Model.model_json_schema()` gives structured output.
  * If the model rejects thinking or the schema, the call is retried once without it.
* **Concurrency**: a `PriorityLimiter` (`LLM_MAX_CONCURRENCY`) lets `router`/`chat` calls jump the queue. There is a
  per-session call cap (`LLM_SESSION_CALL_CAP`). Usage is counted per session (`calls`, `input`, `output`, `thoughts`)
  and shown on the verdict page.
* **Failures**: any provider error falls back to the **mock** for that call, so the game never stalls. Case generation
  uses `strict=True` instead, so it can retry or use the sample, and the lobby shows the provider's own reason.
* **OpenAI-compatible providers (Groq, OpenAI, NVIDIA)**:
  * JSON mode only guarantees valid JSON, not field names, so every prompt spells out its JSON shape. The case
    blueprint prompt gets `blueprint_format_hint()` appended for these providers (Gemini receives the real schema).
  * Case size for these providers is `LLM_CASEGEN_MAX_TOKENS` (default 8000). Groq counts the requested output against
    its per-minute token limit, so a larger request is rejected with HTTP 413; the gateway also halves the request and
    retries on a 413.
  * HTTP 429 waits for `Retry-After` (up to 10 s) once, then moves on. On Groq the fallback models are
    `openai/gpt-oss-120b` and `llama-3.1-8b-instant`, which have separate rate limits.
  * HTTP 401/403 stop immediately (a bad key). Errors carry the provider's message (`LLMProviderError`).
* **Mock** (`mock.py`) is deterministic and implements every purpose (`npc_reply`, `officer_turn`, `debrief`,
  `plan_choice`, `chief_intent`, `chief_reply`, `confession`, `case_blueprint`).

### 10.2 Schemas (`schemas.py`) and prompts (`prompts/*.md`)
* **Schemas**: `Segment`, `NpcReply`, `SpokenReply`, `OfficerTurn`, `Debrief`, `PlanChoice`, `ChiefIntent`, plus
  `casegen/blueprint.py`.
* **Prompts**: `npc_*`, `officer_turn_*`, `debrief_*`, `plan_*`, `chief_intent_*`, `chief_reply_*`, `confession_*`,
  `case_blueprint_*`.
* Spoken text is normalized for TTS by `templates.spoken()` (times, numbers, symbols).

### 10.3 Cost and latency notes
* `gemini-4-hydrogen` costs $1.50 per 1M input and $7.50 per 1M output tokens; thinking tokens are billed as output.
* High thinking improves case writing and interrogation quality, but adds latency and output tokens on every turn.
  The squad's lookahead hides most of that latency.
* For faster command parsing, set `LLM_THINKING_ROUTER=low`. Most commands never reach the LLM anyway.
* `LLM_SESSION_CALL_CAP` bounds cost per session.

---

## 11. Persistence (`persistence/schema.sql`, `db.py`, `repo.py`)
SQLite with WAL. `db.py` stamps `PRAGMA user_version = 2` and rebuilds older databases.

| Table | Purpose |
|---|---|
| `case_files` | generated cases (JSON) + meta (provider, model, attempts, fallback, simulation stats) |
| `sessions` | phase, focus, paused, chief name/address, join code, numbers, tip/guess/closing/outcome JSON, vault |
| `character_state` | per-NPC psych state, broken lies, observed stress/trust |
| `conversations` | scenes: kind, thread, participants, title, status, summary, task id |
| `utterances` | lines: speaker, addressee, kind, text, segments (items/claims), tactic, meta, `duration_s` |
| `memories` | per-character memory entries |
| `knowledge` | holder × item with source and provenance |
| `disclosures` | which NPC said which item to whom |
| `tasks` | officer assignments: source chief/lead, spec, status, result |
| `reports` | partner reports waiting for/delivered to Aryan |
| `guesses` | every call the Chief locked (suspect, progress, phase) |
| `contradictions_found` | contradictions the team has established |
| `events` | debug/telemetry (LLM calls, relay info, barge-ins) |

---

## 12. API and protocols

### 12.1 REST (`api/http_routes.py`)
| Method & path | Body / query | Returns |
|---|---|---|
| `GET /api/health` | – | `{ok, twilio_configured, voice_sdk_configured, public_url_ready, live_ready, voice_strategy, llm: {provider, models, thinking}, phone_number, cases}` |
| `GET /api/cases` | – | `{classic: [{id,title,tagline,source,suspects,theme}], generated: [{id,title,tagline,source,theme,created_at,fallback}]}` |
| `POST /api/cases/generate` | `{theme, suspects: 3\|4}` | job view `{job_id,status,stage,case_id,title,tagline,fallback,error,theme}` |
| `GET /api/cases/jobs/{id}` | – | job view |
| `POST /api/sessions` | `{case_id, chief_name, address, sms_number, seed?, variant_id?}` | `{session_id, join_code, ui_token, snapshot}` |
| `GET /api/sessions/{sid}/snapshot` | Bearer token | snapshot (§12.4) |
| `POST /api/sessions/{sid}/commands` | Bearer + command (§12.3) | `{accepted: true}` (400 for unknown types) |
| `POST /api/sessions/{sid}/call` | `{to_number}` | `{mode: live\|simulated, call_sid, status}`; also stores the SMS number |
| `GET /api/sessions/{sid}/directors-cut` | Bearer | full transcripts, tasks, guesses, truth, LLM calls (403 until ended, except `APP_ENV=dev`) |
| `GET /api/twilio/token?sid=` | Bearer | Voice SDK token (identity `chief-{sid}`) or `{configured:false, reason}` |

Rate limits: 20 session creations/min and 6 case generations/min per IP.

### 12.2 WebSockets
* `/ws/ui/{sid}?token=`: the projection stream. It sends `{type:"snapshot"}` first, then the events in §12.5.
* `/ws/sim/{sid}?token=`: the browser simulator (relay protocol).
* `/ws/relay/{sid}`: Twilio ConversationRelay (signature-checked).

### 12.3 UI commands (`POST …/commands`)
`say {text}` · `dtmf {digit}` · `start {text?}` · `order {officer, target, objective?, tactic?, text?}` ·
`status {officer?, text?}` · `question {officer, text}` · `focus {officer}` · `guess {suspect_id}` · `wrap_up` ·
`proceed` · `pause` · `resume` · `forward_tip`.

* Board orders without `text` are voiced as "Kabir, talk to Joseph: pull the gate footage."
* `say` goes through the same analyzer as speech.

### 12.4 Snapshot (`projection.snapshot`)
* `session`: id, case_id, case_title, tagline, source, theme, setting, briefing, phase, focus, paused, held, mode,
  join_code, chief_name, address, call_active, elapsed_s, `closing {reason, deadline_in_s}`.
* `cast`: id, name, first_name, role, kind, dtmf, color, public, voice.
* `officers`: id, name, role, color, status busy|idle, activity, target_id, scene_id, focus, dtmf, `queue [{id,label,source}]`.
* `suspects`: id, name, role, public, dtmf, color, stress, trust, observed_at, statements, contradicted, broken,
  questioned, with_officer, guessed.
* `experts`.
* `scenes` (non-chief; each with performed `lines`) and `radio` (Chief channel lines).
* `clues`: item or claim views with title, text, category, story_time, status, found_by, origin, source_kind,
  with_aryan.
* `contradictions`, `timeline`, `vault`, `tip`, `guess`, `progress`, `outcome` (only when ended).

### 12.5 UI events (`Show.emit`)
* **Scenes and lines**: `line.started {line, duration_s, audible}`, `line.finished {line_id, scene_id, thread_id}`,
  `scene.started|ended {scene}`, `thinking {thread_id, speaker_id, on}`.
* **People**: `officer.updated`, `suspect.updated`.
* **Evidence**: `clue.added|updated`, `claim.updated {claim_id, status}`, `contradiction.found`, `progress.updated`,
  `vault.updated`.
* **Tip and call**: `tip.received|forwarded`, `guess.updated`.
* **Session**: `focus.changed`, `run.changed {paused, held}`, `phase.changed {phase, reason?}`,
  `closing.started {reason, deadline_in_s}`, `game.ended {outcome}`, `call.status {active, mode}`.

---

## 13. Frontend (`frontend/src`)
* **Stack**: Vite 6, React 18, TypeScript (strict), `lucide-react`, `@twilio/voice-sdk` (lazy-loaded).
  `npm run build` runs `tsc` and then Vite. The backend serves `frontend/dist` in production.
* **Screens**:
  * `LobbyPage`: name and form of address, optional SMS number, "Write me a new case" (theme ideas, 3/4 suspects,
    job progress), case library, resume.
  * `BoardPage` (briefing): `BriefingView` with the case file, suspects, experts, squad, listen options and
    "Give Aryan the word".
  * `BoardPage` (live) has four areas:
    * squad column: `OfficerCard` ×3, live caption, Watch/Listen/Order/Ask;
    * suspect strip: `SuspectCard`, meters, "Make my call", send someone;
    * main area: `ClosingBanner`, the `StagePanel` (scene cards, lines typed over each line's duration, thinking
      bubbles, clue chips) and the `CommandBar` (text, mic, quick actions);
    * side column: `RadioPanel` (the Chief's channel and the tip card) and `EvidenceBoard` (clues, contradictions,
      timeline).
  * `VerdictPage`: headline, your call and score, Aryan's pillars, the confession, the true timeline, the Director's Cut
    (modal) and "Review the board".
* **State** (`state/store.ts`): a reducer over the snapshot and events.
  * Each line carries `startedAt/durationMs/done`.
  * History lines never re-animate.
  * Elapsed time and the closing countdown are computed locally and frozen while paused.
  * `useSession` keeps the socket alive: reconnect, REST snapshot with event replay, focus refresh, 30 s resync.
* **Voice** (`voice_sdk/useVoice.ts`):
  * the simulator socket with a browser TTS queue, cast voices per character (`simVoices.ts`), barge-in on speech or
    keypad, and Web Speech mic input;
  * or a live Twilio Voice SDK call.

  Typed text goes over the sim socket when connected, and as a REST `say` otherwise.
* **Animation**:
  * cards enter with a slide;
  * speaking avatars pulse;
  * clues pin in and glow when new;
  * the "Your call" ribbon stamps on;
  * the countdown turns urgent at 10 s.

  All motion respects `prefers-reduced-motion`. Layout: three columns above 1220 px, stacked below.

---

## 14. Configuration (`backend/settings.py`, environment variables or `backend/.env`)
| Variable | Default | Meaning |
|---|---|---|
| `LLM_PROVIDER` | `gemini` | `gemini`, `groq`, `openai`, `nvidia` or `mock` (no key ⇒ mock) |
| `LLM_API_KEY` | – | Gemini API key (Google AI Studio) or the provider's key |
| `LLM_MODEL` | provider default (`gemini-4-hydrogen`) | one model for every role; `gemini-helium` also works |
| `LLM_MODEL_DIALOGUE` / `_PLANNER` / `_ROUTER` / `_CASEGEN` | – | per-role model overrides |
| `LLM_THINKING_LEVEL` | `high` | `minimal`/`low`/`medium`/`high`/`xhigh` (Hydrogen: minimal ⇒ low) |
| `LLM_THINKING_ROUTER` / `LLM_THINKING_CASEGEN` | – | per-role thinking overrides |
| `LLM_TIMEOUT_S` / `LLM_CASEGEN_TIMEOUT_S` | 60 / 300 | request timeouts |
| `LLM_CASEGEN_MAX_TOKENS` | 8000 | case-file size for non-Gemini providers (Groq limits requested output) |
| `LLM_MAX_CONCURRENCY` / `LLM_SESSION_CALL_CAP` | 4 / 900 | throughput and cost bounds |
| `GAME_TIME_SCALE` | 1.0 | < 1 speeds up all game timers |
| `GAME_SCENE_MAX_TURNS` | 6 | officer questions per scene (cap) |
| `GAME_LINE_GAP_MS` | 450 | pause between lines |
| `GAME_CLOSING_WINDOW_S` | 30 | last-call countdown |
| `GAME_MAX_MINUTES` | 30 | Aryan wraps up after this |
| `GAME_TIP_ENABLED` / `GAME_TIP_FALLBACK_S` | true / 180 | anonymous tip and Control's auto-forward |
| `GAME_WHISPERS` | true | partners radio contradictions into Aryan's scenes |
| `GAME_RANDOMIZE_CODE` | false | randomize the vault code per session |
| `CASEGEN_SIMULATE` | true | reject generated cases the headless run cannot solve |
| `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_PHONE_NUMBER` | – | calls, SMS, dial-in |
| `TWILIO_API_KEY`, `TWILIO_API_SECRET`, `TWILIO_TWIML_APP_SID` | – | browser (Voice SDK) calls |
| `TWILIO_VALIDATE_SIGNATURE` | false | enforce Twilio signatures (turn on in production) |
| `PUBLIC_BASE_URL` | `http://localhost:8000` | public https URL Twilio can reach |
| `VOICE_STRATEGY`, `TTS_PROVIDER`, `TTS_LANGUAGE`, `STT_LANGUAGE` | `config_switch`, `ElevenLabs`, `en-US`, `en-US` | ConversationRelay voice settings |
| `TTS_START_S`, `WORDS_PER_S` | 0.6, 2.6 | speech-duration estimate |
| `SESSION_TOKEN_SECRET`, `DB_PATH`, `APP_ENV`, `CORS_ORIGINS` | – | security and storage |

---

## 15. Testing (`backend/tests`, `pytest`, 81 tests)
Run with `.venv\Scripts\python.exe -m pytest -q` (about 30 s). Every test uses the mock LLM and an accelerated clock.

| File | Covers |
|---|---|
| `test_case.py` | case loading, validation, aliases/implicates, variants |
| `test_engine.py` | psych, disclosure, keypad grammar, relay frames, TwiML, speech normalization, the Chief analyzer table, snapshot line filtering, board order wording |
| `test_npc_agent.py` | NPC agent behaviour |
| `test_gateway.py` | model/thinking selection, Gemini request shaping, fallbacks, usage |
| `test_planner.py` | leads, fit, arrest target |
| `test_casegen.py` | blueprint compile, simulation, generation jobs and fallback |
| `test_show.py` | live flows over `/ws/sim`: start, orders jump the queue, presence updates, focus, status/pause, guesses, the tip, closing/arrest, pausing the countdown, documented Twilio frames |
| `test_api.py` | REST, snapshot safety, tokens, TwiML, signatures, call-me |
| `test_golden_path.py` | the full classic case as the Chief: order → contradiction → early call → tip → closing → "Go ahead" → confession → S/A/B score; no secrets before the confession |

Frontend: `npm run build` type-checks everything. The board was verified in a browser end to end with the mock
provider.

---

## 16. Implementation plan (step by step)
Use this order to rebuild the project, or as a map when extending it. Each step ends with tests passing.

1. **Settings and persistence**: `settings.py`, `schema.sql`, `db.py` (user_version), `repo.py`.
2. **Case model**: `models.py`, `case_validator.py`, `case_loader.py`, `squad.json`, `vault_breach.json`.
   Test: load + validate.
3. **LLM gateway**: roles, provider defaults, Gemini request (thinking, schema, retries), mock, usage. Test: shaping and
   fallbacks.
4. **NPC truth engine**: `psych.py`, `disclosure.py`, `memory.py`, `knowledge.py`, `npc_graph.py`,
   `contradictions.py`. Test: disclosure rules and lies.
5. **Scene machinery**: `clock.py`, `audio.py`, `locks.py`, `stage.py` (+ `HeadlessStage`), `scene_runner.py`.
   Test: a headless interview.
6. **Planner and officer graph**: `planner.py`, `officer_graph.py`, `crew.py`. Test: a headless run reaches
   `case_ready`.
7. **Case generation**: `casegen/blueprint.py` → `compiler.py` → `simulate.py` → `generator.py` (+ sample). Test:
   compile + simulate.
8. **The Show**: `events.py`, `show.py` (perform/gate/hold/radio, dispatch, intents, keypad, tip, closing, arrest,
   verdict), `turn_analyzer.py`, `dtmf.py`, `templates.py`, `game_rules.py`, `projection.py`, `session_setup.py`,
   `session_runtime.py`.
9. **API and voice**: `http_routes.py`, `twiml_routes.py`, `ws_routes.py`, `voice_core/*`, `voice_router.py`.
   Test: API + `test_show` + golden path.
10. **Frontend**: types → api → store/useSession → useVoice → components → pages. Verify with `npm run build` and a
    browser run.
11. **Live Twilio**: run `scripts/voice_spike.py`, configure the numbers/TwiML app (README §Twilio), and test a call and
    an SMS.

**Extension recipes**:
* *New Chief intent*: add it to `ChiefIntent` (schema + prompt), the fast path (`turn_analyzer.py`), `Show.dispatch`,
  `templates.py` lines, the UI command (`on_ui_command`) and the frontend `UiCommand`.
* *New lead type*: `Planner.leads` + `FIT` + `MAX_TURNS` + the `projection.ACTIVITY` label.
* *New case*: write a JSON case (or a blueprint) and run `validate` + `simulate_case`.

---

## 17. Known limits and next steps
* **Live Twilio is not yet verified end to end**:
  * ConversationRelay voice switching;
  * DTMF on a real call;
  * the SMS deliverability of the tip (geo/DLT rules may block SMS; the tip still reaches the board).

  Run the spike (`docs/spike-notes.md`) before a demo.
* **Real Gemini 4 Hydrogen latency and quality under high thinking are untested in this environment.** The mock proves
  the flows. With a key, first check case generation time (bounded by `LLM_CASEGEN_TIMEOUT_S`) and per-turn latency.
* Browser TTS voices vary by browser and OS; Chrome or Edge is recommended (also for the Web Speech mic).
* Sessions survive a server restart. A session that was mid-closing resumes directly at the arrest.
