# One-round turns (`ONE_ROUND`, experimental)

**Status: built as an option, off by default.** The default behaviour, and the default tool schema, are unchanged.

## Why

Almost every model turn made two model calls in a row. The first reads the answer and calls `save_answer`; the code validates it and returns "accepted, next question: X"; the second call writes the reply from that result. In the stored traces of the simulated runs, 80% of model turns (1,908 of 2,391) were exactly this plain shape, and they took a median of 3.4 s, against 1.6 s for turns with one call. For a chat that is a pause; for a spoken call it is most of the wait.

## What it does

With `ONE_ROUND=true`:

1. The model saves the answer and may put a reaction of two to four words in the `ack` argument ("Madrid, genial."). It sets `reply_needed` when its reply has to say more than that (the applicant also asked something, or something needs checking, such as a vague date).
2. After that first round, the loop stops **only if** every call was a save that code accepted with a plain next question, nothing is waiting on the applicant (no confirmation, no unsure reading), nothing was flagged, and the model did not ask to write the reply.
3. The reply is the reaction (if it passes the same reply gate: short, no question, no promise) followed by the fixed question for the next field, in the language of the turn.

Everything else takes the second round as before: a refused or unsure answer, a vague date the model wants to check, an answer with a question inside it, a flag, out of area (fixed confirmation, the reaction is thrown away), the read-back and the closes (fixed text, as before). A guard drop removes the reaction with the rest of the turn.

## What was measured

| | default | one round |
|---|---|---|
| Scripted scenarios, 15 x 5 runs (gate) | pass, 75/75 | pass, 75/75 |
| Simulated applicants, 45 conversations each: right final state | 100% | 100% |
| Replies in the wrong language | 0 | 0 |
| Per-message facts not stored right | 1.0% (5/520) | 2.0% (11/540) |
| Facts wrong in the final record | 1 of 336 | 4 of 336 |
| Model turn latency, median / p95 | 3.0 s / 4.0 s | **1.6 s** / 3.9 s |
| Agent cost per conversation | $0.0127 | $0.0104 |
| Spoken test call (one, 10 turns, English, Mac voice), wait as the caller felt it, median | 4.3 s | **3.5 s** |

Read with care: the applicants are simulated and sometimes contradict their own profile; 45 conversations per arm is small; the accuracy intervals overlap (1.0% is 0.4 to 2.2%; 2.0% is 1.1 to 3.6%); the spoken figures are one call per arm.

- **The median halves, the tail does not.** p95 is unchanged because the slow turns are the ones that still need a second round, a confirmation or the safety net.
- **Possible accuracy cost.** The three extra wrong readings in the final record were availability answers with two parts ("part-time and weekends"). With two rounds, the model sometimes worded a clarifying question there; with one it does not. It may be noise, and it is the first thing to look at with a larger sample.
- **Spoken, the gain is smaller than the text gain** (about 0.8 s, not 1.8 s), because listening (about 0.6 s waiting to be sure the applicant finished, 0.3 s for the transcript) and speaking add a fixed share. The code-side turn is 1.7 to 2.4 s here, more than the 1.6 s in text, partly vendor variation on single calls.

## Mutation check

Seven deliberate breaks of the new rules: three are caught by the tests; four are redundant second guards (a pending confirmation, a flag, an unsure reading and a guard drop are each already blocked because the tool result is not a plain accept, or because the reaction attaches only to an ask line), listed as equivalent in `scripts/mutate.py`.

## Not decided

Whether to make it the default. What is missing: a larger sample for the accuracy question, and a spoken run with more than one call per arm. The reaction wording is the model's and is blind to the question that follows; "El uno, bien." was one odd result.
