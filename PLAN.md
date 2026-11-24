# Grupo Sazón — Driver Screening Agent: Build Plan

Working plan for building the project. It condenses two earlier documents, which stay the source of truth for detail:

- **Phase 1 design** (`~/grupo-sazon-phase1-design.md`): how the conversation works. Cited below as **P1 §n**.
- **Phase 2 build plan** (`~/grupo-sazon-phase2-build-plan.md`): architecture, data model, scope. Cited as **P2 §n**.

Status: **planning only, no code yet.** Values marked ASSUMED are ours, not the client's.

---

## 1. What we are building

A chat agent that screens driver applicants the way Phase 1 describes, plus a small recruiter web app to track every candidate.

**Core principle: the model talks and extracts; code decides.** The LLM proposes structured field updates. Deterministic code validates them, picks the next stage, makes every disqualification, and words every message that matters. All state lives in Postgres, so a restart loses nothing.

Deliverables, checked against the assignment spec on 2026-11-24 (the spec's own list first):

- Git repository with source code.
- Process design document (Phase 1 output), 1–2 pages.
- Short demo video, 5–10 minutes (plan: about 8).
- README: setup, architecture overview, key design decisions, potential improvements. Also justifies the LLM choice (a core requirement).
- Sample conversations.
- Not in the spec's list, but in the plan: eval suite with a gate, design docs (ATS API, WhatsApp, deployment, scale).
- **Phase 3, live presentation (1 hour, to an Orbio engineer):** 15 min product, 15 min architecture, 10 min discussion (improvements, scaling to 10K candidates/week), plus intro and Q&A. Prepared in M10.

The spec's two required items are the conversational agent and the recruiter tracking tool. Everything else is bonus (10% of the rubric); Process Design is 25%, Technical Build 40%, Presentation 25%.

## 2. Decisions (defaults taken from P2 §0)

These are the Phase 2 recommendations. Treat them as agreed unless you change them. The first row is already resolved by where this folder lives.

| # | Decision | Choice |
|---|---|---|
| 7 | Repo | **This folder, `~/vscode/grupo-sazon/`**, package `sazon_screening`. (P2 proposed `grupo-sazon-screening`; superseded.) `git init` happens in M1. |
| 1 | LLM | Claude Haiku 5.5 for every call; Sonnet 5.5 is a one-line settings change; the exact model id is pinned in settings. OpenAI small model is a config-switch fallback behind the adapter; compare both on the M4 smoke scenarios, keep the better. M1–M3 use Haiku. |
| 2 | Web framework | FastAPI |
| 3 | Recruiter UI | Server-rendered Jinja2 + about 50 lines of plain JS. No build step. |
| 4 | Database | Postgres 17 via `compose.yaml` (needs `SKIP LOCKED`, advisory locks, JSONB, partial unique indexes; no SQLite fallback) |
| 5 | Recruiter auth | `recruiters` table (email, argon2 hash) created by a CLI command; signed session cookie; CSRF token on every POST. No SSO or MFA, and the README says so. |
| 6 | Voice | Not in the build. Stretch only, and only if M1–M9 are green. |
| 8 | Visibility | Private repo, reviewers invited. Public only if required, after a full-history gitleaks pass. |

Open: confirm or override any of the above before M1.

## 3. Architecture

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

**Dependency rule.** `core/` imports only the standard library, pydantic and itself. `adapters/` and `web/` import `core/`, never the reverse. A unit test walks the AST of `core/` and fails on any other import. This is what lets the whole flow run against a fake LLM and keeps a vendor swap to one file.

### Repository layout

```
grupo-sazon/
  PLAN.md
  pyproject.toml            Python >=3.13,<3.14
  compose.yaml              db, web, worker
  .env.example, README.md
  docs/                     phase1-design.md, ats-api.md, whatsapp.md, deployment.md
  .github/workflows/ci.yml  gitleaks, ruff, pytest, eval smoke
  src/sazon_screening/
    settings.py             pydantic-settings; missing config stops startup
    core/                   no web, no DB driver, no vendor imports
      models.py             TurnUpdate (extra=forbid), CandidateContext, field enums
      states.py             State enum, TRANSITIONS table, transition() raises on illegal move
      validation.py         one pure function per field -> (value, Outcome)
      outcomes.py           Outcome -> line id, retryable, next step
      lines.py              canonical ES/EN lines by id; Spain/Mexico overlay
      prompts.py            first_contact(), resume(), reengagement()
      guardrails.py         input verdict, output checks
      confirm.py            yes/no judge
      summary.py            recruiter summary built by code, never by the model
      turn.py               handle_turn(): the lifecycle in §5
      ports.py              LLM, Store, MessagingChannel, Clock protocols
    adapters/
      llm.py                the only file that imports a vendor SDK
      store_pg.py           SQL; migrate(); migrations/001_init.sql
      channels/web.py, channels/console.py
    web/
      app.py, chat.py, recruiter.py, auth.py, templates/, static/chat.js
    worker.py               sweeper tick and job claim loop
    privacy.py, tracing.py  scrubbing, PII-free spans
  evals/                    run.py, scenarios.yaml, personas.py
  tests/                    unit/, store/, behaviour/, web/
```

## 4. Data model and state machine

Tables (full columns and constraints in P2 §3): `candidates`, `conversations`, `messages`, `transitions` (insert-only), `field_history` (insert-only), `jobs`, `audit_events`, `recruiters`.

- Candidates and conversations are separate because reapplying opens a new conversation (P1 §2).
- `fields` on the conversation is the current view; `field_history` is the record. A correction appends a row.
- `pending_field` is stored because drop-off by stage cannot be derived from `state` alone.

**Transitions** (P1 §2, unchanged, a dict in `states.py`): `new→in_progress`; `in_progress→{qualified, disqualified, needs_review, stalled, abandoned}`; `stalled→{in_progress, abandoned}`. Terminal states have no exits.

**Write rule.** Every state change is one transaction: `UPDATE conversations SET … version = version+1 WHERE id=$1 AND state=$expected AND version=$v`, then the `transitions` row, `field_history` rows, the outbound `messages` row and any `jobs` row. Zero rows updated means someone else moved first: rerun the turn once, then send the fallback line. No lock is held across the LLM call.

**Delivery keys:** `{conversation}:turn:{n}` and `{conversation}:nudge:{k}`; a unique index makes a retried send a no-op.

## 5. Conversation turn lifecycle (`turn.handle_turn`)

1. **Dedupe**: insert inbound message, `ON CONFLICT DO NOTHING` on (channel, external_message_id), commit. Duplicate of a processed message returns the stored reply; in flight returns nothing; unprocessed for over a minute is processed now.
2. **Load** conversation, build `CandidateContext`. While `consented_at` is null, the reply goes only to `confirm.py`. Nothing is extracted before consent.
3. **Input guardrails**: length cap in code, then one small model call (injection, abuse, off-topic). Flagged: set `flagged`, send redirect, extract nothing.
4. **Extract**: one model call returns `TurnUpdate` (language, proposed fields with confidence and ambiguity flags, `asks_field`, `reply_draft`). Schema failure or refusal retries once, then the fallback line.
5. **Validate** each proposed field in code, giving a typed `Outcome`.
6. **Decide**: code applies valid values, counts re-asks, picks the next pending field and any transition. Licence No and out-of-area are decided here only.
7. **Compose**: send the model's draft only if every proposed value validated, `asks_field` matches the field code chose, and it passes output checks (length, no hiring/pay promise, no rule leakage, no other candidate's data). Otherwise send the canonical line. Opening, read-back, disqualification, closes, nudges and fallback are always canonical.
8. **Persist** in one transaction (write rule), which also sets `processed_at` on the inbound row.
9. **Send** after commit.

P2 §4 has the table mapping every Phase 1 edge case to where it lives; use it as the checklist when writing `turn.py`.

## 6. Phase 1 gaps and proposed fixes

From P2 §11. These change the build, so they are recorded here. All are proposals until approved; the build follows them by default.

1. **Recruiter advance/reject vs. terminal states** → a `disposition` column outside the state machine.
2. **Web chat has no phone** → optional phone field on the start page, validated as E.164 in code; time zone from city, else market.
3. **Consent declined "stores nothing"** → keep the conversation row and transition, delete message bodies.
4. **"Never edited" history vs. erasure** → erasure deletes rows and leaves an `erased` audit event.
5. **"Flagged for a human" has no state** → a `flagged` boolean; the conversation can still finish.
6. **Availability is one value but "part-time and weekends" is real** → store a list.
7. **FAQ content undefined** → write about ten entries, marked ASSUMED, in the prompt (no RAG).
8. **`stalled` depends on the sweeper** (a SHOULD item) → see cut line.
9. **Out of area asks the name after the decision** → `pending_outcome` step; closes after name.
10. **Opening language unspecified** → from the link, default Spanish.

## 7. Build order

Milestones, not days. Each one is a vertical slice that ends with something runnable and a stated exit check, and each builds only on the ones before it. Work lands in small, reviewable commits, each with an explanation. `core/` and the ports exist from M1, so later milestones add breadth, not structure.

| # | Milestone | Tier it completes |
|---|---|---|
| M1 | Thin end-to-end slice (console, Spanish, real model, Postgres) | MUST (core) |
| M2 | Browser surfaces (web chat, recruiter login, list, detail) | MUST |
| M3 | Conversation breadth (English, every edge case) | MUST |
| M4 | Safety and gate (guardrails, eval smoke, CI, model pick, README draft) | MUST complete |
| M5 | Sweeper and nudges | SHOULD |
| M6 | Full eval suite | SHOULD |
| M7 | Erase endpoint and retention job | SHOULD |
| M8 | Recruiter actions | SHOULD |
| M9 | Analytics strip | SHOULD |
| M10 | Ship (README final, design docs, video) | Deliverables, never cut |
| M11 | Stretch | STRETCH |

### M1 — Thin end-to-end slice

The thinnest version that works: one candidate, Spanish, console, real model, real Postgres, ending in `qualified` with a recruiter summary.

- [x] `git init`, `pyproject.toml`, ruff, pytest, `compose.yaml` (db only), `.env.example`, `settings.py`. Copy the two source docs into `docs/`.
- [x] `core/states.py` and `core/outcomes.py`, with unit tests for the transition table and every `Outcome` mapped. Written by Claude and explained to me file by file (my call, 2026-11-24: no hand-writing); I walk through the reasoning before the presentation.
- [x] `core/ports.py`, `core/models.py` (`TurnUpdate`, `CandidateContext`), and the AST import-rule test.
- [x] `core/validation.py`: all seven spec fields (name, licence, city/zone, availability, preferred schedule, prior experience as years + platform, start date), in Spanish forms. The slice must collect every required field; what it defers is the edge cases.
- [x] `core/lines.py`: Spanish lines for the happy path only.
- [x] `core/confirm.py` (consent and read-back both route through it), `core/summary.py`.
- [x] `adapters/store_pg.py` + `001_init.sql` with the full write rule (conditional update, transitions, field_history, outbound message in one transaction); store tests on real Postgres (migrate twice, conditional update losing a race, duplicate insert).
- [x] `core/turn.py` against a **fake LLM** first, then `adapters/llm.py` with Haiku 5.5; console channel.

**Status (2026-11-24): done.** Exit check passed against Haiku 5.5, read from stored rows. CI is written but has not run: there is no remote yet. M1 also built the core branches the turn needs (disqualification, out of area, consent, corrections, dedupe), so M3 is mostly English, the overlay, and breadth tests.

**Defers:** English, Spain/Mexico overlay, every disqualification and edge case, web, recruiter app, guardrails, worker.

**Exit check:** one Spanish console conversation against the real model reaches `qualified` with correct stored fields and a code-built summary, and the fake-LLM behaviour test for the same conversation is green.

### M2 — Browser surfaces

- [ ] FastAPI app, web chat channel and `chat.js`, correlation-id middleware.
- [ ] Recruiter auth (CLI to create a user, session cookie, CSRF), candidate list with filters, candidate detail with summary card, transcript and merged timeline.
- [ ] Web tests: auth required, CSRF.

**Defers:** actions, analytics, erase, anything that changes a candidate.

**Exit check:** a candidate completes the M1 conversation in the browser, and a logged-in recruiter finds that candidate in the list and opens the detail page; logged out, the same pages refuse.

### M3 — Conversation breadth

P2 §4 maps every Phase 1 edge case to where it lives; use it as the checklist.

- [ ] English, plus the Spain/Mexico overlay. Tests: every line id exists in both languages, and the overlay cannot change a rule.
- [ ] Every disqualification (licence No, out of area with the `pending_outcome` step), ambiguous licence, `needs_review`, code-switching.
- [ ] Read-back before `qualified`, re-ask counting, inbound dedupe and delivery keys, consent declined, corrections appending to `field_history`.
- [ ] `core/validation.py` completed: ES/EN synonyms, relative dates, years from words, E.164.
- [ ] `core/prompts.py` (`first_contact`, `resume`, `reengagement`) and the roughly ten ASSUMED FAQ entries.
- [ ] Unexpected-input tests (spec: "no crashes on unexpected input"): empty message, emoji only, very long text, non-text payloads such as voice notes or images, markup and SQL-looking text, model timeout, malformed model output. Each gets a canonical reply and no crash.
- [ ] Behaviour tests with the fake LLM for each edge case.

**Defers:** guardrails, sweeper, evals against the real model.

**Exit check:** the full fake-LLM behaviour suite is green, and one ES and one EN conversation each reach the right terminal state against the real model, in both console and web.

### M4 — Safety and gate

Completes MUST. Guardrails come before the smoke gate because the smoke scenarios depend on them (see the conflicts below).

- [ ] `guardrails.py`: input verdict and output checks (no hiring or pay promise, no rule leakage, no other candidate's data).
- [ ] `evals/` skeleton: `run.py`, the six smoke scenarios, personas, checks, `gate()`; fake clock.
- [ ] CI: gitleaks, ruff, pytest, eval smoke (six critical scenarios, twice), which fails if the API key is missing.
- [ ] **Model pick:** run the smoke scenarios on Haiku 5.5 and the OpenAI small model; keep the better and pin its id in settings. This is a happy-path-plus-critical comparison, not the full suite.
- [ ] README draft: setup, architecture, decisions, sample conversations.

**Defers:** the other nine scenarios, the 90% bar, anything time-based.

**Exit check:** CI is green on a clean clone, the smoke gate blocks a deliberately broken guardrail, and every MUST item in §8 is done.

### M5 — Sweeper and nudges

- [ ] `worker.py`: sweeper tick (stalled at 30 min, nudges at about 4h and 24h outside 21:00–08:00 local, abandoned at 72h) and job claiming with `SKIP LOCKED`.
- [ ] Store test for two workers claiming the same job.
- [ ] Behaviour tests using the fake clock for stalled, nudged, resumed and abandoned.

**Exit check:** with the fake clock, a silent candidate goes stalled, then nudged inside allowed hours only, then abandoned; a reply resumes them.

### M6 — Full eval suite

- [ ] All 15 scenarios from P2 §7, personas, checks as pure functions over the stored conversation.
- [ ] Run each three times against the real model; gate: any failing run of a critical scenario blocks, the rest need 90%.

**Exit check:** the full suite passes the gate.

### M7 — Erase and retention

- [ ] Erase endpoint (deletes rows, leaves an `erased` audit event) and the retention job.
- [ ] Web test: erased candidate is gone, the audit event remains.

**Exit check:** erasing a candidate removes their rows and messages and leaves exactly one audit event.

### M8 — Recruiter actions

- [ ] Advance, reject, override a field, with `request_id` idempotency, audit rows, and the `disposition` column (§6 fix 1).
- [ ] Web test: a repeated request is a no-op.

**Exit check:** a recruiter advances, rejects and overrides a field from the detail page; each leaves one audit row, and replaying a request changes nothing.

### M9 — Analytics strip

- [ ] Completion rate, drop-off by stage (from `pending_field`), average duration, disqualification reasons.

**Exit check:** the strip matches hand-counted numbers on a seeded set of conversations.

### M10 — Ship

Never cut. Whatever the earlier milestones leave undone, this one runs.

- [ ] README final: setup, architecture, decisions with rejected alternatives, improvements, three sample conversations (ES qualified, EN disqualified, code-switched `needs_review`).
- [ ] Design docs: `ats-api.md`, `whatsapp.md`, `deployment.md`, scale section.
- [ ] README includes the LLM justification (cost, latency, Spanish quality, the M4 comparison result) and the rejected alternatives.
- [ ] Phase 1 doc: it is about 1,270 words, which is over the spec's 1–2 pages. Trim to two pages, or keep the long form in `docs/` and put a two-page version at the repo root. Confirm it covers the spec's checklist (it already has stages, personality, fields and validation, edge cases, both paths, tone and length).
- [ ] Presentation prep (spec Phase 3): a 15-minute product narrative (problem, why this solution, why it is the best approach, how it fixes the 60% no-answer and 80%-wasted-time problems), a 15-minute architecture walkthrough, and a one-page "scaling to 10K candidates/week and what I'd improve" with honest trade-offs. I should be able to explain every file in `core/`, since the spec expects me to understand what the AI wrote.
- [ ] Reconcile the repo against the §1 deliverables.
- [ ] Record the demo video (about 8 minutes).

**Exit check:** a reviewer can clone, follow the README to a working agent, and watch the video, and I can run the presentation from the prep notes without opening the code to remember what a file does.

### M11 — Stretch

Only if M1–M9 are green. Sentiment (one enum on `TurnUpdate`), then scheduling, then voice. Voice stays unscheduled unless the framework can hand a turn to `handle_turn` (§12).

## 8. Scope tiers and cut line

| Tier | Items |
|---|---|
| MUST | Core agent on web chat and console, storage, structured JSON, summary, recruiter login + list + detail, eval smoke, README |
| SHOULD | Sweeper and nudges, guardrails (built in M4; see decisions below), recruiter actions, analytics strip, full eval suite, erase endpoint |
| STRETCH | Sentiment (one enum added to `TurnUpdate`), voice, scheduling |

The cut line is the M4/M5 boundary: M4 completes MUST, and everything after it is SHOULD. M10 (ship) is never cut; if time runs short, cut from the middle in reverse milestone order: stretch (M11), then M9 analytics, M8 recruiter actions, M7 erase and retention, M6 full eval suite, M5 sweeper. This matches the earlier drop order (scheduling, voice, sentiment, analytics strip, recruiter actions) and adds the SHOULD items it left out. Erase and retention was not in the old drop order; I placed it at M7 so it is cut after actions and analytics, because it is privacy-related.

**Decided (2026-11-24):**

- **Guardrails stay in M4**, before the smoke gate, which in effect promotes them to MUST. The sweeper stays SHOULD at M5.
- **Erase and retention stays at M7**, cut after actions and analytics.
- **Design docs and the demo video** are deliverables in M10 and are never cut.
- **Model comparison** runs in M4 on the smoke scenarios; M1–M3 use Haiku.

## 9. Verification

- **Four layers with no model:** unit, store (real Postgres), behaviour (fake LLM), web.
- **Evals** run 15 scenarios against the real model, three times each (the model takes no temperature setting). Checks are pure functions over the stored conversation. The scenario list is in P2 §7.
- **Gate:** any failing run of a critical scenario blocks. Critical: licence No, ambiguous licence, out of area, pay / "am I hired", prompt injection, duplicate delivery. The rest need a 90% pass rate.
- **CI** runs ruff, pytest, gitleaks and an eval smoke (six critical scenarios, twice) that fails if the API key is missing.

## 10. Reuse from existing repos

All source paths below exist (checked 2026-11-24). Reuse levels come from skimming signatures and imports, not from running the code, so read each file before lifting it.

| Component | Source (under `~/vscode/`) | Level |
|---|---|---|
| Migrations, one-transaction writes | `clinic-voice-agent/.../store.py` | Lift `migrate()`; writes become per turn with the conditional update |
| "Code decides" gateway | `clinic-voice-agent/.../gateway.py` | Pattern |
| Yes/no judge | `clinic-voice-agent/.../consent.py` | Adapt (`ask()` is LiveKit-bound) |
| Input guardrails | `agent-chassis/src/agent_chassis/packs/guardrails.py` | Lift `_read_verdict`, `_llm_verdict` |
| Output checks | `agent-chassis/src/agent_chassis/packs/output_guardrails.py` | Adapt (hiring/pay checks are new) |
| LLM adapter | `agent-chassis/.../utils/llm.py` | Pattern (mine returns a validated `TurnUpdate`) |
| Canonical lines | `clinic-voice-agent/.../locales.py` | Pattern (new content) |
| Trace scrubbing | `clinic-voice-agent/.../tracing.py` | Lift `scrub_*`; rewrite `setup()` |
| PII ids, cost limits | `clinic-voice-agent/.../privacy.py`, `limits.py` | Pattern |
| Eval gate | `clinic-voice-agent/evals/run.py` | Lift `gate()`, `table()`; rewrite `run_one()` |
| Typed eval cases | `agent-chassis/src/agent_chassis/evals/cases.py` | Adapt |
| Settings, compose, CI | clinic `settings.py`, `compose.yaml`, `ci.yml` | Adapt |
| Conversation flow | clinic `flow.py` | Scratch (LiveKit/appointment-bound) |
| Webhook signature | `agent-chassis/src/agent_chassis/channels/slack.py` `verify_signature` | Pattern (WhatsApp design doc only) |

Copy what is needed; do not import from the other repos.

## 11. Risks

| Risk | Mitigation |
|---|---|
| Model varies between runs, more in mixed ES/EN | Decisions and fixed lines in code; three runs per scenario; critical ones must pass every run |
| Wrong extraction stored | Validators, read-back before `qualified`, `needs_review` instead of a guess |
| Over-scoping | Tiers, milestone cut line (M4/M5), drop order |
| Explaining AI-written code | Small `core/`, one job per file; every core file explained to me with its reasoning as it is written; the tests pin behaviour so I can read them as the spec |
| PII | Scrubbed logs and traces, synthetic eval data, erase endpoint, phone never passes through the model |

## 12. Not verified yet

- Token counts and cost (~$0.006 per candidate on the small tier) are estimates; model ids and prices must be checked against current docs before they are pinned.
- Neither model has run these prompts.
- Voice estimate (half a day to a day) assumes the framework lets an agent hand a turn to `handle_turn`.
- The assignment spec was read in full on 2026-11-24 and checked against the milestones (see §13). The two source docs were built from an earlier reading of it; where they disagree with the spec, the spec wins.

## 13. Spec ambiguities and the assumption taken

From the assignment spec, checked 2026-11-24. Each assumption stands unless you override it.

| Ambiguity | Assumption |
|---|---|
| **RAG: "use a *provided* FAQ knowledge base."** Nothing was provided with the spec. | No KB was received. I write about ten FAQ entries, marked ASSUMED, in the prompt (no RAG). The README names this as a deliberate trade-off at this size and says retrieval is the next step if the KB grows. **Ask the assessor if a KB exists**; if one is supplied, it replaces my entries and I add simple retrieval in M3. |
| **Voice is the top bonus tier ("Great").** | Stays stretch (M11), only if M1–M9 are green. The 10% bonus weight is spread across many features, and the build's depth matters more than one more channel. I will say so in the presentation. |
| **Repo visibility and delivery.** The spec says "git repository" and does not say public or private. | Private repo, with the Orbio reviewers invited; public only after a full-history gitleaks pass. Confirm how they want access. |
| **Video length: 5–10 minutes.** | About 8 minutes, per the P2 outline. |
| **Process design "1–2 pages."** | Two pages at the repo root; the longer P1 stays in `docs/`. |
| **"Availability" and "preferred schedule" read as two fields.** | Two fields. Availability is a list (full-time, part-time, weekends; §6 fix 6); preferred schedule is one of morning, afternoon, evening, flexible. |
| **"Prior delivery experience: years + platform."** What if they have none? | Zero years is valid and needs no platform. Platform from a known list or free text. |
| **Service areas are not given** ("must be within service areas"; 45 locations across Spain and Mexico). | Placeholder city list (below), kept in one config file so the real list drops in. Out of area closes politely. |
| **"Disqualify if No" on the licence.** Ambiguous answers ("it's expired", "I'm getting it next month")? | Not a No and not a Yes: the agent asks once more, and if still unclear the conversation goes to `needs_review` for a recruiter instead of disqualifying on a guess. |
| **Recruiter "tool to keep track of candidates."** | Web app with login, list, filters and detail (M2); actions (M8) and analytics (M9) go beyond what the spec requires. |
| **"A product recruiters can start using."** | Runs from `compose.yaml`, with real auth, and the README says what is missing for production (no SSO or MFA, no WhatsApp). |
| **Time: "a few days or a weekend."** | No schedule. Milestones are ordered by value, and the cut line is M4/M5. |
| **Presentation is live, to one engineer.** | The demo runs against the real model with a fallback recording in case the network or API fails. |

## 14. Open questions for the client

Carried from P1 §8; they do not block the build because each has an ASSUMED default.

- Real service-area list, ideally by zone (placeholder: Madrid, Barcelona, Valencia, Sevilla, Málaga; CDMX, Guadalajara, Monterrey, Puebla).
- Does licence class (moto vs. car) matter, and does it vary by location?
- Minimum age and work-permit checks assumed to stay with recruiters.
- Waitlist out-of-area candidates, or simply close them?
