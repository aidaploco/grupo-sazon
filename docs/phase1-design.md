# Grupo Sazón — Driver Screening Agent: Phase 1 Process Design

Aida Ploco · values marked ASSUMED are mine, not the client's

> **The design as built.** Not built: an optional phone field on the web start page (quiet hours follow the Spain or Mexico market instead) and pre-filling a reapplication. The agent is a tool loop, not the fixed flow first assumed ([`tool-loop-evaluation.md`](tool-loop-evaluation.md)). What was built, and when: [`PLAN.md`](../PLAN.md).

## 1. Goals and principles

Screen every applicant by chat (or a browser call, [`voice.md`](voice.md)) and hand recruiters only people worth a call, with a structured summary.

- **The model talks and reads; code decides.** Code validates every value, picks the next stage and makes every disqualification. "No licence" disqualifies in code, never on the model's judgement.
- **An explicit state machine.** A table of legal moves is the only way a state changes; every change is kept in a history that is never edited.
- **Never guess, never promise.** No unvalidated value is stored; no job, pay or hiring outcome is promised.

## 2. Stages and branching

One question per message; facts volunteered early are kept, not asked again.

1. **Opening.** Automated assistant, one-line privacy notice, asks to continue. Declined, or unreadable twice: close politely, `abandoned (consent_declined)`, nothing kept.
2. **Driver's licence**, first because it is the cheapest disqualifier. No: `disqualified`. In process or foreign: `needs_review`. Vehicle unclear: up to two clarifying questions, then `needs_review`.
3. **City**, matched to the service areas (ASSUMED: Madrid, Barcelona, Valencia, Sevilla, Málaga; CDMX, Guadalajara, Monterrey, Puebla). A near match is confirmed; a clear city outside them, confirmed once, ends at once as `disqualified (out_of_area)`, with no name asked.
4. **Availability**, 5. **schedule**, 6. **experience** (years, then platform; "none" skips the platform), 7. **start date**, 8. **name**, asked last so rejected people share as little as possible, though it is taken whenever volunteered.
9. **Read-back** of every answer in one message; a correction goes back to that field, then to the read-back.
10. **Close**, worded for the outcome, and the summary for the recruiter.

| From | To | When |
|---|---|---|
| in_progress | `qualified` | every field valid and confirmed |
| in_progress | `disqualified` | licence is no, or out of area |
| in_progress | `needs_review` | licence unclear, or a field that could not be validated |
| in_progress | stalled | 10 minutes without a reply |
| stalled | in_progress / `abandoned` | any reply / about 72 hours of silence |
| in_progress | `abandoned` | consent declined |

Terminal states (`qualified`, `disqualified`, `needs_review`, `abandoned`) have no way out; reapplying opens a new conversation.

## 3. Fields and validation

All rules run in code; a partial answer is not a decline (confirm what was given, ask for the rest).

| Field | Rule |
|---|---|
| Name | at least two characters with letters; not a greeting or "yes" |
| Licence | yes, no or unclear, in Spanish and English wording; "tengo moto pero no carnet" is unclear, asked up to twice |
| City | service-area list, accent and case blind; fuzzy matches confirmed; a city of the other market is confirmed with its country |
| Availability, schedule | full-time, part-time, weekends (a list: "part-time and weekends" is real); morning, afternoon, evening, flexible |
| Experience | years 0 to 40 (0 is valid), and the platform from a known list or "other" |
| Start date | a real date, not in the past; over 60 days out is accepted and noted |

At most four re-asks per field (two for availability: "just a one-time gig" fits no option), each reworded with an example. After that an unreadable licence or city goes to a recruiter at once; any other field is marked unvalidated and the flow goes on, ending in `needs_review`, never `qualified`.

## 4. Personality

A helpful hiring assistant, not a form: friendly, brisk, a little warm; first names, informal "tú", no slang, at most one emoji and only if the applicant uses one. It says it is automated and never claims to be human. Personality changes tone, never permissions.

## 5. Tone and length

One or two short sentences (about 220 characters at most), one question each, a few words acknowledging the last answer, plain words, no lists or markdown. About twelve agent messages for a clean run; the read-back is the only long one.

## 6. Edge cases

| Case | Handling |
|---|---|
| **Stops responding** | A sweeper reads the state (no in-memory timers): a nudge at about 4 h and 24 h, abandoned at about 72 h, all from the unanswered question; nothing is sent from 21:00 to 08:00 local time. Answers are kept; a reply resumes at the first missing field. |
| **Invalid answer** | Each failure has a named outcome (`licence_no`, `date_in_past`, …) with a fixed reply, a re-ask limit and a next step. |
| **Language (ES and EN)** | Detected on every message; the reply follows the latest, mixes included, and never asks "which language?". Fixed lines exist natively in both, with a Spain/Mexico vocabulary layer that never relaxes a rule. On a call the language is the one chosen on the page. |
| "Am I hired?", pay | No promise and no figure: a recruiter will confirm. Back to the question. |
| Corrections, off-topic, abuse, injection | A correction is appended, the old value stays in history, and only what changed is confirmed. Off-topic or hostile input gets one polite redirect and a flag; internal rules are never repeated. |
| Duplicates, protected traits | Messages are deduplicated on the channel's id. Age, nationality and gender are never asked, and never a decision input if volunteered. |
| Privacy | Consent first, nothing stored before it, deletion on request and after a retention period (ASSUMED 180 days). |

## 7. After the conversation

- **`qualified`:** a recruiter will be in touch; the conversation goes to the recruiter queue with its summary.
- **`disqualified`, no licence:** polite and final; they can reapply with a licence. Closed with the reason.
- **`disqualified`, out of area:** no openings there yet, they can apply again if that changes. Recorded as `out_of_area`.
- **`needs_review`:** a person will follow up; the summary highlights the open point.
- **`abandoned`:** they can come back any time; answers are kept until retention (none if consent was declined).

A recruiter can also advance or reject a finished conversation, or correct an answer (with a reason, marked "edited by recruiter"); either sits beside the agent's result, never over it.

## 8. Assumptions and open questions

The real service-area list, ideally by zone; whether licence class (moto or car) matters; whether age and work-permit checks stay with recruiters; whether the client wants a waitlist for out-of-area applicants (today they are closed).
