# Track 2: `Midnight Casefile`, a voice-first detective show you command

> You are the **Chief**. Your squad works the case on its own while you watch every conversation unfold as live cards,
> listen in on any officer, step in with orders, and name the culprit before they make the arrest.
> Twilio ConversationRelay for voice · LangGraph agents · Gemini 4 Hydrogen (high thinking) · React board.

---

## 1. The story

You play a senior officer (DCP, Chief, Sir or Ma'am: your choice) at the Crime Branch. A crime has been committed, and
the case is **written for you by the LLM** from any theme you like (or pick the classic *02:16 AM Vault Breach*).

* **Inspector Aryan Sen** (the hero) leads the investigation with his girlfriend **Inspector Meera Iyer** and his friend
  **Sub-Inspector Kabir Malhotra**. All three are police officers.
* You open the case with one line: *"Aryan, take the case."* From then on **the investigation runs without you**:
  * the officers choose their own leads, question suspects and consult experts (forensics, CCTV & records);
  * they radio each other mid-interview and report their findings to Aryan;
  * they confront suspects whose stories don't add up.
* You **watch and listen**:
  * every scene appears as an animated card with lines typing at speech pace;
  * the officer you're listening to speaks aloud (browser voices or a real phone call).
* Whenever you like, you **step in**: send an officer after someone, ask what they've found, pass on an anonymous tip
  that lands on your phone, pause the squad, or wrap the case up.
* **Your goal is to guess who did it.** Lock in your call early for a higher score, and change it until the arrest.
  Then Aryan walks into the interview room, and you find out whether you were right.

## 2. How a case plays

1. **Lobby.** Enter your name and how the squad should address you. Then pick a case:
   * **Write me a new case**: an optional theme such as *"a poisoning at a Darjeeling tea estate"*. The storyteller
     writes it, compiles it, and **proves it is solvable** with a headless test investigation.
   * the classic case.
2. **Briefing.** Aryan reads you the case file. Turn the voices on, then give the word.
3. **Investigation.** Three officers work in parallel. On the board:
   * squad cards show what each officer is doing and saying right now, plus your queued orders;
   * suspect cards show observed stress and trust, and whether a story has been contradicted or broken;
   * the evidence board fills with clues, contradictions and a timeline.
4. **Last call.** When Aryan has enough (or time runs out, or you say *"wrap it up"*), you get a short countdown to lock
   in your call. Then say *"Go ahead"*.
5. **The arrest.** A confession if the case is strong, a denial if it's thin, an angry innocent if Aryan got it wrong.
   You then see the verdict, your score and rank, the true timeline, and a **Director's Cut** of every scene.

## 3. Architecture at a glance

```
Browser board (React) ⇄ /api + /ws/ui ⇄ FastAPI ── SessionRuntime ── Show (one writer: phase, focus, holds, your channel)
Phone / browser call ⇄ Twilio ConversationRelay ⇄ /ws/relay ─┘          ├─ Crew: Aryan, Meera, Kabir workers (LangGraph per assignment)
Browser voices ⇄ /ws/sim (same frames) ──────────────────────┘          ├─ Planner: scored leads, LLM picks the move
                                                                         ├─ SceneRunner + NPC agents (psych, disclosure, lies)
                                                                         └─ Gemini 4 Hydrogen via google-genai · SQLite
```

* Every line is generated ahead while the current one is spoken, so scenes flow without gaps.
* Only the officer you listen to (plus your own radio channel) is voiced; everything else plays silently on the board.
* The browser only ever receives the **player-safe projection**: no culprit, no unspoken secrets, no true timeline until
  the end.

The full design (case model, agents, planner, voice layer, LLM layer, contracts, tests and a step-by-step build plan) is
in **[ARCHITECTURE.md](ARCHITECTURE.md)**.

## 4. Demo video script (under 3 minutes)

| Time | Shot |
|---|---|
| 0:00 | Lobby: type the theme "a missing painting during a Kolkata Durga Puja" → *Write the case* → the job stages tick by → the case file opens. |
| 0:25 | Aryan reads the briefing aloud. *"Aryan, take the case."* The three squad cards light up. |
| 0:45 | Watch Meera gently questioning one suspect while Kabir pulls CCTV from the records constable. *"Patch me into Kabir."* The voice switches. |
| 1:10 | A whisper: Meera radios a contradiction into Aryan's interview. The contradiction card glows; the suspect's card flips to "story contradicted". |
| 1:30 | The anonymous SMS arrives on your phone. *"Pass the tip to Aryan."* |
| 1:45 | *"I think it's …"*: lock an early call, then watch the squad close in. |
| 2:15 | Last call countdown → *"Go ahead."* → the arrest scene and confession. |
| 2:40 | Verdict: rank S, then a quick look at the Director's Cut. |

## 5. Run it locally (no Twilio needed)

Prerequisites: Python 3.12 with [uv](https://docs.astral.sh/uv/), and Node.js 22 or newer.

```powershell
# Terminal 1: backend on http://localhost:8000
cd backend
uv sync --all-groups
uv run uvicorn main:app --reload --port 8000

# Terminal 2: frontend on http://localhost:5173 (proxies /api, /ws and /twiml to :8000)
cd frontend
npm install
npm run dev
```

Or run `.\start_local.ps1` to start both. You can also run `npm run build` once and use the backend alone; it serves
the built board at http://localhost:8000.

* **Voices:** click **Voices on** (or *Hear it in this browser*). Chrome or Edge give the best browser voices and enable
  the 🎙 microphone.
* **No API key?** The game runs on a deterministic offline storyteller (mock provider), with scripted but complete
  investigations. Add a Gemini key for real, unscripted cases and dialogue.
* **Speed:** set `GAME_TIME_SCALE=0.5` to make everything run twice as fast for demos.

## 6. Gemini setup (same `google-genai` integration as Track 1)

Create `backend/.env` (or set environment variables):

```dotenv
LLM_PROVIDER=gemini
LLM_API_KEY=<your Google AI Studio key>
# Optional: these are the defaults
LLM_MODEL=gemini-4-hydrogen
LLM_THINKING_LEVEL=high
```

* **Every role** uses `gemini-4-hydrogen` with **high thinking** by default. The roles are: officers' questions, suspect
  replies, debriefs and confession; answering you; planning; parsing your commands; writing cases.
* Override per role with `LLM_MODEL_DIALOGUE`, `LLM_MODEL_PLANNER`, `LLM_MODEL_ROUTER` and `LLM_MODEL_CASEGEN`.
  `LLM_MODEL=gemini-helium` works too.
* Override thinking per role with `LLM_THINKING_ROUTER` and `LLM_THINKING_CASEGEN`. Levels are
  `minimal|low|medium|high|xhigh`; Hydrogen treats `minimal` as `low`.
* **Cost and latency.** Hydrogen costs $1.50 per 1M input tokens and $7.50 per 1M output tokens, and thinking tokens
  count as output. High thinking gives better cases and sharper interrogations but more tokens and latency per turn.
  * The squad generates the next line while the current one is spoken, which hides most of the latency.
  * Most of your commands are parsed without the LLM at all.
  * For snappier command parsing, set `LLM_THINKING_ROUTER=low`.
  * `LLM_SESSION_CALL_CAP` (default 900) bounds the cost of one session.
* If a Gemini call fails, that one line falls back to the offline storyteller, so the show never stalls. Case writing
  retries once and then falls back to a ready-made case; the lobby then shows the provider's actual error.

### Using Groq instead

```dotenv
LLM_PROVIDER=groq
LLM_API_KEY=<your Groq key, starts with gsk_>
LLM_MODEL=llama-3.3-70b-versatile
```

* Groq's free tier has low per-minute limits (requests and tokens). When one model is rate-limited, the gateway waits
  briefly and then tries `openai/gpt-oss-120b` and `llama-3.1-8b-instant`.
* The case writer asks for `LLM_CASEGEN_MAX_TOKENS` (default 8000) tokens, which fits the free tier. Raise it only on a
  paid tier.
* If the lobby says a case is "ready-made", it also prints the reason (for example `HTTP 401: Invalid API Key`).

## 7. Configuration

| Variable | Default | Purpose |
|---|---|---|
| `LLM_PROVIDER` / `LLM_API_KEY` | `gemini` / – | No key means the offline mock. `groq`, `openai` and `nvidia` are also supported |
| `LLM_MODEL`, `LLM_THINKING_LEVEL` | `gemini-4-hydrogen`, `high` | See §6 |
| `PUBLIC_BASE_URL` | `http://localhost:8000` | Public **HTTPS** URL; required for live calls |
| `SESSION_TOKEN_SECRET` | dev value | Set a long random value anywhere outside local dev |
| `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_PHONE_NUMBER` | – | Phone calls, dial-in and the SMS tip |
| `TWILIO_API_KEY`, `TWILIO_API_SECRET`, `TWILIO_TWIML_APP_SID` | – | Browser calling (Twilio Voice JS SDK) |
| `TWILIO_VALIDATE_SIGNATURE` | `false` | Set `true` in production |
| `VOICE_STRATEGY` | `config_switch` | How voices switch per speaker; or `lang_slots` |
| `GAME_TIME_SCALE` | `1.0` | Values below 1 speed up every game timer |
| `GAME_CLOSING_WINDOW_S` | `30` | Seconds you get to lock your call at the end |
| `GAME_MAX_MINUTES` | `30` | Aryan wraps up after this long |
| `GAME_TIP_FALLBACK_S` | `180` | Control forwards an ignored tip after this long |
| `CASEGEN_SIMULATE` | `true` | Only offer generated cases the test investigation can solve |

The complete list is in [ARCHITECTURE.md §14](ARCHITECTURE.md#14-configuration-backendsettingspy-environment-variables-or-backendenv).

## 8. Live calls with Twilio

1. Get a voice- and SMS-capable number, and complete ConversationRelay onboarding (including the AI/ML features
   addendum).
2. Expose the backend over HTTPS, for example with `ngrok http 8000`, and set `PUBLIC_BASE_URL` to the public URL.
3. **Browser call:** create an API key and a TwiML App whose Voice URL is `POST https://<host>/twiml/browser`. Then set
   `TWILIO_API_KEY`, `TWILIO_API_SECRET` and `TWILIO_TWIML_APP_SID`. The board's **Live call** button then appears.
4. **Call me:** enter your number on the briefing screen; Aryan rings you (`/twiml/session/{sid}`). The anonymous tip
   is sent to the same number by SMS.
5. **Dial in:** set the number's *A call comes in* webhook to `POST https://<host>/twiml/inbound`. Callers enter the
   4-digit case code shown on the briefing screen.
6. **Voices:** set ElevenLabs voice IDs in `backend/cases/squad.json` (and the case file). Placeholder IDs fall back to
   Twilio's default voices.
7. **First live run:** do the voice spike in [docs/spike-notes.md](docs/spike-notes.md)
   (`uv run python scripts/voice_spike.py`) to confirm voice switching and timing on your account.

SMS to Indian numbers can be blocked by DLT rules. If it is, the tip still arrives on the board.

## 9. Controls

**Say or type** (natural phrasing works):

| You say | What happens |
|---|---|
| *"Aryan, take the case."* | Starts the investigation |
| *"Meera, talk to Tara about the cameras. Go easy on her."* | An order. Meera wraps up her current exchange and goes |
| *"Kabir, get the gate camera and parking logs from Joseph."* | An order to an expert |
| *"Status?"* / *"Kabir, how's it going?"* | A spoken update |
| *"Aryan, what do you make of Rahul?"* | A question, answered on your channel |
| *"Patch me into Meera."* | Your headset follows Meera |
| *"I think it's Nisha."* | Locks (or changes) your call |
| *"Pass the tip to Aryan."* | Forwards the anonymous tip |
| *"Wrap it up."* then *"Go ahead."* | Ends the investigation, then the arrest |
| *"Pause."* / *"Resume."* | Freezes everything, including the last-call clock |

Everything is also on the board (Order, Ask, Listen, Watch, Make my call, Pass it to Aryan, Pause).

**Phone keypad:**

| Key | Action |
|---|---|
| `7` / `8` / `9` | Listen to Meera / Kabir / Aryan |
| `0` | Status update |
| `1`–`4` | Control reads that suspect's card |
| `*`, a suspect key, then `#` | Lock in that suspect as your call (`*` cancels) |
| `#` | Pause or resume |

**Scoring:**
* A correct call scores 50.
* Calling it early adds up to 40 more, based on how little of the key evidence was in.
* Calling it before the last call adds 10.
* Ranks: S ≥ 90, A ≥ 75, B ≥ 60, otherwise C. A wrong call scores 0.

## 10. Tests

```powershell
cd backend
uv run pytest -q
```

81 tests run offline with the mock LLM and an accelerated clock in about 30 seconds. They cover:
* the case model and validator, psych and disclosure, and the NPC agent;
* the Gemini request shaping, the planner, and case generation with its solvability simulation;
* the live show over the simulator socket: orders, focus, pause, guesses, the tip, the closing countdown and the arrest;
* the API, TwiML and signatures;
* a **golden path** that plays the classic case as the Chief and checks that nothing secret reaches the browser before
  the confession.

Validate a case file with `uv run python -m case_engine.case_validator cases/vault_breach.json`. Type-check and build
the board with `npm run build`.

## 11. Project layout

```text
backend/
  main.py, settings.py      App factory and configuration
  api/                      REST, TwiML webhooks, WebSockets (relay, simulator, board)
  voice_core/               ConversationRelay TwiML, strict frames, signatures, SMS, Voice SDK token
  case_engine/              Show, Crew, Planner, officer graph, scene runner, NPC agents, knowledge, rules, projection
  case_engine/casegen/      LLM case writer: blueprint → compiler → validator → headless simulation
  case_engine/llm/          Gemini gateway, schemas, mock storyteller, prompts
  persistence/              SQLite schema and repository
  cases/                    squad.json and the classic vault_breach.json
  scripts/voice_spike.py    Live Twilio test bench
  tests/                    Offline test suite, including the golden path
frontend/                   React + Vite + TypeScript board, browser voices and Twilio Voice SDK
docs/spike-notes.md         Live voice spike checklist
ARCHITECTURE.md             Complete design and step-by-step implementation guide
```
