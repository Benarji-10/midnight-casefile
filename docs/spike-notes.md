# Voice spike notes (Step 0)

**Status: PENDING.** The spike needs a real Twilio call; none has been run yet. Until it runs, the game uses
the defaults below and is fully playable in the browser simulator. See
[ARCHITECTURE.md §16, step 11](../ARCHITECTURE.md#16-implementation-plan-step-by-step) and
[§17](../ARCHITECTURE.md#17-known-limits-and-next-steps).

## How to run it

1. In `backend/.env`, set `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN` and `PUBLIC_BASE_URL=https://<public-host>`.
2. From `backend/`, run `uv run python scripts/voice_spike.py`. It listens on port 8001.
3. Expose it with `ngrok http 8001`, or any HTTPS tunnel that forwards WebSockets.
4. In the Twilio console, set the phone number's **A call comes in** webhook to `POST https://<public-host>/spike/voice`.
5. Call the number. Press `1`, `2` or `3` to run a test, or speak to test name recognition. Press `#` to hang up.
6. Read `backend/scripts/spike_frames.jsonl` (gitignored scratch output) and fill in the table below.

## Questions to answer

| # | Question | Test | Current assumption (default) | Result |
|---|---|---|---|---|
| a | Does a `config` voice switch apply cleanly to the next reply without splitting a reply? | `1` | Yes, so `VOICE_STRATEGY=config_switch`. | pending |
| a2 | Does `lang="en-GB"` on a `text` frame switch to that `<Language>` slot's voice? | `1` | Yes; fallback `VOICE_STRATEGY=lang_slots`. | pending |
| b | Does a second queued reply play after the first one finishes? | `2` | Yes, replies play in order. | pending |
| c | After a barge-in, are replies still queued behind the interrupted one discarded? | `3`, then interrupt | Unknown. The Show only sends the next line after the current one finishes or is interrupted, so either behaviour is safe. | pending |
| d | What do the `info` frames for `events="speaker-events tokens-played"` contain? | all | Unknown. The game omits `events`, and estimates playback instead. | pending |
| e | Are case names (Meera, Kabir, Vikram, Nisha, Rahul, Tara, Joseph, Zentrix) recognised with `hints`? Compare `STT_LANGUAGE=en-US` and `en-IN`. | speak | `en-US`, with case names as `hints`. | pending |
| f | What is the real speaking rate? Calibrate `WORDS_PER_S` and `TTS_START_S`. | `3`, then stay quiet | `WORDS_PER_S=2.6`, `TTS_START_S=0.6`. | pending |
| g | Which URL form does Twilio sign for the WebSocket handshake? | the `handshake` log entry, which needs `TWILIO_AUTH_TOKEN` | `verify_twilio_ws_signature` accepts `wss://PUBLIC_BASE_URL/path`, the raw URL and its `wss` form, and `https://PUBLIC_BASE_URL/path`. | pending |

## After the spike

- Set the default `VOICE_STRATEGY`, `WORDS_PER_S`, `TTS_START_S` and `STT_LANGUAGE` in `backend/settings.py`.
- If (g) shows a single URL form, narrow `voice_core/security.py` to that form.
- If (d) gives reliable `tokens-played` events, add `events` to the TwiML and use them to refine the playback estimate
  in `case_engine/audio.py` ([ARCHITECTURE.md §7.2](../ARCHITECTURE.md#72-lines-and-time)).
