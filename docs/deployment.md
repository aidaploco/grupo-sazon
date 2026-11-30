# Deployment, monitoring and scale: design

**Status: a design, built on what exists.** What exists today is a Docker image, a compose file for one machine, a liveness check, CI, and migrations that run at start. Everything else here (hosting, alerts, backups, scaling) is a recommendation. Figures marked *measured* come from this project's simulated-applicant runs, not from real traffic. Section 7 lists the gaps found while writing this, which are fixes to make before production, not claims of what works.

## 1. What exists today

- **Three images.** The Python image runs both the API (`python -m sazon_screening.web`) and the sweeper (`python -m sazon_screening.worker`); the Next.js app is its own image; and the same code is built a third time with the `voice` extra (LiveKit Agents and Deepgram) to run the voice worker (`python -m sazon_screening.voice`). All run as a non-root user. The voice worker runs the same agent turn as the API, so it holds the model keys as well as the speech keys, and it talks to the same database. `docker compose up` starts it with the rest; without its four keys it says what is missing and exits cleanly.
- **Configuration is environment variables** (`settings.py`); a missing required value stops startup. Secrets are never built into an image.
- **The sweeper holds no model keys.** It stalls, nudges and abandons from the database alone, and runs the retention job. It claims work with `FOR UPDATE SKIP LOCKED`, so running two is safe.
- **Migrations run at start** under a Postgres advisory lock, so two processes starting together apply each one once. Every migration so far (001 to 008) is additive.
- **Health:** `GET /api/health` answers with a constant, so it proves the process is alive, not that the database is reachable. Every response carries an `x-request-id`.
- **CI** runs lint and types, tests with coverage, a secret scan over the full history, the image build, the web build, and a smoke run of the real agent (five scripted applicants checked against invariants). One job fails the build if any of them failed. The larger scenario suite (15 scenarios, five runs each) is run by hand.

## 2. Target shape

```
              TLS + login (SSO) at the proxy
   applicants ─────────────┐        recruiters ─┐
                           ▼                    ▼
                    ┌──────────── web (Next.js) ────────────┐
                    │      /api proxy                        │
                    ▼                                        │
              api  (2+ replicas, stateless) ──► model vendors│
                    │                                        │
              worker (1 to 2)  ── sweeper, retention         │
              voice worker (1+) ── LiveKit, Deepgram, model  │
                    ▼
        managed Postgres (private network, backups, replica later)
```

- **Hosting.** Any container platform (a managed container service, or Kubernetes if the client already runs it) plus a managed Postgres. The choice follows what the client's IT already operates; nothing here depends on one cloud.
- **Environments.** Development (the compose file), staging and production, each with its own database and its own LiveKit project or `VOICE_AGENT_NAME`, or calls are split between the workers of different environments. The evaluations already refuse to run against the production database name.
- **Secrets** in the platform's secret store, injected as environment variables; the model keys only where a turn runs (the API and the voice worker), never on the sweeper or the web app, and the Deepgram key only on the voice worker. The compose file does this for the sweeper (database URL only) and the web app (the API address only); it still passes the whole `.env` to the API, which needs only the LiveKit keys among the speech keys (to mint call tokens), so a production setup should narrow it.
- **Login is required before any exposure.** The recruiter pages and the erase and action endpoints have none today, which is why the API and web ports are bound to localhost. In production: single sign-on in front of the recruiter routes, with the person recorded in the audit rows (today the actor is just "recruiter"). The candidate chat stays public, with a per-address rate limit that does not exist yet.

## 3. Releasing

1. CI builds the images, tagged with the commit.
2. The new API starts, applies migrations under the lock, and passes its health check before it takes traffic; old replicas drain.
3. **Additive migrations only**, because old and new code run side by side for a few minutes. A destructive change takes two releases.
4. **Rollback is the previous image, but today that is not safe**; see section 7. The records the store reads reject fields they do not know, so an older image fails on a newer column.
5. A change to the prompts or a model setting goes through the larger evaluation suite before it ships. CI's smoke run catches breakage, not a drop in quality.

## 4. What to watch

Most signals already exist in the data; what is missing is exporting them.

| Signal | Where it comes from | Alert when |
|---|---|---|
| Turn time, p50 and p95 | `stats.seconds` in each stored trace | p95 above 6 s for 10 minutes (measured with the two-round turn: median 3.3 s, p95 4.6 s; one-round turns, now the default, measured 1.7 s and 4.1 s in one comparison, see `architecture.md`) |
| Messages that hit the 8 s deadline | the trace's reply source | more than 2% in an hour |
| Model replies replaced by a fixed line | the trace's reply source | a sudden rise: prompt or vendor change |
| Vendor errors, the guard failing open | trace `guard.error`, adapter errors | any burst |
| Sweeper health | conversations whose silence deadline passed more than two sweep intervals ago, **counting only outside the 21:00 to 08:00 quiet hours** (nudges are held then, by design) | any such conversation |
| Retention job | its log line, "retention pass failed" | any occurrence |
| Cost per conversation | tokens per turn in the trace times the price | above twice the baseline |
| Outcome mix | the analytics strip's queries | completion rate or out-of-area share moves sharply |
| Readiness | a health check that also queries the database (to be added) | failing for a minute |

Today only the worker configures logging, and the API's own log lines do not carry the request id (it is only on the response header). The production step: structured logs from both, with the request id on every line, shipped to the platform's log store; metrics from the trace stats; a dashboard that is the analytics strip plus the table above. Message text must stay out of logs and metrics; today's log lines carry ids and counts.

## 5. Data protection in operation

- **Region and vendors.** In a text chat, by default one vendor, OpenAI, receives the applicant's words (the agent and the small model both run there); Anthropic receives them only if configured as either model. On a call, Deepgram also receives the audio and the text to be spoken (the worker opts out of Deepgram keeping it to improve its models), and LiveKit Cloud carries the audio (the worker turns session recording off, `record=False`). Their data-processing terms and retention apply; the phone number never goes to a model. Store in the EU for the Spanish applicants. Mexican applicants' data would then also sit in the EU, a cross-border transfer under Mexico's data-protection law that needs the client's legal advice; the alternative is a second regional deployment.
- **Backups.** Daily, with point-in-time recovery, kept for a short, fixed period (for example 14 days). An erasure cannot reach a backup, so after any restore the erasures made since the backup must be replayed. **They cannot be read from the restored database**: it lacks the audit rows written after the backup, which are exactly the ones needed. The erased ids must also go to a log outside the database (an append-only object store or log stream, kept longer than the backups), written in the same step as the erasure. The restore procedure is then: restore, then erase every id in that external log.
- **Retention** runs hourly in the worker (180 days, ASSUMED; to be confirmed with the client's legal advisers).

## 6. Scaling to 10,000 applicants a week

**Load.** 10,000 a week is about 1,430 a day on average. A job-ad launch is the real shape: assume 80% arrive in six hours, which is 190 new conversations an hour. *Measured* from the stored traces of the simulated runs: about 7 turns per conversation (3,960 turns in 559 conversations, all models), and, over the latest 1,500 turns (266 conversations, the default models), 1.7 agent-model calls per turn and about 3,600 input and 90 output tokens per turn, so about 20,000 input and 500 output tokens per conversation; plus two small-model calls per message (the input guard and the safety-net read). The process design expects about 12 messages for a clean run, so both are shown: the simulated runs include many short and silent conversations.

| Per minute, average launch hour / 5x burst | 7 turns per conversation (measured) | 12 turns (a clean run) |
|---|---|---|
| Turns | 22 / 110 | 38 / 190 |
| Agent-model calls | 38 / 190 | 65 / 323 |
| Input tokens | 80,000 / 400,000 | 137,000 / 683,000 |
| Turns in flight, at a median 3.3 s | about 1 / 6 | about 2 / 10 |

These per-turn figures date from before one-round turns became the default (a plain accepted answer is now one model call and the median turn about half as long), so the table is an upper bound.

**Cost, an estimate.** The agent cost about $0.011 to $0.013 per conversation with prompt caching (measured with the two-round turn; one-round turns, now the default, were about a fifth cheaper, $0.0095 against $0.0116 in the one run that compared them, so these are upper bounds), so about $110 to $130 a week at 10,000, or about $190 to $220 if conversations run to 12 turns, plus small-model calls that cost a fraction of a cent per conversation (the guard measured at $0.00005 a message). Real applicants may write more, or less, than the simulated ones.

**What breaks first, in order.**

1. **The vendors' rate limits and tail latency, not our servers.** A turn is mostly waiting on a model, so one API process serves even the 12-turn burst; replicas are for availability. The input-token rate at a burst has to fit the account's tier, which needs checking with the vendor. Mitigations: raise the tier, and fail over between the two vendors (the adapters already support either as the agent), with the 8 s deadline and fixed lines as the floor.
2. **Abuse on a public chat.** Per-address and per-conversation rate limits, which do not exist yet.
3. **The open chat's polling.** Each open chat asks for new messages every 5 seconds, so 1,000 chats open at once is about 12,000 cheap reads a minute. Move to server-sent events when that matters.
4. **Postgres.** At this volume it sees tens of small transactions a minute. The recruiter list and the analytics queries read the primary; a read replica and an index on the start time come first if those get slow, long before writes do.
5. **Inbound bursts on a real messaging channel** (not built): the webhook only stores the message and returns, and a worker runs the turn, so a burst is a queue and not a timeout.

**Not measured.** Nothing has been load-tested. These figures are arithmetic on measured per-turn numbers, not a test of 10,000 applicants. The first step before launch is a load test against a staging stack with the model calls stubbed, then a small live pilot.

**Voice.** The figures above are for chat. A spoken call is a different cost and capacity shape; none of this is measured here, it is an estimate from the vendors' pages as they read when this was written (check them before relying on any number).

- **Cost per call.** Recognition about $0.0048 a minute (Deepgram's pay-as-you-go streaming rate, shown as promotional) plus about $0.0013 a minute for keyterm prompting, which is a separate add-on; speech about $0.030 per 1,000 characters of text spoken (a screening call speaks about 1,300); the model about a cent; WebRTC time a fraction of a cent. A six-minute call is about nine cents against about one cent for a chat, so roughly ten times. LiveKit also bills "agent session minutes" ($0.01 a minute) for agents deployed on LiveKit Cloud; the worker here is self-hosted, which that page does not price separately.
- **Capacity.** LiveKit's guidance for a self-hosted agent server is 4 cores and 8 GB for 10 to 25 concurrent calls, scaled out by adding servers (job dispatch is round-robin and a server stops taking jobs when its CPU passes a threshold, 0.7 by default). Deepgram's pay-as-you-go limits are 150 concurrent recognition streams and 45 concurrent speech streams per project; higher limits are by contract.
- **At 10,000 a week.** If one applicant in ten chose a call, a launch hour of about 190 starts is about 19 calls an hour and roughly two at once: one worker and far under the vendors' limits. The app's own cap is the binding one: `VOICE_DAILY_CAP` (50 calls a day by default, counted across all callers in a UTC day) would refuse most of the roughly 140 calls a day that mix implies, so it would have to be raised, and it is the knob that bounds voice spend. The risk with voice is quality (recognition misses words on a loaded machine; a call cannot change language), not capacity.
- **What is kept.** LiveKit Cloud records audio, transcripts, traces and logs for a session when the project allows it and keeps them 30 days by default; the worker turns that off per session (`record=False`).

## 7. Gaps found while writing this (to fix before production)

- **Rollback is unsafe.** The record types (`ConversationRecord`, `FieldValue`) reject fields they do not know, and the store reads whole rows. A newer column on `conversations`, or the newer `edited_by` key on an answer (migration 007), makes an older image fail on those rows. Fix: let the read-side records ignore unknown fields, keep writes strict, and test an old image against a newer database.
- ~~The database port is open.~~ Fixed: it is bound to `127.0.0.1` like the other two ports. (In a deployed environment the database should still not be reachable from outside its network, with a real password.)
- **`/api/health` is liveness only.** Add a readiness check that queries the database.
- **API logs carry no request id**, and only the worker configures logging.
- **No rate limits** on the public chat.
- **No authentication** on the recruiter side or any action or erasure.
- **No external erasure log**, which backup restores need (section 5).
- **The voice worker has no restart policy, health check or alert.** It was found down after a stack restart. Worth watching: that a worker is registered with LiveKit, its load against the 0.7 threshold at which it stops taking calls, "error initializing process" in its log, and a call that no agent joins.
- **Stopping the voice worker drains it** (up to an hour by default), so the platform's stop grace period must outlast the longest call (`VOICE_MAX_CALL_S`, 600 s) or a deploy cuts a call off.
- **CI builds only the API image**, not the voice image that `docker compose up` now builds.
