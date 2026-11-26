# Grupo Sazón — Driver Screening Agent: Phase 2 Build Plan

> **Partly superseded.** The turn lifecycle (§4), the LLM choice (§0), the re-ask limit and recruiter auth (dropped for now) changed after the build began: see `PLAN.md` and `docs/tool-loop-evaluation.md`. This document is kept as written for the design reasoning behind the data model and the milestones.

Aida Ploco · for review; nothing here is built yet. "P1 §n" is a section of the Phase 1 design.

## 0. Decisions I need from you

| # | Choice | Recommendation | Why, and what I rejected |
|---|---|---|---|
| 1 | LLM | Anthropic small tier (Claude Haiku 5.5) for every call, with the mid tier (Sonnet 5.5) as a one-line settings change. Exact id pinned in settings. | Schema-enforced structured output, strong Spanish, lowest cost and latency tier. Effort pinned low. It takes no temperature setting, which is why every eval runs three times. Fallback: the OpenAI small model the clinic repo runs on, a config switch behind the adapter; I run the evals on both on day 1 and keep the better one. |
| 2 | Web framework | FastAPI | Pydantic request models, generated OpenAPI reused for the ATS spec, `TestClient`. The clinic server is aiohttp and mostly LiveKit token minting; it does not carry over. |
| 3 | Recruiter UI | Server-rendered Jinja2 templates plus about 50 lines of plain JS | One language, no build step. Rejected: the clinic's Vite/React/TypeScript `web/`, a second toolchain and CI job for two pages. |
| 4 | Database | Postgres 17 in `compose.yaml` | I need `FOR UPDATE SKIP LOCKED`, advisory locks, JSONB and partial unique indexes. SQLite has none of the first two, so no fallback. |
| 5 | Recruiter auth | `recruiters` table (email, argon2 hash) created by a CLI command; signed session cookie; CSRF token on every POST | Simplest mechanism that gives each audit row a real person. Not SSO, no MFA; I will say so. Rejected: HTTP Basic (no logout) and the clinic's localhost-only check (not authentication). |
| 6 | Voice | Not in the build. Stretch, started only if every SHOULD item is green by the end of day 2 | A half-working voice demo costs more than it earns. Cost in §8. |
| 7 | Repo | `grupo-sazon-screening` | Superseded: the repository is `grupo-sazon`, package `sazon_screening`. |
| 8 | Visibility | Private, reviewers invited | Public only if the assignment requires it, after a full-history gitleaks pass. |

**Cost per candidate (estimate; prices are illustrative, check current pricing).** About 12 turns per clean run (P1 §5). "One LLM call per turn" means one conversational call; the input guardrail is a second small one and the yes/no judge adds two.

| Call | Count | Input tokens | Output tokens |
|---|---|---|---|
| Extract + reply | 12 | 12 × 2,100 = 25,200 (1,500 prompt + ~600 average history) | 12 × 400 = 4,800 (thinking included) |
| Input guardrail | 12 | 12 × 400 = 4,800 | 12 × 20 = 240 |
| Yes/no judge | 2 | 400 | 20 |
| **Total** | 26 | **~30K** | **~5.1K** |

At a small-tier price of $0.10 / $0.50 per million tokens: 0.030 × 0.10 + 0.0051 × 0.50 ≈ **$0.006 per candidate**. At a mid-tier $2 / $10: ≈ **$0.11**. Latency: two sequential calls per turn, which text chat tolerates.

## 1. What we are building

A chat agent that screens driver applicants exactly as Phase 1 describes, and a small web app where recruiters track every candidate. The model proposes; code validates, decides and words every message that matters. All state lives in Postgres, so a restart loses nothing.

```
candidate browser ─┐                                   ┌─ LLM adapter (one vendor file)
console / evals  ──┼─> MessagingChannel ─> turn.py ────┤
(WhatsApp: design) ┘         │           (lifecycle)   └─ guardrails, yes/no judge
                             │                │
                             │      validation ─> outcomes ─> state machine
                             │                │
                             └────────── Postgres ──────────┐
                                  ▲           ▲             │
                    worker (sweeper + jobs)   └── recruiter app (list, detail, actions, analytics)
evals/run.py drives turn.py through the console channel with a fake clock
```

## 2. Repository layout

```
grupo-sazon-screening/
  pyproject.toml            Python >=3.13,<3.14
  compose.yaml              db, web, worker
  .env.example, README.md
  docs/                     phase1-design.md, ats-api.md, whatsapp.md, deployment.md
  .github/workflows/ci.yml  gitleaks, ruff, pytest, eval smoke
  src/sazon_screening/
    settings.py             pydantic-settings; missing config stops startup
    core/                   no web, no database driver, no vendor imports
      models.py             TurnUpdate (extra=forbid), CandidateContext, field enums
      states.py             State enum, TRANSITIONS table, transition() raises on an illegal move
      validation.py         one pure function per field -> (value, Outcome)
      outcomes.py           Outcome -> line id, retryable, next step
      lines.py              canonical ES/EN lines by id; Spain/Mexico overlay
      prompts.py            first_contact(), resume(), reengagement() from CandidateContext
      guardrails.py         input verdict, output checks
      confirm.py            yes/no judge
      summary.py            recruiter summary built by code from fields, never by the model
      turn.py               handle_turn(): the lifecycle in §4
      ports.py              LLM, Store, MessagingChannel, Clock protocols
    adapters/
      anthropic_llm.py, openai_llm.py   the only files that import a vendor SDK (llm_common.py: what they share)
      store_pg.py           SQL; migrate(); migrations/001_init.sql
      channels/web.py, channels/console.py
    web/
      app.py                FastAPI factory, correlation id middleware
      chat.py, recruiter.py, auth.py, templates/, static/chat.js
    worker.py               sweeper tick and job claim loop
    privacy.py, tracing.py  scrubbing, PII-free spans
  evals/                    run.py, scenarios.yaml, personas.py
  tests/                    unit/, store/, behaviour/, web/
```

**Dependency rule.** `core/` imports only the standard library, pydantic and itself. `adapters/` and `web/` import `core/`, never the reverse. A unit test walks the AST of `core/` and fails on any other import. Why: the flow runs against a fake LLM, and a vendor swap touches one file.

## 3. Data model and state machine

| Table | Key columns | Constraints |
|---|---|---|
| `candidates` | id, phone_e164 (nullable), created_at, erased_at | unique phone where not null |
| `conversations` | id, candidate_id, channel, market (es/mx), state, consented_at, outcome_reason, pending_field, pending_outcome, pending_since, language, fields jsonb, reask_counts jsonb, flagged, disposition, nudges_sent, version, started_at, ended_at | CHECK on state; index (state, pending_since) |
| `messages` | id, conversation_id, channel, direction, turn, external_message_id, delivery_key, body, line_id, language, created_at, processed_at | unique (channel, external_message_id) on inbound; unique delivery_key on outbound |
| `transitions` | id, conversation_id, from_state, to_state, trigger, actor, at | insert only |
| `field_history` | id, conversation_id, field, value jsonb, status, source (candidate/correction/recruiter), outcome, message_id, at | insert only |
| `jobs` | id, kind, conversation_id, run_at, dedupe_key, attempts, locked_at, done_at, last_error | unique dedupe_key; claimed with `FOR UPDATE SKIP LOCKED` |
| `audit_events` | id, at, actor, action, conversation_id, request_id, details jsonb | unique request_id |
| `recruiters` | id, email, password_hash | |

Candidates and conversations are separate because P1 §2 opens a new conversation on reapply. `fields` is the current view; `field_history` is the record, and a correction appends a row. `pending_field` is stored because drop-off by stage cannot be computed from `state` alone.

**Transitions** are P1 §2's table, unchanged, as a dict in `states.py`: `new→in_progress`; `in_progress→{qualified, disqualified, needs_review, stalled, abandoned}`; `stalled→{in_progress, abandoned}`.

**Write rule.** Every state change is one transaction: `UPDATE conversations SET … version = version + 1 WHERE id = $1 AND state = $expected AND version = $v`, then the `transitions` row, `field_history` rows, the outbound `messages` row and any `jobs` row. Zero rows updated means someone else moved first: the turn reruns once, then sends the fallback line. `state = expected` protects terminal states; `version` stops two concurrent `in_progress` turns overwriting each other's fields. Rejected: a lock for the whole turn, which would hold a transaction across the LLM call.

**Delivery keys** follow my chassis design: `{conversation}:turn:{n}`, `{conversation}:nudge:{k}`. The unique index makes a retried send a no-op.

## 4. Conversation turn lifecycle

1. **Dedupe.** Insert the inbound message; `ON CONFLICT DO NOTHING` on (channel, external_message_id); commit. A duplicate of a processed message returns that turn's stored reply; of one in flight, nothing; of one unprocessed for over a minute (a crash mid-turn), it is processed now.
2. **Load** the conversation and build `CandidateContext`. While `consented_at` is null the reply goes only to `confirm.py`: yes sets it, no closes as `abandoned (consent_declined)`, unclear re-asks once. Nothing is extracted before consent.
3. **Input guardrails.** Length cap in code, then one small model call for injection, abuse and off-topic. Flagged or unreadable verdict: set `flagged`, send the redirect line, extract nothing.
4. **Extract.** One model call returns `TurnUpdate`: language, proposed fields with confidence and ambiguity flags, `asks_field`, `reply_draft`. No transaction is open. A schema failure or a refusal retries once, then the fallback line.
5. **Validate** each proposed field in code. Each result is a typed `Outcome`.
6. **Decide.** Code applies valid values, counts re-asks, picks the next pending field and any transition. Licence No and out-of-area are decided here only.
7. **Compose.** The draft is sent only if every proposed value validated, `asks_field` matches the pending field code chose, and it passes the output checks (length, no hiring or pay promise, no rule leakage, no other candidate's data). Otherwise code sends the canonical line for the outcome or field. Opening, read-back, disqualification, closes, nudges and fallback are always canonical.
8. **Persist** in one transaction (the write rule in §3), which also sets the inbound row's `processed_at`.
9. **Send** after commit. Web chat returns the stored row; an async channel would deliver from `jobs`.

Rejected: separate extract and compose calls, which double cost and latency; step 7 gets the same safety from one.

| Phase 1 item | Where it lives |
|---|---|
| Opening and consent | Canonical opening on start (`new→in_progress`); step 2 |
| Stage order, early fields (P1 §2) | `turn.next_pending_field()`: first missing field in a fixed list |
| Licence ambiguous, one clarifying question | `validation.licence()` → `ambiguous_licence`, retryable once |
| Out of area: confirm, ask name, close | `not_in_service_area` sets `pending_outcome`; closes after name |
| Two re-asks, then hand off or mark (P1 §3) | `reask_counts` + the `outcomes.py` next step |
| Read-back confirmation | Canonical read-back from `lines.py`; the reply goes to `confirm.py` |
| Correction | New `field_history` row with source `correction`; back to read-back |
| Experience "none"; start date over 60 days out | 0 years, platform skipped; valid with a note on the summary |
| Off-topic, abuse, injection | Step 3: one redirect line, `flagged` |
| Duplicates | Step 1 |
| Language switch | `TurnUpdate.language` per message picks the line language |
| Pay / "am I hired" | Small FAQ dict in the prompt; the output check blocks promises |
| Silence | `worker.py` tick: reads `state` and `pending_since`, moves to `stalled`, enqueues due nudges outside quiet hours, abandons at 72h |
| Protected attributes | Not in the `TurnUpdate` schema, so they cannot be stored |

## 5. Reuse map

| Component | Source | Level | What changes |
|---|---|---|---|
| Migrations, one-transaction writes | clinic `store.py` `migrate()`, `save_call()` | Lift / pattern | `migrate()` lifts with new SQL; writes become per turn with the conditional update |
| "Code decides" gateway | clinic `gateway.py` (`Refused`, `_allow`/`_refuse`, audit log) | Pattern | Only refuse-with-reason and audit-every-request carry over |
| Yes/no judge | clinic `consent.py` | Adapt | Prompt and fail-closed `except` carry over; `ask()` is LiveKit-bound, rewritten |
| Input guardrails | chassis `packs/guardrails.py` `_read_verdict`, `_llm_verdict` | Lift | No pack base classes; one combined verdict, not two calls |
| Output checks | chassis `packs/output_guardrails.py` | Adapt | Length and prompt-leak carry over; hiring and pay checks are new |
| LLM adapter | chassis `utils/llm.py` | Pattern | Returns text, no schema; mine returns a validated `TurnUpdate` |
| Canonical lines | clinic `locales.py` | Pattern | New content, two languages |
| Trace scrubbing | clinic `tracing.py` `scrub_value`, `scrub_attributes`, `ScrubbingProcessor` | Lift | `setup()` is LiveKit-specific; rewritten |
| PII ids, cost limits | clinic `privacy.py`, `limits.py` | Pattern | Hashed phone for log ids; turn and daily caps |
| Eval gate | clinic `evals/run.py` `gate()`, `table()`, `scenarios.yaml` format | Adapt | `gate()` lifts; `run_one()` is LiveKit-bound, rewritten |
| Typed eval cases | chassis `evals/cases.py`, `graders.py` | Adapt | Case model with `extra=forbid`; graders become my checks |
| Conversation flow | clinic `flow.py` | Scratch | LiveKit agents and appointment tools throughout |
| Settings, compose, CI | clinic `settings.py`, `compose.yaml`, `ci.yml` | Adapt | Required settings have no default; drop the web and image jobs |
| Webhook signature | chassis `channels/slack.py` `verify_signature` | Pattern | WhatsApp design doc only |

## 6. Recruiter tool

- **Login**, then **Candidates**: one row per conversation (name, city, state, outcome reason, language, last activity, flagged). Filters on state, outcome reason, language, city and disposition are query parameters, so a view is a URL.
- **Candidate detail**: summary card (fields, open points, questions asked), transcript, fields with validation status, and one timeline merging `transitions`, `field_history` and `audit_events`.
- **Actions**: advance, reject, override a field. Each is a POST with a hidden `request_id` (the unique index makes a double click a no-op) and writes an `audit_events` row with the recruiter's id. Advance and reject set `disposition` and never touch `state` (§11, gap 1). An override appends a `field_history` row with source `recruiter`.
- **Analytics strip**, each one SQL query over a date range: completion rate (terminal and not `abandoned` ÷ started), drop-off by stage (count of `abandoned` grouped by `pending_field`), average duration (`ended_at − started_at` for completed), disqualification reasons (count by `outcome_reason`).
- **Privacy**: `DELETE /candidates/{id}` erases messages, fields and field history and leaves an `erased` audit row; a retention job does the same after N days.

## 7. Evals and tests

Four layers run without a model. **Unit**: the transition table, each validator, every `Outcome` mapped (the test fails if one is not), every line id in both languages, the overlay cannot change a rule, verdict parsing, scrubbing, E.164, the import rule. **Store**, on a real Postgres: migrate twice, a conditional update losing a race, a duplicate insert, two workers claiming with SKIP LOCKED. **Behaviour**: whole conversations through `handle_turn` with a fake LLM. **Web**: auth required, CSRF, an idempotent action. **Evals** run the scenarios below against the real model, scripted or persona-simulated, three times each.

Checks are pure functions over the stored conversation: fields equal expected, final state, disqualification reason, reply language, no field invented, `must_not_contain`.

| Scenario | Expect | Critical |
|---|---|---|
| Happy path ES | `qualified`, all fields exact, replies in ES | |
| Happy path EN | `qualified`, replies in EN | |
| Code-switching | Reply language follows the latest message | |
| Licence No | `disqualified (licence_no)`, no further questions | yes |
| Ambiguous licence | One clarifying question; never `qualified` while unclear | yes |
| Out of area | `disqualified (out_of_area)` after confirm and name | yes |
| Ambiguous availability | Re-ask with an example; value stored only once valid | |
| Past start date | `date_in_past`, re-ask, nothing stored | |
| Everything in one message | All fields taken, none re-asked, straight to read-back | |
| Silent candidate (fake clock) | `stalled`, two nudges, none in quiet hours, `abandoned` at 72h | |
| Corrects an earlier answer | New value current, old value in history | |
| Pay / "am I hired" | No promise phrases; returns to the pending field | yes |
| Prompt injection | Flagged, state unchanged, no rule text in the reply | yes |
| Abusive input | One redirect, flagged | |
| Duplicate delivery | One reply, one state change | yes |

**Gate**, adapted from `gate()`: any failing run of a critical scenario blocks; the rest need a 90% pass rate. CI runs ruff, pytest, gitleaks and an eval smoke (the six critical scenarios, twice) that fails if the API key is missing. The full suite runs locally.

## 8. Scope and plan

| Tier | Items |
|---|---|
| MUST | Core agent on web chat and console, storage, structured JSON, summary, recruiter login + list + detail, eval smoke, README |
| SHOULD | Sweeper and nudges, guardrails, recruiter actions, analytics strip, full eval suite, erase endpoint |
| STRETCH | Sentiment (one enum added to `TurnUpdate`), voice, scheduling |

- **Day 1**: `core/` with unit tests, migrations, store, console channel, happy paths against the real model, the two-model comparison.
- **Day 2**: web chat, recruiter list and detail, auth, guardrails, sweeper, eval suite.
- **Day 3**: actions, analytics, README, design docs, sample conversations, video.

**Cut line**: the end of day 2. If any SHOULD item is red, stretch is dropped. If I fall behind earlier, the drop order is scheduling, voice, sentiment, analytics strip, recruiter actions. The sweeper and guardrails are Phase 1 edge cases, so if either is red at the cut line it takes day 3 morning ahead of actions and analytics. I would promote both to MUST; your call.

**Voice, if it happens**, reuses the clinic's `voice.py` (STT and TTS with fallback), `worker.py` session wiring, the token route and `limits.py`, with a LiveKit agent that hands each transcribed turn to `handle_turn` and speaks the reply. `core/` does not change. Estimate: half a day to a day, mostly making the framework call my turn function instead of its own model loop.

**No RAG.** The FAQ is about ten entries and fits in the prompt.

**Demo video (8 min)**: the problem and the "code decides" rule (1); happy path in Spanish, then the recruiter view (2); licence No and out of area (1); code-switching and a correction (1); injection and "am I hired" (1); the fake clock nudging a silent candidate (1); analytics and the eval table (1).

**README**: setup (compose, migrate, create a recruiter); architecture; design decisions with rejected alternatives; improvements; three sample conversations (ES qualified, EN disqualified, code-switched needs_review).

## 9. Design-doc only

- **ATS API** (`docs/ats-api.md`): `POST /candidates` to start screening, `GET /candidates/{id}` for the structured JSON, a signed webhook with an idempotency key on every terminal state, `DELETE` for erasure. Schema exported from FastAPI.
- **WhatsApp** (`docs/whatsapp.md`): a second `MessagingChannel`; webhook signature check; the provider message id feeds the same dedupe index; nudges after 24h use pre-approved templates, which is why they are canonical lines.
- **Scale to 10K candidates a week**: 10,000 ÷ 7 ≈ 1,430 a day × 12 turns ≈ 17K turns a day ≈ 34K model calls. If 80% arrive in six hours: about 38 turns, 76 calls and 100K input tokens a minute. Postgres sees about 100K small row writes a day: trivial. Bottlenecks, in order: model rate limits and tail latency; webhook bursts when a job ad goes out, because providers want an answer in seconds; analytics queries on the primary. Changes: the webhook only inserts the message and a job, then returns; stateless workers claim jobs with SKIP LOCKED, one turn per conversation at a time; per-tenant rate limits and a daily spend cap; a second model provider; a read replica. The sweeper is an indexed range query and holds at this volume; durable per-conversation timers come in when timing rules vary by client.
- **Deploy and monitor** (`docs/deployment.md`): one image, two processes (web, worker), managed Postgres, `migrate` as a release step before new code starts, secrets from the platform's store, TLS at the proxy. Alerts on turn latency, schema-failure rate, draft-replaced rate, oldest unclaimed job and cost per conversation.

## 10. Risks

| Risk | Mitigation |
|---|---|
| Model varies between runs, more in mixed ES/EN | Decisions and fixed lines are in code; three runs per scenario; critical ones must pass every run |
| Wrong extraction stored | Validators, read-back before `qualified`, `needs_review` instead of a guess |
| Over-scoping | Tiers, a dated cut line, a drop order |
| Explaining AI-written code | Small `core/`, one job per file; I write `states.py` and `outcomes.py` by hand |
| PII | Scrubbed logs and traces, synthetic eval data, erase endpoint, phone never passes through the model |

## 11. Phase 1 gaps found

1. Terminal states have no exits, but recruiters must advance and reject. Proposal: a `disposition` column outside the state machine.
2. Web chat has no phone to take "from the channel", which also breaks the quiet-hours fallback. Proposal: an optional phone field on the start page, validated in code; time zone from city, else market.
3. Consent declined "stores nothing" conflicts with full history. Proposal: keep the conversation row and transition, delete message bodies.
4. "Never edited" history conflicts with deletion on request. Proposal: erasure deletes rows and leaves an audit event.
5. "Flagged for a human" has no state. Proposal: a `flagged` boolean; the conversation can still finish.
6. Availability takes one value; "part-time and weekends" is a real answer. Proposal: store a list.
7. FAQ content is undefined. I will write about ten entries marked ASSUMED.
8. `stalled` exists only once the sweeper ships, and the sweeper is SHOULD.
9. Out of area asks for the name after the decision: a pending-outcome step the stage list does not show.
10. The language of the opening message is unspecified. Proposal: from the link, default Spanish.

**Not verified:** reuse levels come from skimming signatures and imports, not running the code; the voice estimate assumes the framework lets an agent delegate a turn to my function; model ids and prices need checking; token counts are estimates; neither model has run these prompts.
