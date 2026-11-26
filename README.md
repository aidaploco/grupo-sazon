# Grupo Sazón — Driver Screening Agent

A chat agent that screens delivery-driver applicants in Spanish and English, and a recruiter tool to track every candidate. Built for a restaurant chain with 45 locations across Spain and Mexico and about 1,000 applications a week.

**Status:** M1 (the agent in a terminal) and M2 (a web chat with a live behind-the-scenes panel, and recruiter list and detail pages) are done. M3 is built on a branch: English and the Spain/Mexico wording, the FAQ, and handling of unexpected input. See `PLAN.md`.

## How it works

The agent is a **bounded tool loop**: the model reasons about each message and acts through three tools, and code is the rulebook it cannot override.

- **The model** works out what the candidate meant, says how sure it is, asks them to confirm when it is not, settles disputes, flags odd conversations, and words its replies.
- **Code** validates every value, makes every state change and disqualification, fixes the messages that matter (the opening, the read-back, the closes), and stores everything in Postgres in one transaction per turn.

```
candidate ─> turn.py ─> agent model (gpt-6.2-sol, tool loop) ─┐
                │         save_answer / resolve_confirmation / flag_for_recruiter
                │                                         ▼
                │           typed values ─> validation ─> outcome rules ─> state machine
                │                                         │
                └─ small model (gpt-6-luna): consent judge, input guard, and a parallel read of every message
                                                          ▼
                                                      Postgres
```

Guards, each added because the evaluation showed the failure it prevents:

- a saved answer's words must appear in the candidate's latest message (the model once invented a name);
- when unsure, the model asks the candidate to confirm instead of saving, and several readings are confirmed in one sentence;
- a licence "No" needs a second reading to agree before anyone is disqualified;
- a model reply goes out only if it passes a gate (no job or pay promise, no leaked instructions, asks about the right field), otherwise the fixed line goes out;
- nothing waits past 8 seconds, and the small model catches any answer the agent model heard but did not save.

**Structured output.** Every model output is a Pydantic model, and the JSON Schema the vendor is told to produce is derived from that same model (`core/schemas.py`), so what the model is asked for and what the code accepts cannot drift apart:

| Model output | Pydantic model |
|---|---|
| The agent's final reply | `LoopReply` |
| Each tool call's arguments (`save_answer`, `resolve_confirmation`, `flag_for_recruiter`) | `SaveAnswerArgs`, `ResolveArgs`, `FlagArgs`: a malformed call is refused with an error the model can read, and saves nothing |
| The small model's read of a message, its yes/no verdict, and the input guard's verdict | `TurnUpdate`, `_Verdict`, `_Screen` |
| The readings held back for confirmation (stored as JSON) | `StagedReading` |

Why it is built this way, with the numbers: [`docs/tool-loop-evaluation.md`](docs/tool-loop-evaluation.md). The conversation design: [`docs/phase1-design.md`](docs/phase1-design.md). The plan: [`PLAN.md`](PLAN.md).

## Quickstart

Requires [uv](https://docs.astral.sh/uv/), Docker and an OpenAI API key. (An Anthropic key is only needed to run either model on Claude, or for the evaluation harness.)

```bash
uv sync                                  # Python version is pinned in .python-version
docker compose up -d db                  # Postgres on localhost:5434
cp .env.example .env                     # then set OPENAI_API_KEY
uv run python -m sazon_screening.console # chat with the agent (use made-up details)
# add --lang en for an English opening, --market mx for Mexico's wording
```

The console prints the recruiter summary when the conversation ends.

Or use the web app. Everything in Docker (needs `.env` with the API key):

```bash
docker compose up --build                # http://127.0.0.1:3000, using the sazon_prod database
```

Or only the database in Docker and the rest natively (needs Node 22.13 or newer):

```bash
docker compose up -d db
uv run python -m sazon_screening.web                 # the API on 127.0.0.1:8000, using sazon_dev
cd frontend && npm ci && npm run dev                 # the web app on 127.0.0.1:3000
```

- `/` starts a candidate chat (Spain or Mexico). The chat page shows the **behind-the-scenes panel** beside it, refreshed live: per turn, what the model asked for, what code accepted or rejected and why, and whether the reply was the model's or a fixed line.
- `/recruiter` lists every conversation with a state filter; a row opens the detail page (summary, timeline, transcript, and the same trace).
- There is no login. These pages show candidates' own words, so both ports are published on localhost only. Do not expose them as they are.

## Tests and checks

```bash
uv run pytest                            # unit, store (starts a throwaway Postgres: needs Docker), behaviour
uv run ruff format --check . && uv run ruff check .
uv run pyright
cd frontend && npm run typecheck && npm run lint && npm test    # the web app
```

The behaviour tests play the model with a script, so they test the rules and gates exactly and need no API key. The simulated-candidate evaluation (`evals/simulate.py`) spends real API money; see the evaluation document for the commands.

## Configuration

Set in `.env` (see `.env.example`). The defaults are what the evaluation chose.

| Setting | Default | |
|---|---|---|
| `DATABASE_URL` | none (required) | Postgres. `.env.example` uses `sazon_dev` (console, API run natively, evals). `docker compose up` sets its own `sazon_prod`, the only database the Docker web UI shows. The evals refuse `sazon_prod` |
| `OPENAI_API_KEY` | none | Required while `AGENT_PROVIDER=openai` (the default) |
| `ANTHROPIC_API_KEY` | none | Only to run a model on Claude (either seat), and for the evaluation harness |
| `AGENT_PROVIDER` | `openai` | Which vendor runs the conversation: `openai` or `anthropic` |
| `AGENT_MODEL` | `gpt-6.2-sol` | Runs the conversation. `claude-sonnet-5-5` (with `AGENT_PROVIDER=anthropic`) was the first choice and ties it on accuracy; see `docs/model-comparison.md` |
| `SMALL_PROVIDER` / `SMALL_MODEL` / `SMALL_EFFORT` | `openai` / `gpt-6-luna` / `none` | The small model: consent judge, the safety-net read and the input guard. `anthropic` / `claude-haiku-5-5` (effort unset) matched it and is one setting away |
| `AGENT_EFFORT` | `low` | Fastest and cheapest setting with no loss of accuracy in the measured runs |
| `LOOP_DEADLINE_S` | `8` | Longest a candidate waits before a fixed line goes out |
| `API_BASE_URL` | `http://127.0.0.1:8000` | Read by the web app (`frontend/`) at request time: where its `/api/*` calls go. Compose sets it to `http://api:8000` |

## What is not here yet

Recruiter actions and analytics, input guardrails, the evaluation gate in CI, follow-up messages to silent candidates, and the design documents (ATS API, WhatsApp, deployment, scale). All are in the plan. The service-area list is a placeholder, and the FAQ entries are assumed, since neither was provided.

## Known limits

- The evidence behind the model choice comes from simulated candidates and small samples; many differences are inside the error bars.
- On the model that was measured, messages with four or more facts can still be slow (p95 4.6 s, none over the 8-second limit in 345 messages); if one is, progress is kept and the candidate may get a fixed line for that message.
- Facts a candidate volunteers before giving consent are not stored (privacy by design), so they are asked again.
- The recruiter pages have no login (the assignment does not ask for one), so they are for local use only. WhatsApp is a design document, not a channel.
