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
| One voice per language, handed over when the language changes | English: Thalia. Spanish: Javier, for both markets (a Mexican voice that also speaks English, picked by ear; the Peninsular and other Mexican voices were tried and did not sound right). Recognition is pinned to `en-US`, `es` or `es-419`. A caller who changes language is handed to the other language's step, which has its own recognition and voice (below) |
| Transcripts only | No recording. Deepgram's own retention is theirs to state; nothing is kept here |
| LiveKit and Deepgram in an optional extra | The API, the sweeper and CI never install the heavy parts (ML voice-activity detection). `livekit-api`, which only mints tokens, is a normal dependency |

## Changing language during a call (built, switched off)

**Status: off by default (`VOICE_LANGUAGE_SWITCH=false`).** It worked in scripted calls with synthetic voices,
but in real use it made the agent slower and harder to talk to, and a caller who asks for the other
language in the wrong language ("podemos continuar en español" to an English call) is not heard by the
recognizer in the first place. A call keeps the language chosen on the page. What follows is what was
built and measured, kept for whoever picks it up.

English-only voices read Spanish badly and Spanish voices read English badly, and recognition is pinned
to one language, so a call cannot simply follow the words. A change is a **hand-over** to a second step
of the call with the other language's recognition and voice, as the clinic repo does (ADR-0011). It is
decided in code, and a call keeps its language otherwise: a stray "Hello?" in a Spanish call used to flip
the conversation to English, which Javier then read badly.

Three things start a hand-over:

1. **They ask for it:** a short phrase naming the language ("Spanish please", "en inglés"). A long answer
   that mentions a language is an answer, not a request.
2. **They speak English in a Spanish call:** three or more English words and no Spanish ones. (Spanish
   recognition transcribes English well enough to see this: 8 of 10 lines came back intact.)
3. **They speak Spanish in an English call and are not heard:** two stretches of speech in a row with no
   words back. English recognition returned nothing for half of the Spanish lines in the measurement
   below; the call logs "speech was heard but no words came back" for each.

The old voice says one line in its own language ("Sure. Let me pass you to my Spanish-speaking
colleague."), then the new voice asks "¿Seguimos en español?". The answer is read in code and never
reaches the screening (a "sí" there would be saved as an answer). Yes saves the new language on the
conversation and asks the pending question again from the fixed lines, in the new language (a city
confirmation, the read-back, or whichever question was open). No hands back and does not offer again
unasked. A real answer instead of a yes ("tengo carnet") means they are already speaking it and is
processed as the answer. Turn it off with `VOICE_LANGUAGE_SWITCH=false`.

**Measurement** (20 spoken lines, clean synthetic voices, Deepgram's prerecorded API, about $0.02):

| Spoken | Recognizer | Result |
|---|---|---|
| English | English | mean confidence 0.96, none empty |
| English | Spanish | mean 0.78, 2 of 10 empty, the rest mostly understood |
| Spanish | Spanish | mean 0.99 |
| Spanish | English | mean 0.40, **5 of 10 empty**, the rest garbled |

Confidence does not tell a wrong-language transcript from a right one ("miyamo marta hill" scored 0.94),
so only an empty result is used as a signal. The half that comes back garbled is not caught: the agent
answers it as nonsense and the caller repeats until a stretch comes back empty. The multilingual mode
transcribed all 20 lines correctly on clean files and heard Italian in a live call, so it is not used.

**Tried by scripted calls** (Mac voices, about $0.15): an English call that asks for Spanish; a Spanish
call where the caller speaks English; an English call where the caller only speaks Spanish. All three
handed over and carried on in the new language. The conversation transcript does not show the
hand-over lines or the "sí": they are spoken but not stored as messages.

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
| Spanish call, Mexico market (dev) | 11 | 2.7 s | 5.6 s (a platform to confirm) |

The Spanish call ended `qualified` and the agent hung up after the closing; it was run after the recognition fix below. The consent turn is answered in code and takes under a second. Plain answers take 2.3 to 2.9 s. The
spike before this (two model calls a turn) measured about 4.2 s. The slowest turns are the ones that
need a model's own words (a date to check, a recap). Only a few calls were made, so the figures are
indicative, not a distribution.

## Found while building

- **A hung call (the missing placeholder model),** described above.
- **A cut-off closing.** The first hang-up logic ended the call the moment the agent looked idle, which
  also happens between two sentences of one reply: it said "All set," and hung up. It now waits for the
  speech to start, finish and stay quiet for 0.6 s. A one-sentence call to the decline line showed the
  whole line spoken (5 s of speech).
- **A hang-up that did not hang up.** `session.shutdown()` drains first and never finished here, so the
  agent stayed in the room after its goodbye. It was found by a silent call, not by the decline call:
  I had read that call's end as a hang-up, but it ended because the script stopped. The worker now
  closes the session with `aclose()` and leaves the room, and the caller script reports whether the
  agent really left. Checked on the silent call (the agent left about 4 s after its goodbye) and on the
  full Spanish call (it left after the closing).
- **Speech recognition in multilingual mode.** A scripted Spanish call heard "por la noche" as
  "per la notte" (Italian). Recognition is now pinned to the call's language. Brand names are still
  heard loosely ("Glovo" as "Globo" from the Mac voice, which the agent handled by asking to confirm).
- **The silence guard, timed.** With the default 20 s: "Are you still there?" at 19 s, the goodbye at
  42 s. The hang-up timing was checked with a 5 s setting.
- **Test calls in the real database.** The first scripted calls went through the stack's API and left
  test candidates in `sazon_prod`. They were erased, and the caller now defaults to a dev stack.

## The machine matters

On the machine this was built on, a voice call is easily starved of CPU: Docker's VM, other containers
and the editor were using it, the load average was above 13, and the worker logged "VAD inference is
slower than realtime", "process is unresponsive" and lost its LiveKit and Deepgram connections. Speech was
then dropped ("heard but no words came back"), calls started 10 to 20 s late, and a scripted call stalled
for 28 s. If calls feel deaf or slow, check the load before the code.

## Not done

- **No barge-in.** A caller who talks over the agent is not heard until it finishes.
- **A Spanish speaker in an English call whose words come back garbled, not empty,** is not offered Spanish.
- **The hand-over lines are not in the transcript.**
- **Not heard by a person in the tests above.** The scripted caller proves the connection, the turns
  and the hang-up; whether the voice and the spoken read-back *sound* right needs a person listening.
- **Phone calls.** The clinic repo takes real phone calls through a SIP trunk; that needs a telephone
  provider account and is not built here.
- **The spoken filler** ("one moment") for the 4 s turns.
- **Calls are not part of the scripted suite or the simulation.** The suite exercises the same
  `handle_turn` through text; the voice-specific code (the worker, the guards) is covered by unit tests
  and the scripted caller.
