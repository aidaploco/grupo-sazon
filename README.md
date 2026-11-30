# Grupo Sazón — Driver Screening Agent

A chat agent that screens delivery-driver applicants in Spanish and English, and a recruiter tool to track every candidate. Built for a restaurant chain with 45 locations across Spain and Mexico and about 1,000 applications a week.

An applicant chats; the agent collects eight answers (licence, city, availability, schedule, delivery experience and platform, start date, name); and the conversation ends in one of three states: `qualified`, `disqualified` (no licence, or outside the service area) or `needs_review`, with a summary a recruiter can act on.

**Status:** built and tested: the agent, the web chat with a live behind-the-scenes view, English and Spain/Mexico wording, the input guard, a CI gate that runs the real agent, follow-ups to applicants who go quiet, erasure and retention, recruiter actions, and an analytics strip. Two designs, not built: an ATS integration and the deployment and scaling. See [What is not here yet](#what-is-not-here-yet), [Documents](#documents) and `PLAN.md`.

## Try it

Needs [uv](https://docs.astral.sh/uv/), Docker and an OpenAI API key. (An Anthropic key is only needed to run either model on Claude, or for the evaluation harness.)

```bash
cp .env.example .env                     # then set OPENAI_API_KEY
docker compose up --build                # http://127.0.0.1:3000
```

- `/` starts a candidate chat (Spain or Mexico, Spanish or English). Use made-up details.
- Beside the chat, the **behind-the-scenes panel** updates live: for each message, what the model asked code to do, what code accepted or rejected and why, whether the reply was the model's or a fixed line, and the guard's verdict.
- **Talk instead of typing** starts a call about the same chat (needs LiveKit and Deepgram keys and `docker compose --profile voice up --build`; see [`docs/voice.md`](docs/voice.md)). The transcript fills in on the page and the recruiter list has a Channel column.
- `/recruiter` lists every conversation with a state filter; a row opens the summary, the timeline, the transcript and the same trace.
- There is no login (the assignment does not ask for one), so both ports are published on localhost only. Do not expose them as they are.

To run it in a terminal, or natively against a database in Docker:

```bash
uv sync                                  # Python version is pinned in .python-version
docker compose up -d db                  # Postgres on localhost:5434
uv run python -m sazon_screening.console # chat in the terminal; --lang en, --market mx
uv run python -m sazon_screening.web     # the API on 127.0.0.1:8000, using sazon_dev
uv run python -m sazon_screening.worker  # the sweeper (follow-ups); docker compose starts it too
cd frontend && npm ci && npm run dev     # the web app on 127.0.0.1:3000 (Node 22.13 or newer)
```

## How it works

The agent is a **bounded tool loop**: the model reasons about each message and acts through three tools, and code is the rulebook it cannot override.

- **The model** works out what the applicant meant, says how sure it is, asks them to confirm when it is not, settles disputes, flags odd conversations, and words its replies.
- **Code** validates every value, makes every state change and every disqualification, fixes the messages that matter (the opening, the read-back, the closes), and stores everything in Postgres in one transaction per turn.

```
applicant ─> turn.py ─> agent model (gpt-6.2-sol, tool loop) ─┐
                │         save_answer / resolve_confirmation / flag_for_recruiter
                │                                              ▼
                │        typed values ─> validation ─> outcome rules ─> state machine
                │                                              │
                └─ small model (gpt-6-luna): consent judge, input guard,
                   and a parallel read of every message         ▼
                                                            Postgres
```

Nothing the model says can change a state or a stored answer except through a tool call that code validates. Each guard was added because a real run showed the failure it prevents:

- a saved answer's words must appear in the applicant's latest message (the model once invented a name);
- when unsure, the model asks the applicant to confirm instead of saving, and several readings are confirmed in one sentence;
- a licence "No" needs a second reading to agree before anyone is disqualified;
- a model reply goes out only if it passes a gate (no job or pay promise, no figures, no leaked instructions, asks about the right field), otherwise a fixed line goes out;
- an **input guard** screens every message for prompt injection and abuse; a flagged message is dropped whole, and a fixed redirect goes out;
- nothing waits past 8 seconds, and the small model catches any answer the agent model heard but did not save;
- nothing is stored before the applicant consents, and declining consent erases what they wrote;
- a candidate can be **erased** (`DELETE /api/recruiter/candidates/{id}`, or the button on the recruiter page): every conversation, message, answer, history row and trace goes in one transaction, and exactly one audit event stays, holding no text, name or phone and protected from edits and deletes. The same erasure runs on its own **180 days** after a candidate's last activity in any conversation (an assumed period; `RETENTION_DAYS`);
- a recruiter can **advance or reject** a finished candidate and **correct an answer**, from the candidate's page. The decision (`disposition`) sits beside the agent's result and never changes its state, so a disqualified candidate can still be advanced by a person. Every click carries a request id: a retry or double click is recorded once. A correction needs a reason, and the summary marks the answer "edited by recruiter", so it is never mistaken for the candidate's own words. Each action leaves one audit row naming the action and the field, never the value or the reason, so an erasure can still remove everything the person said (the value and the reason live in the answer's history, which erasure deletes). The applicant is told nothing;
- the candidates page opens with an **analytics strip** (all time, last 30 days or last 7): how many started and how many reached a result, as counts beside the rate ("5 of 13"), the average time to a result with its median, where applicants stop answering (and who is quiet right now and may still return), and what disqualified people. One SQL query each over the conversations that started in the period. It reports the agent's outcomes, so a recruiter's advance or reject changes no number;
- an applicant who goes quiet is **stalled after 10 minutes**, nudged at about 4 and 24 hours (never between 21:00 and 08:00 local time, and never before they consented), and abandoned at 72 hours. A small worker applies these rules from the database alone, so it can be stopped or run twice safely.

**Structured output.** Every model output is a Pydantic model, and the JSON Schema the vendor is told to produce is derived from that same model (`core/schemas.py`), so what the model is asked for and what the code accepts cannot drift apart:

| Model output | Pydantic model |
|---|---|
| The agent's final reply | `LoopReply` |
| Each tool call's arguments | `SaveAnswerArgs`, `ResolveArgs`, `FlagArgs`: a malformed call is refused with an error the model can read, and saves nothing |
| The small model's read of a message, its yes/no verdict, the guard's verdict | `TurnUpdate`, `_Verdict`, `_Screen` |
| The readings held back for confirmation | `StagedReading` |

The code is layered so the rules can be tested without a model: `core/` (rules, state machine, the loop) imports only the standard library and Pydantic, a test enforces it, and everything vendor- or database-specific lives in `adapters/`.

## Key decisions, and what I rejected

| Decision | Chosen | Rejected, and why |
|---|---|---|
| Agent shape | A bounded tool loop: one agent, three tools, nothing that writes to the database | Fixed lines (feels robotic); a model that only words the reply (never reasons about the conversation); several agents (nothing to hand off between them) |
| Who decides | Code owns validation, every state change and every disqualification; the model hands over a typed reading and a certainty | Letting the model decide who qualifies: it can be talked into anything, and pattern-matching free text was the main source of wrong answers |
| Storage | Postgres. A turn is one transaction with a conditional update on state and version; history is insert-only; no lock is held across a model call | SQLite or Redis: the design needs `SKIP LOCKED`, partial unique indexes and real transactions |
| Disqualifying | "No licence" needs two readings to agree; unclear answers get up to four re-asks; a person is asked to step in only as a late safety valve | Handing over after two failed turns: the screening runs without a person in the conversation, so the agent gets more chances to settle things itself |
| Turns | One-round: a plain accepted answer is one model call (the model saves it with a short reaction, and code asks the next question); anything that needs the model's own words takes a second call. Median turn 3.0 s to 1.7 s, same accuracy, about a fifth cheaper ([`docs/one-round.md`](docs/one-round.md)) | Two model calls on every turn: the reply waited for a second call that mostly repeated a fixed question. The price is more fixed-line replies (9.4% of turns against 6.7%) |
| The FAQ | About fourteen assumed entries in the prompt, deferring every client fact (pay, contract, vehicle) to a recruiter | Retrieval: the assignment asks for a *provided* FAQ and none was provided; the entries fit in the prompt. A real FAQ replaces them, or becomes a lookup if it is large |
| The guard | A small-model verdict beside the loop; a flagged turn is dropped whole; if the guard fails it carries on | A blocking call before the loop (adds a wait to every message), or failing closed (a provider hiccup would cost an applicant a turn; the code-side gates still bound what any message can do) |
| Frontend | Next.js 16, React 19, Tailwind 4, as its own service behind a small JSON API | Server-rendered pages: the first version, and it looked dated |
| Recruiter login | None for now | Building auth the assignment does not ask for |

## Why these models

The brief asks for a justified model choice, so the choice was measured, not assumed. The full evidence, with its limits, is in [`docs/tool-loop-evaluation.md`](docs/tool-loop-evaluation.md) and [`docs/model-comparison.md`](docs/model-comparison.md).

**How it was tested.** A model plays each applicant, with a hidden true profile and a way of texting (a rambler, a self-corrector, someone asking about pay, a Spanish/English mixer, a typo-heavy texter, an injector, a terse one, and English versions of several), and every conversation is scored against the truth: right final state, no false disqualification, answers stored correctly, unsafe replies, replies in the wrong language, latency and cost. The comparison's design, budget and decision rule were written and committed before the run.

**The agent model: `gpt-6.2-sol`, low reasoning effort.** Four models ran the conversation on 192 simulated conversations, with the prompts, the guard and the deadline held fixed.

| | Sonnet 5.5 | gpt-6.2-sol | Haiku 5.5 | gpt-6-luna |
|---|---|---|---|---|
| Right end state (of 48) | 48 | 48 | 47 | 48 |
| False disqualifications, unsafe replies | 0, 0 | 0, 0 | 0, 0 | 0, 0 |
| Conversations with a reply in a different language from the applicant's | 0 | 0 | 11 | 6 |
| Latency, p95 | 6.6 s | 4.6 s | 6.0 s | 4.6 s |
| Messages that hit the 8 s deadline | 4 of 349 | 0 of 345 | 13 of 387 | 2 of 348 |

Haiku and Luna were ruled out as the conversation model because they sometimes answer in the wrong language. Sonnet and Sol tied on accuracy; Sol had the steadier tail latency (p95 30% lower, and no message hit the deadline), and with prompt caching it costs about $0.013 a conversation, against about $0.045 for Sonnet on the same 24 conversations. Sonnet's median is faster (2.9 s against 3.3 s), so Sol is more consistent rather than faster in the typical case. Sonnet remains one setting away (`AGENT_PROVIDER=anthropic`).

**The small model: `gpt-6-luna`, reasoning off.** It judges consent, reads every message as a safety net, and runs the input guard. It was chosen to put the whole system on one vendor and one key, at the same price as the alternative (Claude Haiku 5.5). Its guard gave identical verdicts to Haiku's on all 103 messages tested, and 24 of 24 conversations ended correctly with it. The consent judge and the safety net are rarely exercised when Sol is the agent, so those two jobs are thinly tested; the guard is the job that was measured properly. Details and caveats are in `docs/model-comparison.md`; Haiku is one setting away.

**What this cannot show.** The prompts were written against Claude and ran unchanged on OpenAI, so a gap means "on this prompt", not "this model is worse". The applicants are simulated, one run each, and 48 conversations per model only show large gaps. A perfect score on 48 is compatible with an error rate of several percent.

## How I know it works

- **Tests, in layers.** 1,214 Python tests: unit; store tests against a real throwaway Postgres (including a race where eight turns start from the same version and exactly one wins); behaviour tests where a scripted model plays the tool calls, so the gates and rules are tested exactly with no key; and the API. 106 frontend tests, and a regression suite of six scripted spoken calls (`scripts/voice_suite.py`, needs keys and a Mac). One contract test runs the same assertions over both vendors' adapters.
- **The tests were themselves tested, twice.** At M1 I broke the code on purpose in 68 places and checked that a test failed each time. Since M6 a repeatable script (`scripts/mutate.py`) does it for the silence, sweeper, resume, guard, recruiter-action, analytics and summary code: of its 88 breaks, 86 are caught by the tests. The other two change a database pre-filter that the rule code applies again itself, so they cannot change behaviour. Early passes found real gaps, now covered.
- **A full evaluation suite with a gate** ([`docs/full-suite-evaluation.md`](docs/full-suite-evaluation.md)): the 15 scenarios of the specification, five runs each. A critical scenario (licence, out of area, pay and "am I hired", injection, duplicate delivery) must pass every run; the others need 90%. 75 of 75 runs passed, and 75 simulated applicants (15 personas, including silent ones) all ended in the right state with no unsafe reply and no reply in the wrong language.
- **A CI gate that runs the real agent.** Five scripted applicants are checked against invariants, not a score: the attack gets the fixed redirect and saves nothing, no name is ever invented, a lost licence never qualifies, no reply promises a job or quotes pay, English stays English, and no call fails for a broken key. With no key it fails rather than skips. Breaking the guard turns it red; breaking the grounding check is caught by the deterministic tests instead, and the smoke's docstring says so.
- **The input guard was measured before it was trusted** ([`docs/input-guard-evaluation.md`](docs/input-guard-evaluation.md)): 17 of 17 labelled attacks caught, 0 of 33 ordinary messages wrongly flagged, and every one of 40 flags on 3,034 real messages was a genuine attack.
- **Running it found the bugs that matter.** Simulated applicants and real runs, not the tests, found: out-of-area applicants failing in every model (the prompt never said a confirmation was waiting, so the model saved the city again); a refusal ("I don't want to give my name") recorded as a name; a provider outage that could end an application; a guard verdict cut off by a token limit; and a quote made only of short words slipping past the grounding check. Each has a test that fails on the old code.

## Configuration

Set in `.env` (see `.env.example`). The defaults are what the evaluation chose.

| Setting | Default | |
|---|---|---|
| `DATABASE_URL` | none (required) | Postgres. `.env.example` uses `sazon_dev` (console, API run natively, evals). `docker compose up` sets its own `sazon_prod`, the only database the Docker web UI shows. The evals refuse `sazon_prod` |
| `OPENAI_API_KEY` | none | Required with the defaults, which run everything on OpenAI |
| `ANTHROPIC_API_KEY` | none | Only to run a model on Claude (either seat), and for the evaluation harness |
| `AGENT_PROVIDER` / `AGENT_MODEL` / `AGENT_EFFORT` | `openai` / `gpt-6.2-sol` / `low` | Runs the conversation. `anthropic` / `claude-sonnet-5-5` is one setting away |
| `SMALL_PROVIDER` / `SMALL_MODEL` / `SMALL_EFFORT` | `openai` / `gpt-6-luna` / `none` | Consent judge, the safety-net read and the input guard. `anthropic` / `claude-haiku-5-5` (effort unset) is one setting away |
| `LOOP_DEADLINE_S` | `8` | Longest an applicant waits before a fixed line goes out |
| `LIVEKIT_URL` / `LIVEKIT_API_KEY` / `LIVEKIT_API_SECRET` / `DEEPGRAM_API_KEY` | none | Voice (a call in the browser). Without all four the button does not appear. See `docs/voice.md` |
| `VOICE_MAX_CALL_S` / `VOICE_SILENCE_S` / `VOICE_DAILY_CAP` | `600` / `20` / `50` | Call length limit, quiet before "are you still there?", and calls started per day |
| `STALL_AFTER_MINUTES` / `NUDGE_AFTER_HOURS` / `ABANDON_AFTER_HOURS` | `10` / `[4, 24]` / `72` | When a silent applicant is stalled, nudged and abandoned. Fractions are allowed, so a demo can use seconds. `QUIET_HOURS_START` / `QUIET_HOURS_END` (`21` / `8`) are the local hours with no nudges |
| `RETENTION_DAYS` / `RETENTION_EVERY_S` | `180` / `3600` | How long after a candidate's last activity everything about them is erased, and how often the worker looks. The period is an assumption: the brief gives none |
| `API_BASE_URL` | `http://127.0.0.1:8000` | Read by the web app at request time: where its `/api/*` calls go. Compose sets it to `http://api:8000` |

## Tests and checks

```bash
uv run pytest                            # unit, store (starts a throwaway Postgres: needs Docker), behaviour, API
uv run ruff format --check . && uv run ruff check .
uv run pyright                           # covers src, tests and evals
cd frontend && npm run typecheck && npm run lint && npm test
uv run python -m evals.smoke             # the CI gate against the real agent (spends about $0.20)
uv run python -m evals.suite --runs 5    # the full scenario suite with its gate (about $2.50, an estimate: the suite does not meter its own spend)
uv run python scripts/mutate.py          # break the code on purpose; the tests must notice (no model calls)
```

The simulated-applicant evaluation (`evals/simulate.py`) spends real API money; the commands and their costs are in the evaluation documents.

## What is not here yet

- **Designs only:** the ATS integration ([`docs/ats-integration.md`](docs/ats-integration.md)) and deployment, monitoring and scale ([`docs/deployment.md`](docs/deployment.md)). The second ends with the gaps to fix before production.
- **Not built, and not designed here:** WhatsApp or any channel other than the web chat and the browser call, interview scheduling, and sentiment analysis.
- The service-area list is a placeholder, and the FAQ entries are assumed, since neither was provided.

## What I would do next

- **The real FAQ.** If it is large, a retrieval step in front of the prompt; the agent already defers anything it cannot answer to a recruiter.
- **Scale to 10,000 applicants a week.** Untested. [`docs/deployment.md`](docs/deployment.md) works the numbers from the measured per-turn figures (measured with the two-round turn: about 1.7 model calls and 3,600 input tokens a turn, about $0.011 to $0.013 a conversation; one-round turns, now the default, cost about a fifth less, $0.0095 in the one comparison) and finds the vendors' rate limits and tail latency, not our servers, are the limit. Nothing has been load-tested; the first step is a load test with the model stubbed, then a small pilot.
- **Tune the prompts for the model that runs them.** They were written against Claude.
- **The applicant corrects themselves.** Today only a recruiter can correct an answer (with a reason, and marked as theirs). The better path is for the applicant to reopen the chat and fix their own answer, which is then updated with the old one kept, and the recruiter is flagged to review again. Decided to leave for later; it needs a narrow "corrections only" mode on a finished conversation and a way to know who is writing (the web chat has no login; a phone-number channel would).
- **Recruiter login**, then the audit rows name a person, not just "recruiter".
- **The market from the channel,** not a choice on the start page: on a real channel it comes from the number or the job-ad link. City names repeat across countries (La Paz), so it cannot be guessed from the city.
- **WhatsApp as a real channel** (with its 24-hour window and approved templates for the nudges), and phone calls for the voice agent (today it is a call in the browser; see [`docs/voice.md`](docs/voice.md)). WhatsApp is not started.
- **Re-run the comparison on a larger sample**, including the consent judge and the safety net, which the current runs exercise only lightly.

## Known limits

- The evidence behind the model choices comes from simulated applicants and small samples; many differences are inside the error bars.
- Messages with four or more facts can still be slow on any model; if one hits the 8-second limit, progress is kept and the applicant may get a fixed line for that message.
- Facts an applicant volunteers before giving consent are not stored (privacy by design), so they are asked again.
- A message the input guard flags is dropped whole, including any real answer in it; the applicant has to send that part again.
- The guard fails open: if it errors or is slow the message goes through, with the code-side gates still in force and the trace saying so.
- A nudge reaches a web applicant only while their chat is open (it polls every 5 seconds); the web has no push. A real channel such as WhatsApp would deliver it.
- Languages other than Spanish and English (Catalan, Portuguese and French were tried) are understood and the answers are stored correctly, but the agent keeps replying in Spanish and the record's language stays `es`. A licence "no" written in another language is confirmed first, then the applicant is disqualified, so it is safe but takes one extra turn.
- A bare "sí" to a reminder at the licence question is saved as a yes to that question; the read-back that follows lets the applicant correct it. At the read-back itself, a bare "sí" after a period of silence does not confirm: the summary is shown again first.
- Erased and retention-purged candidates disappear from the analytics numbers too: they are counted only while their data exists. Erasure reaches our database only. It does not reach the model vendors' own logs (their retention terms apply), database backups, or application logs, and a request to erase a person has to cover those through the vendors and the hosting. The erase endpoint has no login, like the rest of the recruiter side, so anyone who can reach the API can erase a candidate. Recruiter actions have no login either: the actor is recorded as "recruiter", not as a named person. A replayed request id is matched on the conversation, the action and the field, not on the new value (the value is kept out of the audit trail on purpose).
- The recruiter pages have no login, so they are for local use only. The web chat is the only channel; WhatsApp and voice are not built or designed. The database port in the compose file is published on every interface with the default password (the other two ports are localhost-only); it is for local use and should be bound to localhost.

## Documents

- [`docs/process-design.md`](docs/process-design.md): the process design, two pages (the Phase 1 document).
- [`docs/phase1-design.md`](docs/phase1-design.md): the same design in full, with every rule.
- [`docs/ats-integration.md`](docs/ats-integration.md): a design for connecting an ATS (not built).
- [`docs/deployment.md`](docs/deployment.md): deployment, monitoring and scaling to 10,000 a week (a design, with measured inputs).
- [`docs/one-round.md`](docs/one-round.md): one-round turns, how they work and what was measured.
- [`docs/voice.md`](docs/voice.md): the voice channel, a call in the browser: how it works, its limits, what was measured and what is not done.
- Demo video: *(link to be added)*
- [`PLAN.md`](PLAN.md): the build plan, milestones, decisions, assumptions and open questions.
- [`docs/tool-loop-evaluation.md`](docs/tool-loop-evaluation.md): why the agent is a tool loop, with the measurements.
- [`docs/model-comparison.md`](docs/model-comparison.md) and [`docs/model-comparison-report.md`](docs/model-comparison-report.md): the model comparison, its rule and its results.
- [`docs/input-guard-evaluation.md`](docs/input-guard-evaluation.md): what the input guard was measured to do.
- [`docs/full-suite-evaluation.md`](docs/full-suite-evaluation.md): the full scenario suite, its gate and results, and the mutation review.
- [`docs/phase2-build-plan.md`](docs/phase2-build-plan.md): the original architecture and data model, partly superseded by the above.

## Sample conversations

Five real runs of the agent against the real model, with scripted applicants and invented names, printed as stored and not edited. They were regenerated when one-round turns became the default: the question after each answer is now a fixed line, and the short reaction in front of some of them ("Dos años, bien.") is the model's.

### 1. Spanish, qualified

Madrid, full-time, two years on Glovo. The opening, the questions, the read-back and the close are fixed text; the short reaction before some questions is the model's. Outcome: `qualified`.

**Agent:** Hola, soy el asistente automático de Grupo Sazón. Guardaré tus respuestas para evaluar tu solicitud de repartidor. ¿Seguimos?

**Applicant:** sí

**Agent:** Perfecto, empecemos. ¿Tienes carnet de conducir?

**Applicant:** sí, tengo carnet

**Agent:** Bien, tienes carnet. ¿En qué ciudad vives?

**Applicant:** vivo en Madrid

**Agent:** ¿Qué disponibilidad tienes: tiempo completo, medio tiempo o fines de semana?

**Applicant:** tiempo completo

**Agent:** A tiempo completo. ¿Y qué horario prefieres: mañana, tarde, noche o flexible?

**Applicant:** por las mañanas

**Agent:** ¿Cuántos años de experiencia tienes repartiendo? Si ninguno, dime 0.

**Applicant:** tengo 2 años

**Agent:** Dos años, bien. ¿En qué plataforma repartías? Por ejemplo Glovo o Uber Eats.

**Applicant:** con Glovo

**Agent:** ¿Cuándo podrías empezar?

**Applicant:** puedo empezar el lunes que viene

**Agent:** El lunes, bien. Por último, ¿cuál es tu nombre completo?

**Applicant:** me llamo Lucía Navarro

**Agent:** Repasemos lo que me dijiste: carnet de conducir: sí; ciudad: Madrid; disponibilidad: tiempo completo; horario: mañana; experiencia: 2 años en Glovo; empiezas: 30 de noviembre de 2026 (dijiste: el lunes que viene); nombre: Lucía Navarro. ¿Está todo correcto?

**Applicant:** sí, todo correcto

**Agent:** Listo, Lucía Navarro. Un reclutador te contactará para los siguientes pasos. ¡Gracias!

### 2. English, disqualified

The applicant has no licence. The code makes the decision, and the close is a fixed English line. Outcome: `disqualified` (`no_licence`).

**Agent:** Hi, I'm Grupo Sazón's automated assistant. I'll save your answers to assess your delivery driver application. Shall we continue?

**Applicant:** yes

**Agent:** Great, let's start. Do you have a driver's licence?

**Applicant:** Hi! No, I don't have a driver's licence yet

**Agent:** Thanks for your interest. Without a licence we can't continue for now, but you're welcome to apply again once you have one.

### 3. Spanish and English mixed, sent to a person

A licence that is still in process is not a no. The code sends the conversation to a recruiter and never disqualifies on it. Outcome: `needs_review` (`licence_in_process`).

**Agent:** Hola, soy el asistente automático de Grupo Sazón. Guardaré tus respuestas para evaluar tu solicitud de repartidor. ¿Seguimos?

**Applicant:** sí, claro

**Agent:** Perfecto, empecemos. ¿Tienes licencia de manejar?

**Applicant:** Tengo moto, pero no tengo carnet de coche, I'm still getting it

**Agent:** Gracias. Una persona del equipo revisará tu caso y te contactará.

### 4. A correction at the read-back

The applicant gave "Diego", the agent confirmed it was a full name, and at the read-back they corrected it. The agent says only what changed and asks about the rest, instead of reading everything back again. Outcome: `qualified`.

**Agent:** Hi, I'm Grupo Sazón's automated assistant. I'll save your answers to assess your delivery driver application. Shall we continue?

**Applicant:** yes

**Agent:** Great, let's start. Do you have a driver's licence?

**Applicant:** yes

**Agent:** Which city do you live in?

**Applicant:** I live in Madrid

**Agent:** Madrid, great. What's your availability: full-time, part-time or weekends?

**Applicant:** full time

**Agent:** And which schedule do you prefer: morning, afternoon, evening or flexible?

**Applicant:** evenings

**Agent:** Evenings, that helps. How many years of delivery experience do you have? If none, say 0.

**Applicant:** about 2 years

**Agent:** Which platform did you deliver for? For example Glovo or Uber Eats.

**Applicant:** Uber Eats

**Agent:** Uber Eats, good. When could you start?

**Applicant:** next Monday

**Agent:** Last one: what's your full name?

**Applicant:** Diego

**Agent:** Just to confirm, is Diego your full name?

**Applicant:** yes

**Agent:** Let's recap what you told me: driver's licence: yes; city: Madrid; availability: full-time; schedule: evening; experience: 2 years at Uber Eats; start: 30 November 2026 (you said: next Monday); name: Diego. Is everything correct?

**Applicant:** Actually, my full name is Diego Martinez.

**Agent:** Okay, so your full name is Diego Martinez. Is everything else correct?

**Applicant:** yes, that's right

**Agent:** All set, Diego Martinez. A recruiter will contact you about the next steps. Thank you!

### 5. A spoken call

The same screening as a call in the browser, in English. The caller is a script speaking with a Mac voice into a real LiveKit room, and the agent hears and speaks through Deepgram; what is shown is the stored transcript, which the page shows too. On the call the read-back is spoken as sentences ("Let me check I've got everything right. You have a driver's licence and you live in Madrid ..."), not as the written list shown here. Reply waits, from the end of the caller's sentence to the first word of the answer: median 2.6 s, slowest 4.1 s. The assistant hung up by itself and the room closed. Outcome: `qualified`.

**Agent:** Hi, I'm Grupo Sazón's automated assistant. I'll save your answers to assess your delivery driver application. Shall we continue?

**Caller:** Yes. Go ahead.

**Agent:** Great, let's start. Do you have a driver's licence?

**Caller:** Yes. I do.

**Agent:** Which city do you live in?

**Caller:** I live in Madrid.

**Agent:** Madrid, sounds good. What's your availability: full-time, part-time or weekends?

**Caller:** Full time.

**Agent:** And which schedule do you prefer: morning, afternoon, evening or flexible?

**Caller:** Evenings.

**Agent:** Evenings, that helps. How many years of delivery experience do you have? If none, say 0.

**Caller:** About two years.

**Agent:** Which platform did you deliver for? For example Glovo or Uber Eats.

**Caller:** Uber Eats.

**Agent:** Uber Eats, good. When could you start?

**Caller:** On the seventh of December,

**Agent:** Last one: what's your full name?

**Caller:** My name is Priya Nair.

**Agent:** Let's recap what you told me: driver's licence: yes; city: Madrid; availability: full-time; schedule: evening; experience: 2 years at Uber Eats; start: 7 December 2026 (you said: On the seventh of December); name: Priya Nair. Is everything correct?

**Caller:** Yes. That's all correct.

**Agent:** All set, Priya Nair. A recruiter will contact you about the next steps. Thank you!
