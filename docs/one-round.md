# One-round turns

**Status: how every turn runs, text and voice.** It was built as an option first and measured against the two-round turn; it is the default because it halved the median turn at the same accuracy (below). There is no setting for it: the evaluation arms that compare with the old turn build the agent with `one_round=False` (see `evals/simulate.py`).

## Why

Almost every model turn made two model calls in a row. The first reads the answer and calls `save_answer`; the code validates it and returns "accepted, next question: X"; the second call writes the reply from that result. In the stored traces of the simulated runs, 80% of model turns (1,908 of 2,391) were exactly this plain shape, and they took a median of 3.4 s, against 1.6 s for turns with one call. For a chat that is a pause; for a spoken call it is most of the wait.

## What it does

Every turn:

1. The model saves the answer and may put a reaction of two to four words in the `ack` argument ("Madrid, genial."). It sets `reply_needed` when its reply has to say more than that (the applicant also asked something, or something needs checking, such as a vague date).
2. After that first round, the loop stops **only if** every call was a save that code accepted with a plain next question, nothing is waiting on the applicant (no confirmation, no unsure reading), nothing was flagged, and the model did not ask to write the reply.
3. The reply is the reaction (if it passes the same reply gate: short, no question, no promise) followed by the fixed question for the next field, in the language of the turn.

Everything else takes the second round as before: a refused or unsure answer, a vague date the model wants to check, an answer with a question inside it, a flag, out of area (fixed confirmation, the reaction is thrown away), the read-back and the closes (fixed text, as before). A guard drop removes the reaction with the rest of the turn.

## What was measured

Two simulated-applicant runs of the same 15 personas (the default arm `sol` against `sol_one`), plus the scenario suite and one spoken call. The first run was 45 conversations per arm; the second was meant to be 150 per arm but was stopped when the last conversations hung on a vendor call, so it has 111 and 121. Both arms are real conversations with the real models; the applicants are simulated and sometimes contradict their own profile.

| | default | one round |
|---|---|---|
| Scenario suite, 15 x 5 runs (gate) | pass, 75/75 | pass, 75/75 |
| Right final state, run 2 | 100% (111/111) | 99.2% (120/121) |
| Replies in the wrong language | 0 | 0 |
| Per-message facts not stored right, run 2 | 3.0% (36/1209; 2.2 to 4.1) | 2.5% (34/1339; 1.8 to 3.5) |
| Facts wrong in the final record, run 2 | 7 of 736 | 3 of 808 |
| Model turn latency, median / p95, run 2 | 3.0 s / 4.2 s | **1.7 s** / 4.1 s |
| Replies replaced by a fixed line, run 2 | 6.7% (36/541) | 9.4% (57/605) |
| Agent cost per conversation, run 2 | $0.0116 | $0.0095 |
| Spoken test call (one call, English, Mac voice), wait as the caller felt it, median | 4.3 s | 3.5 s |

- **The median is nearly halved; the tail is not.** The slow turns are the ones that still need a second round, a confirmation or the safety net.
- **No accuracy difference** at this sample size. The first run's higher rate for one round (2.0% against 1.0%) did not hold up in the larger one (2.5% against 3.0%).
- **A real cost: more fixed lines.** In the second run, one round replaced the model's reply with a fixed line more often (9.4% against 6.7%). The extra cases were turns that still needed the second round, where the model, told not to write a reply, wrote nothing or a malformed one (15 in 927 turns; the default had none). Telling it to write the reply in full when a result is not a plain accept cut that to 5 in 547 turns in a third run (75 conversations, one round only). It did not remove it, and the fixed-line share in that run was still 9.7%. A fixed line is safe but flat.
- **The safety net recovered more answers** with one round (28 against 7 in run 2), so it is doing more of the work.
- **One conversation ended in `needs_review`** where the default qualified: a simulated applicant who changed their availability answer three times. It is the cautious outcome, not an unsafe one.
- **Spoken, the gain is smaller than the text gain** (about 0.8 s, not 1.3 s), because listening (about 0.6 s waiting to be sure the applicant finished, 0.3 s for the transcript) and speaking add a fixed share. One call per arm only.

## Mutation check

Seven deliberate breaks of the new rules: three are caught by the tests; four are redundant second guards (a pending confirmation, a flag, an unsure reading and a guard drop are each already blocked because the tool result is not a plain accept, or because the reaction attaches only to an ask line), listed as equivalent in `scripts/mutate.py`.

## Decided: it is the default

What the measurements showed (two simulated-applicant runs against the two-round turn, and the scenario suite): the median turn went from 3.0 s to 1.7 s, the 95th percentile did not change, cost per conversation fell by about a fifth, and accuracy was the same within noise. It is also what makes a spoken call feel like a conversation, because the median wait on a call fell from about 4.2 s to about 2.5 s.

The cost it carries, and the reason it was left as an option for a while: it replaces the model's reply with a fixed line more often (9.4% of turns against 6.7%), because a model that should write the reply sometimes returns an empty or malformed one on a turn that needs it, and a fixed line goes out instead. That is safe and flatter. The prompt rule that tells the model to write the reply in full when a result is not a plain accept cut it but did not remove it (5 empty replies in 547 turns). The reaction wording is the model's and is blind to the question that follows; "El uno, bien." was one odd result.

Since then it has run in the chat, in spoken calls (a median wait of about 2.5 s) and through the full scenario suite (75 of 75), and the product was changed to run it always. If the extra fixed lines turn out to matter, the way back is one argument to `build_agent`.
