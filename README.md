# Grupo Sazón — Driver Screening Agent

A chat and voice agent that screens delivery-driver applicants in Spanish and English, plus a recruiter tool to track every candidate. Built for a restaurant chain with 45 locations across Spain and Mexico and about 1,000 applications a week, where most applicants never answer a recruiter's call and most recruiter time goes to people who do not qualify.

An applicant chats (or talks); the agent collects eight answers (full name, licence, city, availability, schedule, delivery experience and platform, start date); and the conversation ends in a state a recruiter can act on: `qualified`, `disqualified` (no licence, or outside the service area), `needs_review`, or `abandoned`, with a summary of what was said.

**What this changes for Grupo Sazón.** Today 13 recruiters make about 195 calls a day, roughly 975 a week on a five-day week. With 60% unanswered, about 390 of those calls reach anyone, and 80% of recruiter time goes to people who do not qualify. With the agent, every applicant gets a reply in seconds, at any hour, in the channel they applied from, and the first screening takes a few minutes of chat they start themselves. Recruiters open only `qualified` and `needs_review` cases, each with a summary, so their calls go to people who have already passed the licence, city, availability and start-date checks, and the rest are closed politely in code. The model cost is about **$10 a week at 1,000 applications**: about $0.0095 a conversation for the agent model, measured with one-round turns (the earlier two-round turn was about $0.012 to $0.013, so $13 a week), plus a small amount for the guard model.

Only the cost is measured. The rest is arithmetic from the brief's numbers: nothing here has been tried on real applicants, so the real completion and qualified rates, and the recruiter time saved, are what a pilot would show.

> **This is a demo project.** Grupo Sazón is a fictional client. Every applicant, name and conversation in the screenshots and samples is invented or simulated. The service-area list and the FAQ were not provided, so they are assumptions (marked ASSUMED where they appear). The recruiter pages have no login: run it on your own machine only.

![The candidate chat with the behind-the-scenes panel: the conversation on the left, and for each message on the right what the model asked code to do, what code accepted, whether the reply was the model's or a fixed line, and the guard's verdict](docs/images/chat-behind-the-scenes.jpg)

A finished Spanish conversation. The panel on the right is the **behind-the-scenes view**: the last message ended the conversation, so the read-back and the closing were fixed text, and the state went from `in progress` to `qualified`.

## How it works

```mermaid
flowchart LR
    A([Applicant]) -->|chat| W[Next.js app]
    A -->|call| LK[LiveKit room]
    LK <-->|audio| V[Voice worker<br/>Deepgram hears and speaks]
    W -->|/api| API[FastAPI]
    API --> T[One turn]
    V --> T
    T --> G{{Input guard<br/>small model}}
    G -->|flagged| F[Fixed redirect]
    G -->|ok| L[Agent model<br/>tool loop:<br/>save_answer,<br/>resolve_confirmation,<br/>flag_for_recruiter]
    L -->|tool calls| C[Code: validation,<br/>outcome rules,<br/>state machine]
    C --> DB[(Postgres)]
    SW[Sweeper] -->|stall, nudge, abandon| DB
    R([Recruiter]) --> W
    DB -.-> R
```

```mermaid
stateDiagram-v2
    [*] --> new
    new --> in_progress: opening sent
    in_progress --> qualified: all answers valid and confirmed
    in_progress --> disqualified: no licence, or out of area
    in_progress --> needs_review: unclear licence or an unvalidated answer
    in_progress --> stalled: 10 min quiet
    stalled --> in_progress: any reply
    stalled --> abandoned: 72 h quiet
    in_progress --> abandoned: consent declined
```

- **A bounded tool loop.** The model reads each message and acts through three tools (`save_answer`, `resolve_confirmation`, `flag_for_recruiter`). **Code decides:** it validates every value, makes every state change and every disqualification, and fixes the messages that matter (the opening, the read-back, the closes). "No licence" disqualifies in code, never on the model's judgement.
- **Guards, each added because a real run showed the failure.** A saved answer's words must appear in the applicant's message (the model once invented a name); when unsure the agent asks to confirm; a model reply goes out only if it passes a gate (no job or pay promise, no leaked instructions); an input guard screens every message for injection and abuse. Details in [`docs/architecture.md`](docs/architecture.md).
- **One-round turns.** A plain accepted answer is one model call; the code asks the next question. Median turn 3.0 s to 1.7 s at the same accuracy ([`docs/architecture.md`](docs/architecture.md#one-round-turns)).
- **Voice.** A call in the browser on LiveKit and Deepgram, through the same `handle_turn`, with call limits, a spoken read-back and a regression suite of scripted spoken calls ([`docs/voice.md`](docs/voice.md)).
- **Follow-ups.** An applicant who goes quiet is stalled after 10 minutes, nudged at about 4 and 24 hours (never 21:00 to 08:00 local), and abandoned at 72 hours, by a small worker that reads only the database.
- **Privacy.** Nothing is stored before consent; a candidate can be erased in one transaction (and is, automatically, after 180 days).
- **Recruiter tool.** The list with an analytics strip, a detail page with the summary, transcript, timeline and trace, and advance, reject and correct actions with an audit trail.

## What it looks like

![The candidates page: an analytics strip (started, completed, average time, where applicants stop, what disqualified people), a state filter, and a table with city, state, market and channel](docs/images/recruiter-list.jpg)

The recruiter's list, with simulated applicants. The strip counts how many started and finished, how long it took, where people stop answering and why people were disqualified; the last column says whether the conversation was typed or spoken.

![A recruiter's view of a finished spoken call: the summary with every field, the recruiter actions, and the transcript](docs/images/recruiter-detail-voice.jpg)

A finished call in Mexican Spanish (a scripted caller with a Mac voice into a real LiveKit room). The summary, the transcript and the timeline are the same for a call as for a chat.

![The chat page at the start: the opening message, the behind-the-scenes panel empty, and the Talk instead of typing button above the text box](docs/images/chat-voice-button.jpg)

A new chat. **Talk instead of typing** starts a call about the same conversation; the button appears only where the voice keys are set (all four: LiveKit and Deepgram).

## Quickstart

Needs [uv](https://docs.astral.sh/uv/), Docker and an OpenAI API key. (An Anthropic key is only needed to run either model on Claude, or for the evaluation harness.)

```bash
cp .env.example .env                     # then set OPENAI_API_KEY
docker compose up -d --build             # http://127.0.0.1:3000; starts the voice worker too
```

| Service | Address |
|---|---|
| Candidate chat and recruiter pages | http://127.0.0.1:3000 (`/` starts a chat, `/recruiter` lists candidates) |
| API | http://127.0.0.1:8000/api (`/health`, `/conversations`, `/recruiter/...`) |
| Postgres | localhost:5434 (`sazon_prod` for the stack, `sazon_dev` for the console and the evals) |

Use made-up details. There is no login (the assignment does not ask for one), so both web ports are published on localhost only; do not expose them as they are.

For a spoken call, add `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET` and `DEEPGRAM_API_KEY` to `.env` and run `docker compose up -d --build`. Use the computer's own microphone: Bluetooth earbuds drop to low quality when their microphone is on. Details in [`docs/voice.md`](docs/voice.md).

To run it in a terminal, or natively against a database in Docker:

```bash
uv sync                                  # Python version is pinned in .python-version
docker compose up -d db                  # Postgres on localhost:5434
uv run python -m sazon_screening.console # chat in the terminal; --lang en, --market mx
uv run python -m sazon_screening.web     # the API on 127.0.0.1:8000, using sazon_dev
uv run python -m sazon_screening.worker  # the sweeper (follow-ups); docker compose starts it too
cd frontend && npm ci && npm run dev     # the web app on 127.0.0.1:3000 (Node 22.13 or newer)
```

## Tests and evals

```bash
uv run pytest                            # unit, store (starts a throwaway Postgres: needs Docker), behaviour, API
uv run ruff format --check . && uv run ruff check .
uv run pyright                           # covers src, tests and evals
cd frontend && npm run typecheck && npm run lint && npm test
uv run python -m evals.smoke             # the CI gate against the real agent (spends about $0.20)
uv run python -m evals.suite --runs 5    # the full scenario suite with its gate (about $2.50)
uv run python scripts/mutate.py          # break the code on purpose; the tests must notice (no model calls)
scripts/voice_dev.sh start && uv run --extra voice python scripts/voice_suite.py   # six scripted spoken calls
```

- **1,218 Python tests and 106 frontend tests**, in layers: unit; store tests against a real throwaway Postgres (including a race where eight turns start from the same version and exactly one wins); behaviour tests where a scripted model plays the tool calls, so the rules are tested exactly with no key; and the API.
- **The scenario suite** runs 15 scenarios (the brief's edge cases and more: licence, language switch, silence, injection, duplicate delivery) five times each against the real model, with a gate: a critical scenario (licence, out of area, pay and "am I hired", injection, duplicate delivery) must pass every run, the rest 90%. 75 of 75 pass.
- **Simulated applicants** (a model plays each applicant with a hidden true profile and a way of texting) score every conversation against the truth: right final state, no false disqualification, answers stored correctly, no unsafe reply, no reply in the wrong language.
- **The tests were tested:** a script breaks the code on purpose in 95 places and checks that a test notices (89 caught; the other six cannot change behaviour: a database pre-filter, or a second guard that the rule code applies again).
- **CI** runs lint, types, tests with 80% coverage, the frontend checks, the Docker build, a secrets scan and a smoke of the real agent.

How each was measured, and its limits, is in [`docs/verification.md`](docs/verification.md).

## Why these models

The agent runs on **`gpt-6.2-sol`** at low reasoning effort and a small model, **`gpt-6-luna`**, does the consent judging, the guard and a safety-net read of every message. Both on one vendor and one key. The choice was measured, not assumed: four models ran 192 simulated conversations with the prompts, the guard and the deadline held fixed.

| | Sonnet 5.5 | gpt-6.2-sol | Haiku 5.5 | gpt-6-luna |
|---|---|---|---|---|
| Right end state (of 48) | 48 | 48 | 47 | 48 |
| Conversations replied to in the wrong language | 0 | 0 | 11 | 6 |
| Latency, p95 | 6.6 s | 4.6 s | 6.0 s | 4.6 s |
| Messages that hit the 8 s deadline | 4 of 349 | 0 of 345 | 13 of 387 | 2 of 348 |

Haiku and Luna were ruled out as the conversation model because they sometimes answer in the wrong language. Sonnet and Sol tied on accuracy; Sol had the steadier tail latency and costs about $0.013 a conversation against about $0.045 for Sonnet. Sonnet is one setting away. The small model was a separate, smaller test (24 conversations and the guard on 103 messages, all identical to Haiku's): Luna missed one pre-registered threshold (stated facts stored wrong, 9.0% against a limit of 8%, which turned out to be a scoring artefact), and was chosen anyway so that the whole system runs on one vendor and one key. Its consent judge and safety net are barely tested. The prompts were written against Claude, the applicants are simulated and 48 conversations per model only show large gaps. The full record, with the decision rule written before the run, is [`docs/model-comparison.md`](docs/model-comparison.md); why the agent is a tool loop at all is [`docs/tool-loop-evaluation.md`](docs/tool-loop-evaluation.md).

## Key decisions, and what I rejected

| Decision | Chosen | Rejected, and why |
|---|---|---|
| Agent shape | A bounded tool loop: one agent, three tools, nothing that writes to the database | Fixed lines (feels robotic); a model that only words the reply (never reasons about the conversation); several agents (nothing to hand off between them) |
| Who decides | Code owns validation, every state change and every disqualification; the model hands over a typed reading and a certainty | Letting the model decide who qualifies: it can be talked into anything, and pattern-matching free text was the main source of wrong answers |
| Storage | Postgres. A turn is one transaction with a conditional update on state and version; history is insert-only; no lock is held across a model call | SQLite or Redis: the design needs `SKIP LOCKED`, partial unique indexes and real transactions |
| Disqualifying | "No licence" needs two readings to agree; unclear answers get up to four re-asks (two for availability); a person is asked to step in only as a late safety valve | Handing over after two failed turns: the screening runs without a person in the conversation, so the agent gets more chances to settle things itself |
| Turns | One-round: a plain accepted answer is one model call; anything that needs the model's own words takes a second. Median turn 3.0 s to 1.7 s, same accuracy, about a fifth cheaper | Two model calls on every turn: the reply waited for a second call that mostly repeated a fixed question. The price is more fixed-line replies (9.4% of turns against 6.7%) |
| The FAQ | About fourteen assumed entries in the prompt, deferring every client fact (pay, contract, vehicle) to a recruiter | Retrieval: the assignment asks for a *provided* FAQ and none was provided; the entries fit in the prompt |
| The guard | A small-model verdict beside the loop; a flagged turn is dropped whole; if the guard fails it carries on | A blocking call before the loop (a wait on every message), or failing closed (a provider hiccup would cost an applicant a turn; the code-side gates still bound what any message can do) |
| Voice | A call in the browser on LiveKit and Deepgram, with `handle_turn` unchanged in the middle; a call keeps the language chosen on the page | A hand-over between a Spanish and an English voice mid-call: built, tried and removed because it made calls slower and harder to talk to ([`docs/voice.md`](docs/voice.md)) |
| Frontend | Next.js 16, React 19, Tailwind 4, as its own service behind a small JSON API | Server-rendered pages: the first version, and it looked dated |
| Recruiter login | None for now | Building auth the assignment does not ask for |

## Against the brief

| Asked for | Status | Where |
|---|---|---|
| Phase 1: process design | Done | [`docs/phase1-design.md`](docs/phase1-design.md) |
| Conversational agent, validation, history, storage, summary, error handling | Done | `src/sazon_screening/core/`, Postgres, the recruiter record |
| Structured JSON output with all screening fields | Done | `data` in `GET /api/recruiter/conversations/{id}` (typed values, status, the applicant's words) |
| Recruiter tool | Done | `/recruiter`: list, analytics, detail, advance, reject, correct, erase |
| LLM choice, justified | Done | [Why these models](#why-these-models) |
| Voice, browser-based | **Done** | [`docs/voice.md`](docs/voice.md) |
| Multi-language (extra: code-switching) | Done in text; a call keeps its language | Sample 3 is a mixed conversation |
| Guardrails | Done | Input guard, reply gate, consent, retention, erasure |
| Analytics | Done | The strip: completion, drop-off stage, average time |
| Re-engagement | Done | The sweeper: stall, two nudges, abandon |
| ATS integration design | Design only | [`docs/ats-integration.md`](docs/ats-integration.md) |
| Tests and evals | Done | [Tests and evals](#tests-and-evals) |
| Deployment design | Design only | [`docs/deployment.md`](docs/deployment.md) |
| Sentiment analysis, interview scheduling | **Not built** | |
| RAG over a provided FAQ | **Not done**: none was provided; the FAQ is assumed and sits in the prompt | |
| Sample conversations | Done | [`docs/sample-conversations.md`](docs/sample-conversations.md): five runs, including a correction and a spoken call |
| Demo video | *(link to be added)* | |

## Configuration

Set in `.env` (see `.env.example`). The defaults are what the evaluation chose.

| Setting | Default | |
|---|---|---|
| `DATABASE_URL` | none (required) | Postgres. `.env.example` uses `sazon_dev` (console, API run natively, evals). `docker compose up` sets its own `sazon_prod`, the only database the Docker web UI shows. The evals refuse `sazon_prod` |
| `OPENAI_API_KEY` | none | Required with the defaults, which run everything on OpenAI |
| `ANTHROPIC_API_KEY` | none | Only to run a model on Claude (either seat), and for the simulated-applicant evaluation (`evals/simulate.py`), where Claude Haiku plays the applicant. The tests, the smoke gate, the scenario suite and CI need only the OpenAI key |
| `AGENT_PROVIDER` / `AGENT_MODEL` / `AGENT_EFFORT` | `openai` / `gpt-6.2-sol` / `low` | Runs the conversation. `anthropic` / `claude-sonnet-5-5` is one setting away |
| `SMALL_PROVIDER` / `SMALL_MODEL` / `SMALL_EFFORT` | `openai` / `gpt-6-luna` / `none` | Consent judge, the safety-net read and the input guard. `anthropic` / `claude-haiku-5-5` (effort unset) is one setting away |
| `LOOP_DEADLINE_S` | `8` | Longest an applicant waits before a fixed line goes out |
| `LIVEKIT_URL` / `LIVEKIT_API_KEY` / `LIVEKIT_API_SECRET` / `DEEPGRAM_API_KEY` | none | Voice (a call in the browser). Without all four the button does not appear and the voice worker says what is missing and exits |
| `VOICE_MAX_CALL_S` / `VOICE_SILENCE_S` / `VOICE_DAILY_CAP` | `600` / `20` / `50` | Call length limit, quiet before "are you still there?", and calls started per day |
| `STALL_AFTER_MINUTES` / `NUDGE_AFTER_HOURS` / `ABANDON_AFTER_HOURS` | `10` / `[4, 24]` / `72` | When a silent applicant is stalled, nudged and abandoned. Fractions are allowed, so a demo can use seconds. `QUIET_HOURS_START` / `QUIET_HOURS_END` (`21` / `8`) are the local hours with no nudges |
| `RETENTION_DAYS` / `RETENTION_EVERY_S` | `180` / `3600` | How long after a candidate's last activity everything about them is erased, and how often the worker looks. The period is an assumption: the brief gives none |
| `API_BASE_URL` | `http://127.0.0.1:8000` | Read by the web app at request time: where its `/api/*` calls go. Compose sets it to `http://api:8000` |

## Repository layout

```
src/sazon_screening/
  core/           rules, state machine, the tool loop, fixed lines (standard library and Pydantic only; a test enforces it)
  adapters/       Postgres store and migrations, the OpenAI and Anthropic adapters
  web/            the FastAPI app and routes
  voice/          the voice worker, the token helper, spoken wording
  worker.py       the sweeper: stall, nudge, abandon, retention
  console.py      chat in the terminal
frontend/         Next.js app: the chat, the recruiter pages, the call button
evals/            scenario suite, simulated applicants, the CI smoke, personas
scripts/          mutation testing, the voice suite and its dev stack
tests/            unit, store, behaviour, web
docs/             design, evaluations, voice, ATS and deployment designs, sample conversations
compose.yaml      db, api, worker, voice worker, web
```

## What I would do next

- **The real FAQ.** If it is large, a retrieval step in front of the prompt; the agent already defers anything it cannot answer to a recruiter.
- **Scale to 10,000 applicants a week.** Untested. [`docs/deployment.md`](docs/deployment.md) works the numbers from the measured per-turn figures (about $0.0095 to $0.013 a conversation, depending on the turn) and finds the vendors' rate limits and tail latency, not our servers, are the limit. The first step is a load test with the model stubbed, then a small pilot.
- **Phone calls and WhatsApp.** Today the voice agent is a call in the browser. Real phone calls need a telephone line into LiveKit; WhatsApp needs a channel port with a webhook and approved templates for the nudges.
- **Calls that can change language.** Built and removed; the measurements are in `docs/voice.md` for whoever tries again.
- **The applicant corrects themselves.** Today only a recruiter can correct an answer (with a reason, and marked as theirs). The better path is for the applicant to reopen the chat and fix their own, with the old one kept and the recruiter flagged. It needs a way to know who is writing; a phone-number channel would give it.
- **Recruiter login**, then the audit rows name a person, not just "recruiter".
- **The market from the channel,** not a choice on the start page: on a real channel it comes from the number or the job-ad link.
- **Tune the prompts for the model that runs them.** They were written against Claude. Re-run the model comparison on a larger sample.

## Known limitations

- The evidence behind the model choices comes from simulated applicants and small samples; many differences are inside the error bars.
- Voice: no person has been measured on it beyond the author's own calls. A call cannot change language, speech recognition misses words on a busy machine, and a caller who talks over the assistant is answered late. See [`docs/voice.md`](docs/voice.md).
- Messages with four or more facts can still be slow on any model; if one hits the 8-second limit, progress is kept and the applicant may get a fixed line for that message.
- Facts an applicant volunteers before giving consent are not stored (privacy by design), so they are asked again.
- A message the input guard flags is dropped whole, including any real answer in it. The guard fails open: if it errors or is slow the message goes through, with the code-side gates still in force.
- A nudge reaches a web applicant only while their chat is open (it polls every 5 seconds); the web has no push.
- Languages other than Spanish and English are understood and the answers are stored correctly, but the agent keeps replying in Spanish.
- Erasure reaches our database only. It does not reach the model and speech vendors' own logs, backups or application logs, and a request to erase a person has to cover those through the vendors and the hosting.
- The recruiter pages have no login, so they are for local use only. All three published ports (web, API and the database on 5434, which has the default password) are bound to `127.0.0.1`.

## Documents

**Start here**

- [`docs/phase1-design.md`](docs/phase1-design.md): the Phase 1 process design: stages, rules, fields, tone, edge cases and outcomes.
- [`docs/sample-conversations.md`](docs/sample-conversations.md): five real runs, printed as stored.
- [`docs/architecture.md`](docs/architecture.md): how it works in detail: the guards, recruiter actions, analytics, structured output, layering and one-round turns (with what was measured).

**Evidence**

- [`docs/model-comparison.md`](docs/model-comparison.md) and [`docs/tool-loop-evaluation.md`](docs/tool-loop-evaluation.md): the model choice and why the agent is a tool loop, with the measurements.
- [`docs/verification.md`](docs/verification.md): how it was tested: the test layers, the full evaluation suite and the input guard measurement.
- [`docs/voice.md`](docs/voice.md): the voice channel, with what was measured.

**Designs, not built**

- [`docs/ats-integration.md`](docs/ats-integration.md), [`docs/deployment.md`](docs/deployment.md).

**Project**

- [`PLAN.md`](PLAN.md): the build plan, milestones, decisions, assumptions and open questions.
- Demo video: *(link to be added)*
