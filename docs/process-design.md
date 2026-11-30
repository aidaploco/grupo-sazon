# Grupo Sazón driver screening: process design

Aida Ploco. Values marked ASSUMED are mine, not the client's. The long form, with every rule, is `phase1-design.md`.

**Goal.** Screen every applicant by chat and hand recruiters only people worth a call, each with a structured summary. The same flow runs as a chat and as a call in the browser. The model talks and reads; **code decides** every validation, state change and disqualification. "No licence" disqualifies in code, never on the model's judgement.

## 1. Stages and branching

One question per message. Facts volunteered early are kept and not asked again.

1. **Opening.** Says it is an automated assistant, gives a one-line privacy notice and asks to continue. Declined, or unreadable twice: close politely, `abandoned (consent_declined)`, nothing kept.
2. **Driver's licence**, first because it is the cheapest disqualifier. No: `disqualified`. In process or foreign: `needs_review`. Vehicle unclear: ask once, `needs_review` if still unclear.
3. **City.** Matched to the service areas (ASSUMED: five in Spain, four in Mexico). A near match is confirmed; a clear city outside them, confirmed once, ends at once as `disqualified (out_of_area)`; no name is asked of someone we cannot offer anything.
4. **Availability**, 5. **preferred schedule**, 6. **experience** (years, then platform; "none" skips the platform), 7. **start date**, 8. **name**, asked last so rejected people share as little as possible, though it is taken whenever volunteered.
9. **Read-back** of every answer in one message. A correction goes back to that field, then to the read-back.
10. **Close**, worded for the outcome, and the summary for the recruiter.

| Outcome | When | Terminal |
|---|---|---|
| `qualified` | every field valid and confirmed | yes |
| `disqualified` | licence is no, or out of area | yes |
| `needs_review` | licence unclear, or any field the agent could not validate | yes |
| `stalled` | silent 10 minutes (may return) | no |
| `abandoned` | silent about 72 hours, or consent declined | yes |

A table of legal moves is the only way a state changes. Terminal states have no way out.

## 2. Fields and validation

All rules run in code; a partial answer is not a decline (confirm what was given, ask for the rest).

| Field | Rule |
|---|---|
| Full name | at least two characters with letters; not a greeting or "yes" |
| Driver's licence | yes, no or unclear, in Spanish and English wording; "tengo moto pero no carnet" is unclear, asked once |
| City | service-area list, accent and case blind; fuzzy matches confirmed; a city of the other market (Guadalajara in a Spain chat) is confirmed with its country |
| Availability | full-time, part-time, weekends (a list: "part-time and weekends" is real) |
| Schedule | morning, afternoon, evening, flexible |
| Experience | years 0 to 40 (0 is valid) and the platform, from a known list or "other" |
| Start date | a real date, not in the past; over 60 days out is accepted and noted |

At most four re-asks per field (two for availability, because "just a one-time gig" fits no option and asking again does not help), each reworded with an example. After that an unreadable licence or city goes to a recruiter at once; any other field is marked unvalidated and the flow continues, ending in `needs_review`, never `qualified`.

## 3. Personality

A helpful hiring assistant, not a form: friendly, brisk, respectful, a little warm. First names, informal "tú", no slang, at most one emoji and only if the applicant uses them. It says it is automated and never claims to be human. It promises no job, pay or outcome: it answers from a short FAQ or says a recruiter will confirm, then returns to the pending question.

## 4. Tone and length

This is messaging, not email: one or two short sentences (about 220 characters at most), one question per message, a few words acknowledging the last answer, plain words, no lists or markdown. About twelve agent messages for a clean run; the read-back is the only long one.

## 5. Edge cases

| Case | Handling |
|---|---|
| **Stops responding** | A sweeper reads the state (no in-memory timers). Stalled after 10 minutes, a nudge at about 4 h and 24 h, abandoned at about 72 h, all from the unanswered question; nothing is sent from 21:00 to 08:00 local time. Answers are kept and a reply resumes at the first missing field. Timings are defaults to tune from data. |
| **Invalid or ambiguous answer** | Each failure has a named outcome (`licence_no`, `date_in_past`, …) mapped to a fixed reply, a re-ask limit and a next step. |
| **Language switch (ES and EN)** | Detected on every message; the reply follows the latest message, mixes included, and it never asks "which language?". Fixed lines exist natively in both; a Spain/Mexico layer swaps vocabulary (carnet or licencia) without relaxing a rule. On a voice call the language is the one chosen on the page. |
| "Am I hired?", pay | Can't say; a recruiter will confirm. Back to the question. |
| Corrections, off-topic, abuse, injection | A correction is appended, the old value stays in history, and the agent confirms only what changed. Off-topic or hostile input gets one polite redirect and a flag for a human; internal rules are never repeated. |
| Age, nationality, gender | Never asked. If volunteered, never an input to a decision. |
| Privacy | Consent first, nothing stored before it, deletion on request and after a retention period (ASSUMED 180 days). |

## 6. After the conversation

| Outcome | The applicant hears | The system does |
|---|---|---|
| `qualified` | a recruiter will be in touch | recruiter queue, with the summary |
| `disqualified`, no licence | polite and final; they can reapply with a licence | closed with the reason |
| `disqualified`, out of area | honestly: no openings there yet, and they can apply again if that changes; no name was asked | recorded as `out_of_area` |
| `needs_review` | a person will follow up | the summary, with the open point highlighted |
| `abandoned` | they can come back any time | answers kept until retention; none if consent was declined |

A recruiter can advance or reject a finished conversation and correct an answer (with a reason, marked "edited by recruiter"). Either sits next to the agent's result, never over it, and the applicant is told nothing.

## 7. Open questions

The real service-area list, ideally by zone; whether licence class (moto or car) matters; whether age and work-permit checks stay with recruiters; whether the client wants a waitlist for out-of-area applicants (today they are closed, nothing extra collected; a waitlist would be an opt-in offer to leave a name).
