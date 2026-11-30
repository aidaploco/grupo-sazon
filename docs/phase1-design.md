# Grupo Sazón — Driver Screening Agent: Phase 1 Process Design

Aida Ploco · values marked ASSUMED are mine, not the client's

> **Status: designed first, then built; this is the design as built.** Where the build changed the first draft the text says so (the stall time, the re-ask limit, out-of-area applicants no longer waitlisted). Two things were promised and not built: the optional phone field on the web start page (so no phone validation and no country-code time zone there: quiet hours follow the Spain or Mexico market) and pre-filling a reapplication from kept data. The agent is a tool loop, not the fixed flow this document first assumed ([`tool-loop-evaluation.md`](tool-loop-evaluation.md)); the rules below hold either way. What was built, and when, is in [`PLAN.md`](../PLAN.md).

## 1. Goals & principles

The agent screens every applicant by chat and hands recruiters only candidates worth a call, each with a structured summary.

- **The model talks and extracts; code decides.** The LLM proposes structured field updates. Deterministic code validates them, picks the next stage and makes every disqualification. Licence = No disqualifies in code, never by model judgement.
- **Explicit state machine.** A transition table defines the legal moves; anything else is rejected. Every change appends a history row that is never edited.
- **Channel-agnostic flow.** Text-first (WhatsApp-style); the same stages and rules also run as a call in the browser ([`voice.md`](voice.md)).
- **Never guess, never promise.** No unvalidated value is stored; no job, pay or hiring outcome is promised.

## 2. Conversation stages & branching

One question per message. Fields volunteered early are accepted and not re-asked.

1. **Opening** — greet, say it is an automated assistant for Grupo Sazón, one-line privacy notice, ask to continue. Declined → close politely, `abandoned (consent_declined)`, no answers stored.
2. **Driver's licence** — first, because it is the cheapest disqualifier. No → `disqualified`. "In process" or foreign → `needs_review`. Vehicle unclear → one clarifying question, `needs_review` only if still unclear.
3. **City/zone** — a clearly named city outside the service areas, confirmed once → close at once as `disqualified (out_of_area)`; no name is asked and no waitlist is kept (changed after the first design, which asked for a name for a waitlist).
4. **Availability**
5. **Preferred schedule**
6. **Experience** — years, then platform; "none" skips the platform question and is valid.
7. **Start date**
8. **Name** — captured whenever volunteered, asked here if still missing. It comes late so rejected candidates share as little as possible.
9. **Read-back** — all fields in one message. A correction loops to that field, then back here.
10. **Close** — outcome-specific message; summary to the recruiter.

| From | To | Trigger |
|---|---|---|
| new | in_progress | opening sent |
| in_progress | qualified | all fields valid and confirmed |
| in_progress | disqualified | licence = No, or out of area |
| in_progress | needs_review | ambiguous licence, or any field unvalidated |
| in_progress | stalled | 10 min without a reply |
| stalled | in_progress | any reply |
| stalled | abandoned | 72h of silence |
| in_progress | abandoned | consent declined |

Terminal states (`qualified`, `disqualified`, `needs_review`, `abandoned`) have no outgoing transitions. Reapplying or resuming after abandonment opens a new conversation (not pre-filled from kept data; see the status note).

## 3. Data fields & validation

All rules run in code. A partial answer is not a decline: confirm what was given, ask for the rest.

| Field | Rule |
|---|---|
| Full name (required) | ≥2 characters with letters; not a greeting or "yes/no" |
| Driver's licence | yes / no / ambiguous, with ES/EN synonyms (carnet, licencia, permiso de conducir). "Tengo moto pero no carnet" → ambiguous, ask once which vehicle |
| City/zone | Matched against the service-area config, accent- and case-insensitive; fuzzy matches are confirmed ("¿Madrid, España?"); a city of the other market (Guadalajara in a Spain chat) is confirmed with its country |
| Availability | full-time / part-time / weekends (a list: "part-time and weekends" is a real answer) |
| Preferred schedule | morning / afternoon / evening / flexible |
| Experience | Years 0–40, parsed from digits or words; 0 is valid. Platform from a known list (Glovo, Uber Eats…) or free-text "other" |
| Start date | Parsed from ES/EN relative phrases ("el lunes", "next week"); not in the past; more than 60 days out is valid but noted for the recruiter |
| Phone | Taken from the channel, validated as E.164; never typed by the model. Not built for the web chat, which takes no phone |

**Re-asks:** at most 4 per field (raised from 2: the screening runs without a person in the conversation, so the agent gets more chances to settle an unclear answer itself), each rephrased with an example; an unclear licence gets 2 clarifying questions, and availability gets 2 (an answer like "just a one-time gig" fits no option, so asking again does not help: the agent says once what the positions are, then the recruiter gets their words and the chat moves on). After that, an unreadable licence or city answer hands off immediately; other fields are marked `needs_review` and the flow continues, ending in `needs_review`, not `qualified`.

**Service areas (ASSUMED placeholder):** Spain — Madrid, Barcelona, Valencia, Sevilla, Málaga. Mexico — CDMX, Guadalajara, Monterrey, Puebla.

## 4. Agent personality

A helpful hiring assistant, not a bot reading a form: friendly, brisk, respectful, a little warm. First-name basis, *tú* in neutral Spanish, no slang or regional jokes. At most one emoji, and only if the candidate uses them. It says it is automated and never pretends to be human. No pay, benefits or legal advice: it answers from a small FAQ or says a recruiter will confirm, logs the question, and returns to the pending field. Persona changes tone only, never permissions.

## 5. Tone & length for messaging

- 1–2 short sentences, about 220 characters at most; one question per message.
- Acknowledge the last answer in a few words, then ask.
- Plain words, no corporate phrases, no lists, markdown or headers. Numbers and dates written the way people text.
- About 12 agent turns for a clean run. The read-back is the only longer message.

## 6. Edge cases

| Case | Handling |
|---|---|
| **Candidate stops responding** | `stalled` after 10 min (shortened from 30: a stalled conversation costs nothing and only starts the nudge clock). A scheduled sweeper reads state (no in-memory timers): nudge at ~4h, again at ~24h, `abandoned` at ~72h, measured from the pending question; nudges do not reset the clock. Nothing sent 21:00–08:00 local time (zone from the city, else the market). Partial data is kept; a reply resumes at the first missing field. If the channel restricts free-form messages after 24h, nudges use pre-approved canonical lines. Timings are defaults to tune from data. |
| **Invalid or ambiguous answer** | See §3. Each failure has a typed outcome (`licence_no`, `not_in_service_area`, `ambiguous_availability`, `date_in_past`…) mapped to a fixed reply, a retryable flag and a next step. |
| **Language switch (ES ↔ EN)** | Detected per message; reply in the dominant language of the latest message, mid-sentence mixes included. Never ask "which language?". Fixed lines (opening, disqualification, out-of-area, qualified close, nudge, handoff, fallback) are written natively in both. A Spain/Mexico overlay adjusts vocabulary (carnet/licencia, móvil/celular) and cannot relax any rule. On a voice call the language is the one chosen on the page. |
| Corrects an earlier answer | Append a correction; the old value stays in history. At the read-back the agent confirms only what changed. |
| "Am I hired?" / pay | Can't say; a recruiter will confirm. Back to the pending field. |
| Off-topic, abuse, injection | One polite redirect; flagged for a human. Internal rules never echoed. |
| Duplicate messages | Deduplicated on the channel message id. |
| Protected attributes, minors | Never asks age, nationality, gender or family status; if volunteered, not a decision input. |
| Privacy (GDPR / LFPDPPP intent) | Consent notice, minimal collection, PII out of logs and traces, defined retention, deletion on request. |

## 7. Qualified vs disqualified paths

| Outcome | Candidate hears | System does |
|---|---|---|
| `qualified` | A recruiter will contact them about next steps | Recruiter queue with summary |
| `disqualified` — no licence | Polite and final; can reapply once they have a licence | Closed with reason |
| `disqualified` — out of area | Honest: no openings in their zone yet; they can apply again if that changes | Recorded as `out_of_area`, no name asked |
| `needs_review` | A person will follow up | Recruiter gets the summary, open point highlighted |
| `abandoned` (silence) | They can resume anytime | Partial data kept until retention expires; consent declined stores nothing |

A recruiter can advance or reject a finished conversation and correct an answer (with a reason, marked "edited by recruiter"). Either sits next to the agent's result, never over it, and the applicant is told nothing.

## 8. Assumptions & open questions

- Service-area list is a placeholder; I need the real one, ideally by zone.
- Does licence class matter (moto vs car), and does it vary by location?
- Minimum age and work-permit checks are assumed to stay with recruiters.
- Do recruiters want out-of-area candidates waitlisted? Today they are simply closed; a waitlist would be an opt-in offer.
