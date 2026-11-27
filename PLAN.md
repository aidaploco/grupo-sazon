# Grupo Sazón — Driver Screening Agent: Build Plan

Working plan for the project. It condenses two earlier documents, kept in `docs/`:

- **Phase 1 design** (`docs/phase1-design.md`): how the conversation works. Cited as **P1 §n**.
- **Phase 2 build plan** (`docs/phase2-build-plan.md`): architecture, data model, scope. Cited as **P2 §n**. Parts of it are superseded (the turn lifecycle, the LLM choice); see §2 and `docs/tool-loop-evaluation.md`.

Status: **M1 to M6 are done and merged; M7 is built on its branch** (see §7). Values marked ASSUMED are ours, not the client's.

---

## 1. What we are building

A chat agent that screens driver applicants the way Phase 1 describes, plus a small recruiter web app to track every candidate.

**Core principle: the model reasons and acts through a small set of gated tools; code is the rulebook it cannot override.**

- **The model decides:** what the candidate meant (it hands code a typed reading of each answer), whether it is sure, when to ask them to confirm, how to settle a dispute, when to flag a conversation, and how to word its replies.
- **Code decides:** whether a value is valid, every state transition, every disqualification, which messages are fixed (opening, read-back, closes, the out-of-area notice), and what gets stored. All state lives in Postgres, so a restart loses nothing.

Nothing the model says can change a candidate's state or stored data except through a tool call that code validates. Each of these guards was added because the evaluation showed the failure it prevents (`docs/tool-loop-evaluation.md`):

| Guard | What it prevents |
|---|---|
| Typed values per field, validated in code | Matching free text with patterns, the main source of wrong answers |
| Grounding: a saved answer's words must be in the candidate's latest message | The model inventing a value (it once saved a name as "placeholder") |
| Certainty `unsure`: nothing saved until the candidate confirms, several readings confirmed in one sentence | Acting on a misread answer |
| A licence "No" must also pass a plain check of the candidate's words, or it is confirmed first | Disqualifying someone on one reading |
| Reply gate: length, no job or pay promise, no leaked instructions, asks about the field code expects; otherwise the fixed line | Unsafe or off-track replies |
| Hard per-message deadline (8 s) with progress kept | A candidate waiting indefinitely |
| A small model reads every message in parallel; code saves what the agent model heard but did not save | Dropped answers |

Deliverables, checked against the assignment spec on 2026-11-24:

- Git repository with source code.
- Process design document (Phase 1 output), 1–2 pages.
- Short demo video, 5–10 minutes (plan: about 8).
- README: setup, architecture overview, key design decisions, potential improvements, and the justification of the LLM choice (a core requirement).
- Sample conversations.
- Not in the spec's list but in the plan: an eval suite with a gate, and design docs (ATS API, WhatsApp, deployment, scale).
- **Phase 3, live presentation (1 hour, to an Orbio engineer):** 15 min product, 15 min architecture, 10 min discussion (improvements, scaling to 10K candidates/week), plus intro and Q&A. Prepared in M10.

The spec's two required items are the conversational agent and the recruiter tracking tool. Everything else is bonus (10% of the rubric). Process Design is 25%, Technical Build 40%, Presentation 25%.

## 2. Decisions

| # | Decision | Choice |
|---|---|---|
| 1 | LLM | **OpenAI `gpt-6.2-sol` at low effort runs the conversation; OpenAI `gpt-6-luna` (reasoning off) judges consent, reads every message in parallel (the safety net) and screens for injection and abuse, so the system runs on one vendor and one key.** Chosen on 2026-11-25 by a pre-registered comparison of four models (`docs/model-comparison.md`): Sol tied Sonnet 5.5 on accuracy, had the steadier tail latency (p95 30% lower, no deadline hits), and with prompt caching cost about a quarter as much. Claude Sonnet 5.5 is one setting away (`AGENT_PROVIDER=anthropic`). Haiku and `gpt-6-luna` were ruled out as *agent* models by answering in the wrong language. As the *small* model Luna matched Claude Haiku 5.5 (identical guard verdicts on 103 messages, 24 of 24 conversations right, same price); it missed one pre-registered threshold, which traced to a scoring artifact, and was adopted on that evidence on 2026-11-26 (`docs/model-comparison.md`, follow-up 2). Haiku is one setting away. Ids pinned in settings. Evidence: `docs/tool-loop-evaluation.md`, `docs/model-comparison.md`. |
| 2 | Agent shape | A **bounded tool loop**: `save_answer(field, said, value, certainty)`, `resolve_confirmation`, `flag_for_recruiter`. Not multi-agent: one agent, three tools, nothing that writes to the database. The FAQ stays in the prompt (no RAG, no scheduling tool). |
| 3 | Re-asks | **Four per field** (Phase 1 said two). The screening runs without a person in the conversation, so the agent gets more chances to settle an unclear answer itself. An unclear licence gets two clarifying questions. Out of attempts: `needs_review`, a visible queue, never a block on the candidate. A failed read-back hands over only after five attempts, as a last resort against an endless loop. |
| 4 | Start date | An exact day is not required at screening. The agent asks once roughly which day; if the candidate cannot say, it records the week as **approximate**, in their own words, flagged for the recruiter. |
| 5 | Repo | This folder, package `sazon_screening`. |
| 6 | Web framework | FastAPI, as a JSON API only (`/api/...`). The pages are a separate frontend (decision 7). |
| 7 | Frontend | **Next.js 16 + React 19 + TypeScript + Tailwind 4**, in `frontend/`, as its own service (changed 2026-11-25: the first version was server-rendered Jinja pages and looked dated). It proxies `/api/*` to the API at runtime (`API_BASE_URL`), so one image runs anywhere. All dependencies pinned. Candidate words are rendered as text only. Cost: a Node toolchain, a second container and a CI job. |
| 8 | Database | Postgres 17 via `compose.yaml` (needs `SKIP LOCKED`, advisory locks, JSONB, partial unique indexes; no SQLite fallback). Synchronous psycopg throughout. One container, two databases (decided 2026-11-25): `sazon_prod` for the Docker stack and its web UI, `sazon_dev` for the console, the native API and the evals, which refuse `sazon_prod`. The store tests use their own throwaway container. |
| 9 | Recruiter auth | **None for now** (decided 2026-11-25): the spec does not ask for a login, so it is a nice-to-have. The recruiter pages show candidates' own words, so the server binds to localhost by default and the README says so. If added later: a `recruiters` table, a signed session cookie and CSRF on every POST. |
| 10 | Voice | Not in the build. Stretch only, and only if M1–M9 are green. |
| 11 | Visibility | Private repo, reviewers invited. Public only if required, after a full-history gitleaks pass. |

## 3. Architecture

```
candidate browser ─┐                                   ┌─ agent model (tool loop, gpt-6.2-sol)
console / evals  ──┼─> MessagingChannel ─> turn.py ────┤
(WhatsApp: design) ┘         │           (lifecycle)   └─ small model (consent judge, safety net)
                             │                │
                             │   tools ─> typed.py / validation.py ─> outcomes ─> state machine
                             │                │
                             └────────── Postgres ──────────┐
                                  ▲           ▲             │
                    worker (sweeper + jobs)   └── recruiter app (list, detail, trace, actions, analytics)
evals/simulate.py: simulated candidates with a hidden true profile talk to the production agent
```

**Dependency rule.** `core/` imports only the standard library, pydantic and itself. `adapters/` and `web/` import `core/`, never the reverse. A unit test walks the AST of `core/` and fails on any import it does not allow. This keeps the flow testable against a scripted model and a vendor swap to one file.

### Repository layout (built files; planned ones marked)

```
grupo-sazon/
  PLAN.md, README.md, pyproject.toml (Python 3.13, uv), compose.yaml, Dockerfile, .env.example
  docs/                     phase1-design.md, phase2-build-plan.md, tool-loop-evaluation.md
                            (planned: ats-api.md, whatsapp.md, deployment.md)
  .github/workflows/ci.yml  gitleaks, ruff, pyright, pytest + coverage, docker build
  src/sazon_screening/
    settings.py             pydantic-settings; missing config stops startup
    wiring.py               builds the agent exactly as it runs in production
    console.py              chat in a terminal
    core/                   no web, no DB driver, no vendor imports
      models.py             TurnUpdate, records, commit types, field enums
      states.py             State, TRANSITIONS, transition() raises on an illegal move
      outcomes.py           Outcome -> rule: line, re-ask limit, next step
      validation.py         pattern validators: the fallback reader, the cross-check, the safety net
      typed.py              validators for the typed values the model hands over
      areas.py              service areas (ASSUMED placeholder list, one file)
      lines.py              canonical Spanish lines, read-back, confirmation summary
      persona.py            the assistant's voice and the FAQ
      confirm.py            yes/no judge; a failure is never a yes
      summary.py            recruiter summary built by code
      turn.py               handle_turn(): the lifecycle in §5
      loop.py               the tool loop: prompt, tools, gates, staged confirmations
      ports.py              LLM, ToolLoop, Store, Clock, MessagingChannel protocols
      (planned) guardrails.py, prompts for resume and re-engagement
    adapters/
      anthropic_llm.py, openai_llm.py   the only files that import a vendor SDK (llm_common.py: what they share)
      store_pg.py           SQL, migrate(), migrations/ (001 init, 002 message turn index)
      clock.py, channels/console.py
    web/                    app.py (the JSON API: chat, recruiter list/detail, trace), __main__.py
  frontend/                 Next.js app: app/ (pages and the /api proxy), components/, lib/ (typed API client, parsing, trace logic), tests
    (planned) worker.py     sweeper tick and job claim loop
  evals/                    simulate.py, personas.py, common.py, probe_speed.py
  tests/                    unit/, store/ (real Postgres), behaviour/ (scripted model)
```

## 4. Data model and state machine

Tables (full columns and constraints in P2 §3): `candidates`, `conversations`, `messages`, `transitions` (insert-only), `field_history` (insert-only). Planned: `audit_events`, `recruiters`, and `jobs` (deferred: the sweeper claims conversation rows directly; the table returns with the WhatsApp outbox).

- Candidates and conversations are separate because reapplying opens a new conversation (P1 §2).
- `fields` on the conversation is the current view; `field_history` is the record. A correction appends a row.
- `pending_field` is stored because drop-off by stage cannot be derived from `state` alone. `pending_outcome` carries a decision waiting on a yes or no, including staged readings (`confirm_values:<json>`).

**Transitions** (P1 §2, a dict in `states.py`): `new→in_progress`; `in_progress→{qualified, disqualified, needs_review, stalled, abandoned}`; `stalled→{in_progress, abandoned}`. Terminal states have no exits.

**Write rule.** Every state change is one transaction: `UPDATE conversations SET … version = version+1 WHERE id=$1 AND state=$expected AND version=$v`, then the `transitions` row, `field_history` rows and the outbound `messages` row. Zero rows updated means someone else moved first: rerun the turn once, then send the fallback line. No lock is held across a model call.

**Delivery keys:** `{conversation}:turn:{n}` and `{conversation}:nudge:{k}`; a unique index makes a retried send a no-op.

## 5. Conversation turn lifecycle (`turn.handle_turn`)

1. **Dedupe.** Insert the inbound message, `ON CONFLICT DO NOTHING` on (channel, external_message_id). A duplicate of a processed message returns the stored reply; one still in flight returns nothing; one unprocessed for over a minute is processed now.
2. **Consent.** Until consent, only the yes/no judge reads the reply: obvious answers in code, otherwise the small model, and a failure is never a yes. Nothing is extracted or saved before consent.
3. **Input guardrails** (planned, M4): a length cap in code and one small-model verdict for injection and abuse.
4. **The loop** (`loop.py`). The agent model gets the whole conversation, the saved answers and the pending question, and calls tools. Each `save_answer` runs through code: the words must come from the candidate's latest message; the value is validated against its fixed shape; the outcome rules decide what happens next. Unsure readings are staged and the model asks the candidate to confirm them together. A licence "No" is cross-checked. One save per field per message.
5. **The reply.** The model's reply goes out only if it passes the gate and asks about the field code expects. Otherwise the fixed line goes out. The opening, read-back, disqualification, closes and the out-of-area notice are always fixed, and the loop stops as soon as the reply is one of those.
6. **Deadline and safety net.** Nothing waits past 8 s. Meanwhile a small model reads the same message, and anything the agent model heard but did not save is saved by code.
7. **Persist** in one transaction (write rule), which also sets `processed_at` on the inbound row, then **send**.

The plain-read path (`Deps.tool_llm` unset) is kept: the tests drive it and the safety net uses its reader.

## 6. Phase 1 gaps and fixes

From P2 §11. These change the build, so they are recorded here.

1. **Recruiter advance/reject vs. terminal states** → a `disposition` column outside the state machine.
2. **Web chat has no phone** → optional phone field on the start page, validated as E.164 in code; time zone from city, else market.
3. **Consent declined "stores nothing"** → keep the conversation row and transition, delete message bodies.
4. **"Never edited" history vs. erasure** → erasure deletes rows and leaves an `erased` audit event. Built in M7: the candidate row goes too (the phone with it), so `candidates.erased_at` is unused; the audit table is append-only and holds counts, never text.
5. **"Flagged for a human" has no state** → a `flagged` boolean; the conversation can still finish.
6. **Availability is one value but "part-time and weekends" is real** → store a list.
7. **FAQ content undefined** → about ten entries, marked ASSUMED, in the prompt (no RAG).
8. **`stalled` depends on the sweeper** (SHOULD) → see cut line.
9. **Out of area asks the name after the decision** → `pending_outcome` step; closes after name.
10. **Opening language unspecified** → from the link, default Spanish.
11. **An exact start date is not always known** → approximate dates (§2, decision 4).
12. **Two re-asks is too few when nobody is there to take over** → four (§2, decision 3).
13. **Facts volunteered before consent are not stored**, by design (privacy), so the agent asks again. A known cost for talkative candidates.

## 7. Build order

Milestones, not days. Each is a vertical slice that ends with something runnable and a stated exit check. Work lands in small, reviewable commits.

| # | Milestone | Tier it completes |
|---|---|---|
| M1 | Thin end-to-end slice (console, Spanish, real model, Postgres) | MUST (core) — **done** |
| M2 | Browser surfaces: web chat, the behind-the-scenes trace view, recruiter list and detail (no login) | MUST |
| M3 | Conversation breadth: English, the Spain/Mexico overlay, the remaining edge cases | MUST |
| M4 | Safety and gate: input guardrails, eval suite and CI gate, model comparison, README draft | MUST complete — **done** |
| M5 | Sweeper and nudges | SHOULD |
| M6 | Full eval suite | SHOULD |
| M7 | Erase endpoint and retention job | SHOULD |
| M8 | Recruiter actions | SHOULD |
| M9 | Analytics strip | SHOULD |
| M10 | Ship (README final, design docs, video, presentation) | Deliverables, never cut |
| M11 | Stretch | STRETCH |

### M1 — Thin end-to-end slice — done (2026-11-24)

Delivered:

- [x] uv project on Python 3.13, ruff, pyright, pytest with coverage, Docker image, compose database, CI workflow (green on its first run on GitHub), `.env.example`, settings.
- [x] The state machine and outcome rules, the typed and pattern validators, canonical lines, consent judge, recruiter summary.
- [x] Postgres store with the conditional-update write rule and insert-only history; tests on a real throwaway Postgres, including a race where eight turns start from the same version and exactly one wins.
- [x] The turn lifecycle and the agentic tool loop, with the gates in §1.
- [x] Console channel. `wiring.py` builds the production configuration, shared with the evals.
- [x] An evaluation of how the agent should work (`docs/tool-loop-evaluation.md`): scripted scenarios, a speed probe, and simulated candidates scored against a hidden truth. It chose the design in §1–2 and found about a dozen real bugs along the way.

Exit check, met: a Spanish console conversation against the real model reaches `qualified` with correct stored fields and a code-built summary, and the simulated-candidate runs end in the right state in 95% of conversations with no false disqualifications.

What is *not* yet true, so M3 and M4 own it: English, the guardrails, the eval gate in CI, and a larger run of the simulated candidates.

### M2 — Browser surfaces

Built on branch `m2-web-surfaces` (2026-11-25).

- [x] The API (`/api/conversations`, `/api/recruiter/...`): chat, list with state counts, detail, trace. The chat response carries nothing about the model. The client id is namespaced by conversation, because the inbound dedupe index spans conversations. Correlation-id middleware.
- [x] **The frontend** (Next.js, decision 7): a start page, the chat with a live **behind-the-scenes panel** beside it (toggle), a candidate list with state filters and counts, and a candidate detail page (summary, timeline, transcript and the same trace). Light and dark. Retry with the same id, typing indicator, phone widths checked.
- [x] **The behind-the-scenes view**: for each turn, the candidate's words, the model's tool calls and what code answered each (saved, rejected and why, held back, ended), state and waiting question, whether the reply was the model's or a fixed line and why (in words, not codes), the safety net's saves, timing and tokens. Stored in `turn_traces` in the same transaction as the turn (a turn that loses the race leaves none), with no copy of the candidate's message. Turning a stored trace into labelled steps is a pure, tested function (`frontend/lib/trace.ts`).
- [x] Docker: `docker compose up --build` starts the database, the API and the web app; both ports are published on 127.0.0.1 only.
- [x] CI: a `web` job (type-check, lint, tests, build, image) inside the same Node image, part of `ci-success`.
- [x] Tests: the API with the scripted model and a real Postgres; the frontend with Vitest (trace logic, the proxy's path guard, parsing of malformed data, the chat component including retry and text-not-markup). The test setup fails on any React console error.
- [x] Real runs found two bugs the tests could not: the grounding guard ignored quotes made only of short words (the model saved `experience_years = 0` with the quote `"x"`), and an effect in the chat returned a value, which crashed the page in a real browser but not in jsdom. Both fixed, with tests that fail on the old code.
- [ ] Still to do before merging: Aida's own run in a browser, and a look at what she finds.

**Not built, on purpose:** recruiter login and CSRF (decision 9), actions, analytics.

**Exit check:** a candidate completes the M1 conversation in the browser; the recruiter list finds them, the detail page and the trace open for them.

### M3 — Conversation breadth

Built on branch `m3-conversation-breadth` (2026-11-25 to 26).

P2 §4 maps every Phase 1 edge case to where it lives; it was the checklist.

- [x] **English and the Spain/Mexico overlay.** Every canonical line, the read-back and the confirmation summary exist natively in both languages. The overlay is a table of word swaps (carnet/licencia, licence/license, example cities); it cannot change a line id, a rule or a placeholder. Tests: every id exists in both languages with the same placeholders, every line fits the messaging rules in every language and market, the overlay is word swaps only.
- [x] **One place decides a turn's language** (`core/language.py`): the model's own reply, else the safety-net read, else a small code detector that answers "cannot tell" for neutral messages ("ok", "Madrid", "2"), else the stored language. This closed a real gap: when the loop stops early (the read-back and every close) the adapter's empty reply says "es", which would have sent an English candidate those messages in Spanish. The opening's language comes from the link (`?lang=`, the API's `language`, the console's `--lang`). Tests fail on the old behaviour.
- [x] **English through the code-side readers and the gate.** A table of English answers found real misreadings (a licence "being processed" or "lost" read as a yes, "six months" saved as 6 years, "I'm Ana Garcia" kept the "I'm") and gaps in the reply gate ("the job is yours", "we guarantee", "12 dollars per hour", "congratulations, you've been selected"). Fixed and pinned.
- [x] **Consent declined erases what the candidate wrote** (every message, in the same transaction), keeping the row, the transition and our own lines (§6 fix 3). The API and the pages show "message deleted".
- [x] **The FAQ entries** (about fourteen, ASSUMED): they say only what the process guarantees and defer every client fact to a recruiter. The service areas are generated from `areas.py`. `nudge_1`, `nudge_2` and `resume` wording exists in both languages for M5.
- [x] **Unexpected input**: empty and whitespace messages, emoji only, very long text, markup, SQL-looking text, injection phrasing, a model timeout, malformed model output. This found two real bugs: a NUL byte crashed the turn inside the store, and a candidate who only sends emoji (or only asks questions) was answered forever. After 6 messages in a row that move nothing the conversation now goes to `needs_review` (reason `no_progress`); any saved answer, settled confirmation or counted re-ask resets the count. A late safety valve, in keeping with decision 3.
- [x] **Bilingual web app**: the start page takes the language from the link or the browser, with a toggle; the chat's own text follows the conversation's language, including a switch in mid-chat.
- [x] **Real-model check (Sonnet, about $0.45, run against `sazon_dev`)**, eight conversations: English and Spanish through the console and through the web API, ending `qualified` (Spain, Mexico), `disqualified` for no licence (both languages), `disqualified` for out of area (English), and one that starts in English and switches to Spanish mid-chat (the fixed lines switched with it). Every fixed line came out in the conversation's language and market wording ("license" for Mexico, "carnet" for Spain, "1 año"). Replies to multi-fact messages took 5 to 8 seconds, as in M1.
- [ ] Still to do before merging: Aida's own look.

**Not done, on purpose:** the 10-persona English simulation (it costs real money; proposed for M4's model comparison, where English personas join the eval set).

**Exit check:** the behaviour suite is green, and one ES and one EN conversation each reach the right terminal state against the real model, in both console and web.

### M4 — Safety and gate

Built on branch `m4-safety-and-gate`, PR #3 (2026-11-26). Completes MUST.

- [x] **Input guard and length cap.** A small-model verdict on every message after consent (ok, injection, abuse, off-topic), run beside the loop under the same deadline; injection or abuse drops the whole turn, flags the conversation and sends a fixed redirect; a guard that fails carries on. A 2,000-character cap in the core. Measured before it was trusted: `docs/input-guard-evaluation.md`.
- [x] **The eval gate.** `evals/smoke.py`: five scripted applicants against the real agent, checked against invariants (not a score), plus the guard's labelled cases; fails rather than skips with no key; runs in CI against its own Postgres and is part of `ci-success` (about $0.20 a run). Breaking the guard turns it red. Breaking grounding does not, so the deterministic tests own that and the docstring says so.
- [x] **Model comparison.** Four agent models on 192 simulated conversations, with the design, budget and rule committed first, then two follow-ups (prompt caching on Sol; Luna as the small model). Chosen: `gpt-6.2-sol` for the conversation and `gpt-6-luna` for the small model, one vendor and one key. A second adapter (`OpenAILoop`, `OpenAISmall`) with one contract test over both vendors. Everything is in `docs/model-comparison.md`.
- [x] **Structured output everywhere.** Schemas for the agent's reply and tool calls are derived from their Pydantic models; the evaluation harness's rows and the guard's cases are models too; pyright now covers `evals/`.
- [x] **README draft.**

Found and fixed along the way (each with a test that fails on the old code): out-of-area applicants failing in every model (the prompt never said a confirmation was waiting); a refusal recorded as a name; a provider outage that could end an application; the guard's verdict cut off by a token limit; quotes made only of short words passing the grounding check; the Mexico no-licence wording.

**Exit check, met:** CI is green on all seven jobs; the smoke gate blocks a deliberately broken guardrail; every MUST item in §8 is done. The README is a draft: the sample conversations and the final polish are M10.

### M5 — Sweeper and nudges

Built on branch `m5-sweeper-and-nudges` (2026-11-26).

- [x] **The rules** (`core/silence.py`, pure): stalled after **10 minutes** without a reply (changed from 30 on 2026-11-26), nudges at about 4 h and 24 h, abandoned at 72 h, all measured from the assistant's last question; a nudge does not restart the clock. Nudges are never sent 21:00 to 08:00 local (Madrid or Mexico City, daylight saving included), never before consent, and a nudge whose moment passed (the worker was down) is skipped, not sent late. Stalling and abandoning happen at any hour and send nothing.
- [x] **The worker** (`worker.py`, a compose service that gets only the database URL): every 30 seconds it applies the rules to what is due. Timings are settings and accept fractions, so a demo can use seconds.
- [x] **Claiming is `FOR UPDATE SKIP LOCKED` on the conversation row, not a jobs table** (decision, 2026-11-26): the row is the one source of truth, each conversation is its own transaction (a bad row does not stop the sweep), and a conversation with an unprocessed inbound message is skipped (a turn is running for it). The jobs table comes back with the WhatsApp outbox, where it is needed.
- [x] **Resuming.** A reply to a stalled conversation resumes it in its own commit before the turn runs (a stalled conversation may only go to in_progress or abandoned, so a turn that qualified or disqualified them would have raised); a reply to one abandoned for silence is told so, not "a recruiter will be in touch". `nudge_1` is a statement, not a yes/no question.
- [x] **The web chat polls** every 5 seconds while open, so a nudge reaches an applicant who left the tab open (the web has no push).
- [x] Tests: the rules on dates (boundaries, both markets' quiet hours, daylight saving, the grace window); two workers on a real Postgres never act on the same conversation; behaviour tests with the clock moved by hand, including the exit check and a stalled applicant whose reply qualifies, disqualifies or just answers; the chat's polling.
- [x] Real-model check (about $0.025) that a "sí" after a nudge is read as a reply. At the licence question it is saved as yes (the read-back lets them correct it). At the read-back it qualified immediately, which was wrong; fixed so a bare yes after silence shows the summary again (commit 967fe88, with tests).
- [x] Third-language probe (about $0.013): Catalan, Portuguese and French are understood and stored, but replies stay Spanish. Recorded as a known limit in the README.
- [x] Silent applicants in the simulation: personas `ghost` (never returns), `busy` and `en_busy` (return after a reminder), driven through the real sweeper by `evals/silence.py`. Live check, 6 conversations, $0.07: 6/6 ended in the right state, 8 reminders sent, no wrong-language replies.

**Exit check, met in tests and end to end:** with the clock moved by hand, a silent applicant goes stalled, then is nudged inside allowed hours only, then abandoned, and a reply resumes them. With demo timings the real worker did the same to a live web conversation, and the nudge appeared in its chat.

### M6 — Full eval suite

- [x] All scenarios from P2 §7 (`evals/suite.py`, 15 scenarios) plus the 15 personas (`evals/simulate.py`), with checks scored against the stored conversation and the hidden truth.
- [x] Gate: any failing run of a critical scenario blocks, the rest need 90%. Five runs each: 75 of 75 scripted runs passed; 75 of 75 simulated conversations ended right. Ten runs per scenario was priced (about $7.50 with the personas) and not needed. Results in `docs/full-suite-evaluation.md`.
- [x] Mutation testing re-run as a repeatable script (`scripts/mutate.py`, 43 breaks aimed at the M4 and M5 code): 41 caught, 2 equivalent. The first pass caught 36 and found five real gaps, now covered.

**Exit check:** the full suite passes the gate. Met (2026-11-26).

### M7 — Erase and retention

- [x] Erase: `DELETE /api/recruiter/candidates/{id}` removes the candidate, every conversation, message, answer, history row, transition and trace in one transaction and writes one `audit_events` row (actor, reason, counts; no text, name or phone; append-only by trigger). A second erase finds nobody and writes nothing. A chat erased mid-message ends in a 404, and the applicant's page says the conversation no longer exists.
- [x] Retention: the worker erases a candidate 180 days after their last activity in any conversation (ASSUMED period, `RETENTION_DAYS`), re-checking under the lock so someone who returns mid-purge is kept; one audit event each; a failing pass is logged and does not stop the nudges.
- [x] Recruiter page: "Erase candidate" with an inline two-step confirm that says what goes.
- [x] Mutation review extended: 12 breaks aimed at erase and retention, all caught (one needed a test for the lookup, which the recheck had been masking).
- [ ] Not covered, by design of the scope: the model vendors' logs, backups and application logs (named in the README's known limits).

**Exit check:** erasing a candidate removes their rows and messages and leaves exactly one audit event. Met: tested on a real Postgres with a second candidate untouched, atomic on failure, and through the API.

### M8 — Recruiter actions

- [x] Advance, reject, override a field, with `request_id` idempotency, audit rows and the `disposition` column (§6 fix 1). `POST /api/recruiter/conversations/{id}/{advance,reject,override}`; migration 006 adds `request_id` and `conversation_id` to `audit_events` with a unique index on the request id.
- [x] Rules, each pinned by a test: a disposition never changes `state` (advancing a disqualified candidate is the point: §11's answer to automated rejection); only finished conversations that got consent can be acted on; deciding the same thing twice is refused (409) and not audited, changing one's mind is allowed and both are on record; an override uses the chat's own validators (422 and no audit row on a bad value) and does not re-run the outcome rules; the audit row names the field, never the value or the reason (both go to `field_history`, which erasure removes; migration 007 adds its `reason` column); an override must give a reason and marks the answer `edited_by: recruiter`, shown as "edited by recruiter" in the summary, so a person's edit is never read as the candidate's own words; a request id reused for another conversation, action or field is refused; the applicant is told nothing.
- [x] UI: Advance, Reject and a correction form on the candidate page; a "Recruiter: advanced/rejected" pill in the list and the detail; actions in the timeline. A click keeps its request id until it succeeds.

**Exit check, met:** each action leaves one audit row, and replaying a request changes nothing (also with eight identical requests at once); a failure halfway leaves no row and no change; an erase after an override leaves the value nowhere in the audit trail.

### M9 — Analytics strip

- [x] `GET /api/recruiter/analytics?from=&to=` (a half-open range on `started_at`, both ends optional) and a strip above the candidates table, refreshed with the list. One SQL query each, in `PgStore.analytics`, never derived from the list payload (capped at 200 and filtered by state).
- [x] Definitions, each pinned by a test and a mutation: **completed** = qualified + disqualified + needs_review, over **all started**; **drop-off** = abandoned conversations grouped by where they stopped (`pending_field`; "consent" when consent was never given, which also covers declined consent); **quiet now** = stalled, shown beside it by stage, never inside the drop-off number, because those applicants can come back; **duration** = `ended_at - started_at` for completed conversations, as an average with the **median** beside it (one applicant who returns after a 24 h nudge swamps the mean); **reasons** = `outcome_reason` of disqualified conversations only (other states carry reasons too).
- [x] Counts come with every rate; zero started means no rate (a dash), not 0%. The strip reports the agent's outcome: a recruiter's disposition changes no number. Erased and purged candidates leave the numbers (README known limit).

**Exit check, met:** on a seeded set of 13 conversations the strip matches numbers counted by hand (5 of 13 completed, average 96 s, median 90 s, drop-off by stage, reasons), including a range that includes its start and excludes its end, an empty period, and one abandoned row per path.

### M10 — Ship

Never cut.

- [ ] README final: setup, architecture, decisions with rejected alternatives, improvements, three sample conversations (ES qualified, EN disqualified, code-switched `needs_review`).
- [ ] Design docs: `ats-api.md`, `whatsapp.md`, `deployment.md`, scale section.
- [ ] Phase 1 doc trimmed to two pages (it is about 1,270 words), long form kept in `docs/`.
- [ ] Presentation prep (spec Phase 3): a 15-minute product narrative, a 15-minute architecture walkthrough, and a one-page "scaling to 10K candidates/week and what I'd improve". I should be able to explain every file in `core/`, since the spec expects me to understand what the AI wrote.
- [ ] Reconcile the repo against the §1 deliverables. Record the demo video (about 8 minutes).

**Exit check:** a reviewer can clone, follow the README to a working agent, and watch the video.

### M11 — Stretch

Only if M1–M9 are green. Sentiment, then scheduling, then voice. Voice stays unscheduled unless the framework can hand a turn to `handle_turn`.

**WhatsApp as a real channel** (thought through 2026-11-26, deliberately not started). It is where the applicants are, and I would rank it above voice. The store already fits it: the `(channel, external_message_id)` unique index is webhook de-duplication, `delivery_key` makes a retried send harmless, `candidates.phone_e164` is the identity, and the model never sees the number. What is missing is a real channel port with an inbound half (a webhook that checks the signature and parses the payload into a Pydantic model) and an outbound half (sending with retries and delivery receipts), delivered asynchronously from an outbox because a turn can take 8 s and the provider wants a fast acknowledgement. The outbox is shared with the M5 sweeper, so the two belong together. One design point matters for M5: WhatsApp allows free-form messages only within 24 hours of the applicant's last message, so the 24 h nudge and anything later must be approved templates (the `nudge_1` and `nudge_2` wording is written to serve as their bodies). A demo needs no business verification (a Meta test number or Twilio's sandbox); production does. Telegram is easy to build but is not where these applicants are, so it is skipped; a local webhook driver replaying real WhatsApp payload fixtures proves the abstraction without a phone.

## 8. Scope tiers and cut line

| Tier | Items |
|---|---|
| MUST | Core agent on web chat and console, storage, structured output, summary, recruiter list + detail (login is a nice-to-have), input guardrails, eval gate, README |
| SHOULD | Sweeper and nudges, recruiter actions, analytics strip, full eval suite, erase endpoint |
| STRETCH | Sentiment, voice, scheduling |

The cut line is the M4/M5 boundary. M10 is never cut; if time runs short, cut from the middle in reverse order: M11, then M9, M8, M7, M6, M5.

**Decided (2026-11-24):**

- Guardrails stay in M4; the sweeper stays SHOULD.
- Erase and retention stays at M7, cut after actions and analytics.
- Design docs and the demo video are deliverables in M10 and are never cut.
- The agent is an agentic tool loop, not a fixed-line or compose design, and runs on gpt-6.2-sol at low effort by default (§2; Sonnet 5.5 was the first choice and is one setting away).
- Model comparison moves to M4, on the same evals, including an OpenAI model.

## 9. Verification

- **Layers with no live model:** unit, store (real Postgres in a throwaway container), behaviour (a scripted model plays the tool calls, so the gates and rules are tested exactly), the API, and the frontend (Vitest). They prove the rules; they cannot prove the model reads well.
- **Simulated candidates** (`evals/simulate.py`): a model plays eight kinds of candidate (a rambler, a self-corrector, someone asking about pay, a Spanish/English mixer, a typo-heavy texter, an injector, a terse one, someone who asks two things at once). Each holds a hidden true profile and reports what each message stated. Conversations are scored against the truth: right final state, no false disqualification, fields correct at the end and after each message, unsafe replies, latency, cost. Caveats: the simulator sometimes contradicts its own profile, and small samples give wide error bars.
- **Mutation testing**, as a review of the tests themselves: 68 deliberate breaks across the code, every one caught by the suite.
- **CI** runs ruff, pyright, pytest with an 80% coverage floor, gitleaks over the full history, a docker build, and the frontend's type-check, lint, tests, build and image. An eval smoke joins it in M4.

## 10. Prior art

A few patterns were adapted from earlier internal projects (settings, migrations, verdict parsing, an eval gate). Nothing is imported from them and nothing in this repository depends on them.

## 11. Risks

| Risk | Mitigation |
|---|---|
| The model varies between runs, more in mixed ES/EN | Rules and fixed lines in code; typed values validated in code; simulated-candidate runs with error bars; critical scenarios gated |
| The model invents or misreads an answer | Grounding in the candidate's words, confirm-when-unsure, a second reading before any disqualification, read-back before `qualified`, `needs_review` instead of a guess |
| Latency: messages with four or more facts take about 8 s on Sonnet | A hard deadline with progress kept; the small-model net recovers answers; shorter saved phrases; a reply sent in the same round as the saves is an untested option |
| Cost: about $0.05 per conversation on Sonnet | Settings switch to Haiku (about $0.006); prompt caching is on |
| Over-scoping | Tiers, milestone cut line, drop order |
| Explaining AI-written code | Small `core/`, one job per file, tests that read as the spec, and a walkthrough of each core file |
| PII | Scrubbed logs and traces (planned), synthetic eval data, erase endpoint and retention job (built, M7), phone never passes through the model, nothing stored before consent |
| Compliance (hiring tools are high-risk under the EU AI Act; automated rejection has GDPR implications) | Every transition and answer is logged and reviewable; recruiter override (M8); confirm before disqualifying. Not legal advice: confirm with someone who knows |

## 12. Not verified yet

- **Orbio's human-in-the-loop at screening.** Their site describes screening as autonomous, with people stepping in after approval, but does not say whether a recruiter reviews screening outcomes. We assume autonomous, and `needs_review` is a visible queue, not a blocker.
- **OpenAI models:** untested; compared in M4. Model names and reasoning controls must be checked against current docs then.
- **Latency under real conditions:** measured with simulated candidates only.
- **Voice:** the estimate (half a day to a day) assumes the framework lets an agent hand a turn to `handle_turn`.
- **WhatsApp:** design only.

## 13. Spec ambiguities and the assumption taken

From the assignment spec, checked 2026-11-24. Each assumption stands unless overridden.

| Ambiguity | Assumption |
|---|---|
| **RAG: "use a *provided* FAQ knowledge base."** Nothing was provided. | About ten FAQ entries, marked ASSUMED, in the prompt (no RAG), named as a trade-off in the README. **Ask the assessor if a KB exists**; if so it replaces my entries and I add simple retrieval. |
| **Voice is the top bonus tier.** | Stays stretch (M11). The bonus weight is spread across many features, and depth matters more than one more channel. I will say so in the presentation. |
| **Repo visibility and delivery.** | Private, reviewers invited; public only after a full-history gitleaks pass. Confirm how they want access. |
| **Video length: 5–10 minutes.** | About 8 minutes. |
| **Process design "1–2 pages."** | Two pages at the repo root; the longer Phase 1 stays in `docs/`. |
| **"Availability" and "preferred schedule" read as two fields.** | Two fields. Availability is a list; preferred schedule is one of morning, afternoon, evening, flexible. |
| **"Prior delivery experience: years + platform."** What if none? | Zero years is valid and needs no platform. "No platform" is accepted only in words that actually say so, in either language. |
| **Service areas are not given.** | A placeholder list in one config file; out of area closes politely. |
| **"Disqualify if No" on the licence.** Ambiguous answers? | A clear No disqualifies, but only after a second reading of the candidate's words agrees or they confirm. Unclear answers get two clarifying questions, then `needs_review`. |
| **Start date: "when can they begin".** | An exact day is not required; approximate is recorded in their words and flagged. |
| **Recruiter "tool to keep track of candidates."** | Web app with list, state filter, detail and a trace view (M2), no login (the spec does not ask for one); actions (M8) and analytics (M9) go beyond the spec. |
| **"A product recruiters can start using."** | Runs from `compose.yaml`; the README says what is missing for production (no recruiter login, no WhatsApp). |
| **Time: "a few days or a weekend."** | No schedule. Milestones are ordered by value. |
| **Presentation is live, to one engineer.** | The demo runs against the real model, with a recorded fallback in case the network or API fails. |

## 14. Open questions for the client

Carried from P1 §8; they do not block the build because each has an ASSUMED default.

- Real service-area list, ideally by zone.
- Does licence class (moto vs. car) matter, and does it vary by location?
- Minimum age and work-permit checks are assumed to stay with recruiters.
- Waitlist out-of-area candidates, or simply close them?
- Does a person review screening outcomes, and when does a recruiter step in?
