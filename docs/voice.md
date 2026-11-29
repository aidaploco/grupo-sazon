# Voice: a call in the browser

The page has a **Talk instead of typing** button. It starts a call about the same conversation: the
agent speaks the opening and each question, the applicant answers aloud, and the transcript fills in
on the page as the call goes. Nothing about the screening changes: every spoken sentence goes through
the same `handle_turn` the text chat uses. This document says how that is wired, what limits it,
what was measured, and what is not done.

## How a call works

1. The page creates the conversation as it always does (language and market chosen, opening sent).
2. **Start a call** asks the API for a token: `POST /api/conversations/{id}/voice`. The API checks
   the conversation exists and is unfinished, that no call is already open about it, and that the
   day's cap is not used up, then returns a one-hour-or-less LiveKit token. The key and secret never
   leave the server; the token's dispatch carries the conversation id.
3. The browser joins the LiveKit room with `livekit-client` and publishes the microphone.
4. Joining dispatches the voice worker (`python -m sazon_screening.voice`), which speaks the stored
   opening (or the last question, if the applicant is picking the chat back up).
5. Deepgram turns speech into text. Each finished sentence is handed to `Call.hear`, which runs
   `handle_turn` once under a key taken from the database (the count of messages already stored), so a
   restarted worker cannot commit the same turn twice. The reply is spoken by Deepgram.
6. Everything lands in the same message table, so the recruiter sees one transcript, and a **Channel**
   column says Voice or Text (Voice if anything was said on a call). No audio is stored, only text.

LiveKit's own model slot is unused: the session gets a placeholder model and the reply is produced by
overriding `llm_node`. Without a placeholder LiveKit never answers, which cost a failed first run.

## Choices, and why

| Choice | Why |
|---|---|
| One-round turns, always, for voice | A plain answer is one model call. It took the felt wait from about 4.2 s to about 2.5 s ([`one-round.md`](one-round.md)). The text chat keeps whatever `ONE_ROUND` says |
| Not interruptible while it thinks or speaks | `handle_turn` saves the state before the reply is spoken. If the caller cut in, the state would have moved past a question they never heard |
| No preemptive generation | It starts a turn on a partial transcript. A turn must be committed once, on the whole sentence |
| 0.5 to 1.2 s of quiet ends a turn | The clinic repo's setting; shorter cut people off, longer added to every wait |
| The conversation is created by the page, not the worker | The page knows the language and market; the worker only checks the conversation is unfinished |
| The read-back is spoken as sentences | Read aloud, "driver's licence: yes; city: Madrid; ..." sounds like a form. `voice/spoken.py` says the same answers as a few sentences. The page keeps the written recap |
| One voice per language, fixed for the call | The language chosen on the page sets the speech model and the voice. Replies still follow the caller's language in text, but the voice does not switch mid-call |
| Transcripts only | No recording. Deepgram's own retention is theirs to state; nothing is kept here |
| LiveKit and Deepgram in an optional extra | The API, the sweeper and CI never install the heavy parts (ML voice-activity detection). `livekit-api`, which only mints tokens, is a normal dependency |

## Limits on a call

Every minute spends speech and model credit, so these are code, not the model's judgement:

- **Length:** 10 minutes (`VOICE_MAX_CALL_S`). The agent says so and hangs up; the chat carries on in
  writing on the same page, where it stopped.
- **Silence:** 20 seconds quiet gets "Are you still there?"; the same again gets a goodbye and a
  hang-up (`VOICE_SILENCE_S`). Speaking in between starts it over.
- **One call at a time** per conversation: a second token is refused while someone is in a room for it.
- **Daily cap:** 50 calls a day across the site (`VOICE_DAILY_CAP`), counted in the database.
- A call can only be started from the page on this machine: the API is published on 127.0.0.1 only, as
  before.

A hung-up call leaves the conversation open. The sweeper treats it like any quiet conversation; the
applicant can reopen the page and continue by typing.

## Running it

```bash
docker compose --profile voice up --build       # the stack plus the voice worker
scripts/voice_dev.sh start                      # or: a separate dev API and worker on sazon_dev
uv run --extra voice python scripts/voice_caller.py            # a scripted spoken call (macOS)
```

Needs `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET` and `DEEPGRAM_API_KEY` in `.env`; without
them the button does not appear. The scripted caller speaks with macOS `say`, so only the agent's side
costs money. It defaults to the dev API on port 8001 so that test calls never land in the database
behind the web UI.

## What was measured

Scripted spoken calls, English, one per row, against the real models and speech services. "Wait" is
the time from the end of the caller's sentence to the first word of the answer.

| Run | Turns | Median wait | Slowest |
|---|---|---|---|
| First full call (stack, `sazon_prod`) | 10 | 2.9 s | 5.4 s (a date to confirm) |
| Second full call (dev, after the fixes) | 11 | 2.4 s | 4.1 s (the date check) |

The consent turn is answered in code and takes under a second. Plain answers take 2.3 to 2.9 s. The
spike before this (two model calls a turn) measured about 4.2 s. The slowest turns are the ones that
need a model's own words (a date to check, a recap). Only a few calls were made, so the figures are
indicative, not a distribution.

## Found while building

- **A hung call (the missing placeholder model),** described above.
- **A cut-off closing.** The first hang-up logic ended the call the moment the agent looked idle, which
  also happens between two sentences of one reply: it said "All set," and hung up. It now waits for the
  speech to start, finish and stay quiet for 0.6 s. A one-sentence call to the decline line showed the
  whole line spoken (5 s of speech).
- **Test calls in the real database.** The first scripted calls went through the stack's API and left
  test candidates in `sazon_prod`. They were erased, and the caller now defaults to a dev stack.

## Not done

- **No barge-in.** A caller who talks over the agent is not heard until it finishes.
- **No mid-call language switch** of the voice.
- **Not heard by a person in the tests above.** The scripted caller proves the connection, the turns
  and the hang-up; whether the voice and the spoken read-back *sound* right needs a person listening.
- **Phone calls.** The clinic repo takes real phone calls through a SIP trunk; that needs a telephone
  provider account and is not built here.
- **The spoken filler** ("one moment") for the 4 s turns.
- **Calls are not part of the scripted suite or the simulation.** The suite exercises the same
  `handle_turn` through text; the voice-specific code (the worker, the guards) is covered by unit tests
  and the scripted caller.
