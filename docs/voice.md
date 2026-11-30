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
   day's cap is not used up, then returns a LiveKit token that is good for 15 minutes to join (`VOICE_TOKEN_TTL_S`). The key and secret never
   leave the server; the token's dispatch carries the conversation id.
3. The browser joins the LiveKit room with `livekit-client` and publishes the microphone.
4. Joining dispatches the voice worker (`python -m sazon_screening.voice`), which speaks the stored
   opening (or the last question, if the applicant is picking the chat back up).
5. Deepgram turns speech into text (an answer given over the assistant's own sentence is skipped by LiveKit, so everything the caller said that has not been answered is read together at the next turn, and answered once the assistant stops if nothing follows). Each finished sentence is handed to `Call.hear`, which runs
   `handle_turn` once under a key taken from the database (the count of messages already stored), so a
   restarted worker cannot commit the same turn twice. The reply is spoken by Deepgram.
6. Everything lands in the same message table, so the recruiter sees one transcript, and a **Channel**
   column says Voice or Text (Voice if anything was said on a call). No audio is stored by us, only text; see "What is kept" below.
7. When the conversation ends the assistant says its closing line, leaves, and the worker deletes the
   room. The page ends its call as soon as the assistant leaves, so nobody has to hang up.

LiveKit's own model slot is unused: the session gets a placeholder model and the reply is produced by
overriding `llm_node`. Without a placeholder LiveKit never answers, which cost a failed first run.

## Choices, and why

| Choice | Why |
|---|---|
| One-round turns | A plain answer is one model call. It took the felt wait from about 4.2 s to about 2.5 s ([`architecture.md`](architecture.md#one-round-turns)). Every turn runs this way, text and voice |
| Not interruptible while it thinks or speaks | `handle_turn` saves the state before the reply is spoken. If the caller cut in, the state would have moved past a question they never heard |
| No preemptive generation | It starts a turn on a partial transcript. A turn must be committed once, on the whole sentence |
| 0.5 to 1.2 s of quiet ends a turn | The clinic repo's setting; shorter cut people off, longer added to every wait |
| The conversation is created by the page, not the worker | The page knows the language and market; the worker only checks the conversation is unfinished |
| The read-back is spoken as sentences | Read aloud, "driver's licence: yes; city: Madrid; ..." sounds like a form. `voice/spoken.py` says the same answers as a few sentences. The page keeps the written recap |
| One voice per language, handed over when the language changes | English: Thalia. Spanish: Javier, for both markets (a Mexican voice that also speaks English, picked by ear; the Peninsular and other Mexican voices were tried and did not sound right). Recognition is pinned to `en-US`, `es` or `es-419`. A caller who changes language is handed to the other language's step, which has its own recognition and voice (below) |
| Transcripts only | The transcript is the only record we keep. The worker turns LiveKit's recording off explicitly and opts out of Deepgram's model improvement (see "What is kept") |
| LiveKit and Deepgram in an optional extra | The API, the sweeper and CI never install the heavy parts (ML voice-activity detection). `livekit-api`, which only mints tokens, is a normal dependency |

## Changing language during a call (tried, removed)

A call keeps the language chosen on the page, with one voice for it (Thalia for English, Javier for
Spanish) and recognition pinned to it. A hand-over to the other language's voice was built, tested with
scripted calls and then **removed**: in real use it made the agent slower and harder to talk to, it needed
the caller to be understood before it could notice they were not, and the detection kept changing with
every measurement. It is in git history (the commits named "language hand-over").

What was learned, for whoever returns to it:

- English-only voices read Spanish badly and Spanish voices read English badly. Switching voice during a
  call means a new step with its own recognition and voice, which LiveKit supports (`update_agent`), as
  the clinic repo does.
- Measured on 20 clean synthetic lines, Spanish spoken to an English recognizer came back empty half the
  time and garbled the rest, with confidence that does not tell right from wrong ("miyamo marta hill" at
  0.94). English spoken to a Spanish recognizer was mostly understood (8 of 10).
- Deepgram's multilingual mode tags the language of each transcript. Live, English lines were all tagged
  English with the right words, and Spanish lines came back as Spanish (5 of 9), as Italian (3 of 9, for
  short phrases such as "tiempo completo" and "me llamo") or empty. Anything tagged other than English was
  Spanish, so it identifies the language but is not accurate enough to screen on.
- Keyterm prompting did help what was actually going wrong in real calls: see "Recognition" below.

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
docker compose up -d --build                    # the stack, voice worker included
scripts/voice_dev.sh start                      # or: a separate dev API and worker on sazon_dev
uv run --extra voice python scripts/voice_caller.py            # a scripted spoken call (macOS)
```

Needs `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET` and `DEEPGRAM_API_KEY` in `.env`; without
all four the button does not appear, and the voice worker says what is missing and exits. The scripted caller speaks with macOS `say`, so only the agent's side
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

## Recognition

Place and platform names are given to recognition as keyterms (`voice/terms.py`). Measured on spoken
lines, Spanish place names said inside an English sentence by a Spanish-voice speaker (the realistic
Mexican applicant) were heard right 3 times in 10 without keyterms and 8 in 10 with them. "Glovo" stopped
coming back as "Globo" or "Gluvo", in English and in Spanish. Synthetic voices, small sample. It is not free: Deepgram bills keyterm prompting as an add-on, about $0.0013 a minute against about $0.0048 for recognition itself (its pricing page when this was written, which labels the base rate as promotional), so roughly a quarter more per call minute.

## What is kept

- **Our database:** the transcript only, as messages. The call's own lines ("are you still there?", the
  goodbye) are in it too.
- **LiveKit Cloud:** until this was fixed, nothing set `record`, so the session followed the project's
  setting, and the job requests said `enable_recording: true`: LiveKit was recording audio, transcripts,
  traces and logs for every call. The worker now passes `record=False`. Checked in the code, not on the
  LiveKit side: look at the project's settings if this matters.
- **Deepgram:** the worker opts out of Deepgram's model improvement program (`mip_opt_out`). Deepgram's
  own retention of what it processed is theirs to state.
- **Logs:** the worker logs when speech was heard and whether words came back, with lengths and never
  the words.

## The machine matters

On the machine this was built on, a voice call is easily starved of CPU: Docker's VM, other containers
and the editor were using it, the load average was above 13, and the worker logged "VAD inference is
slower than realtime", "process is unresponsive" and lost its LiveKit and Deepgram connections. Speech was
then dropped ("heard but no words came back"), calls started 10 to 20 s late, and a scripted call stalled
for 28 s. If calls feel deaf or slow, check the load before the code.

## Not done

- **No barge-in.** A caller who talks over the agent does not interrupt it. What they said is kept and read with their next turn, but the turn it belonged to is answered late.
- **A speech failure ends the call.** If Deepgram or the network fails for good (a DNS outage in the container was seen), the call ends, the page goes back to the text box and the reply that could not be spoken is in the transcript.
- **A call cannot change language.** A caller who starts in English and speaks Spanish is not understood well; they need a new call in Spanish from the page.
- **Not heard by a person in the tests above.** The scripted caller proves the connection, the turns
  and the hang-up; whether the voice and the spoken read-back *sound* right needs a person listening.
- **Phone calls.** The clinic repo takes real phone calls through a SIP trunk; that needs a telephone
  provider account and is not built here.
- **The spoken filler** ("one moment") for the 4 s turns.
- **Real calls are not part of CI.** `scripts/voice_suite.py` runs six scripted spoken calls (English and
  Spanish happy paths, no licence, a correction at the read-back, silence, an impatient caller) against
  the dev stack and checks the ending, the closing, the room and the worker log. It needs keys and a Mac,
  so a person runs it after any change to the voice code.
