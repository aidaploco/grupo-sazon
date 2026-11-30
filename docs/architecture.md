# How it works, in detail

The short version, with diagrams, is in the [README](../README.md#how-it-works). This is the detail.

The agent is a **bounded tool loop**: the model reasons about each message and acts through three tools, and code is the rulebook it cannot override.

- **The model** works out what the applicant meant, says how sure it is, asks them to confirm when it is not, settles disputes, flags odd conversations, and words its replies.
- **Code** validates every value, makes every state change and every disqualification, fixes the messages that matter (the opening, the read-back, the closes), and stores everything in Postgres in one transaction per turn. On a plain accepted answer it also writes the next question: the model saves the answer with a short reaction and code attaches the fixed question (one-round turns, [below](#one-round-turns)). A spoken call runs the same turn behind LiveKit and Deepgram ([`voice.md`](voice.md)).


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

## One-round turns

**Status: how every turn runs, text and voice.** It was built as an option first and measured against the two-round turn; it is the default because it halved the median turn at the same accuracy (below). There is no setting for it: the evaluation arms that compare with the old turn build the agent with `one_round=False` (see `evals/simulate.py`).

### Why

Almost every model turn made two model calls in a row. The first reads the answer and calls `save_answer`; the code validates it and returns "accepted, next question: X"; the second call writes the reply from that result. In the stored traces of the simulated runs, 80% of model turns (1,908 of 2,391) were exactly this plain shape, and they took a median of 3.4 s, against 1.6 s for turns with one call. For a chat that is a pause; for a spoken call it is most of the wait.

### What it does

Every turn:

1. The model saves the answer and may put a reaction of two to four words in the `ack` argument ("Madrid, genial."). It sets `reply_needed` when its reply has to say more than that (the applicant also asked something, or something needs checking, such as a vague date).
2. After that first round, the loop stops **only if** every call was a save that code accepted with a plain next question, nothing is waiting on the applicant (no confirmation, no unsure reading), nothing was flagged, and the model did not ask to write the reply.
3. The reply is the reaction (if it passes the same reply gate: short, no question, no promise) followed by the fixed question for the next field, in the language of the turn.

Everything else takes the second round as before: a refused or unsure answer, a vague date the model wants to check, an answer with a question inside it, a flag, out of area (fixed confirmation, the reaction is thrown away), the read-back and the closes (fixed text, as before). A guard drop removes the reaction with the rest of the turn.

### What was measured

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

### Mutation check

Seven deliberate breaks of the new rules: three are caught by the tests; four are redundant second guards (a pending confirmation, a flag, an unsure reading and a guard drop are each already blocked because the tool result is not a plain accept, or because the reaction attaches only to an ask line), listed as equivalent in `scripts/mutate.py`.

### Decided: it is the default

What the measurements showed (two simulated-applicant runs against the two-round turn, and the scenario suite): the median turn went from 3.0 s to 1.7 s, the 95th percentile did not change, cost per conversation fell by about a fifth, and accuracy was the same within noise. It is also what makes a spoken call feel like a conversation, because the median wait on a call fell from about 4.2 s to about 2.5 s.

The cost it carries, and the reason it was left as an option for a while: it replaces the model's reply with a fixed line more often (9.4% of turns against 6.7%), because a model that should write the reply sometimes returns an empty or malformed one on a turn that needs it, and a fixed line goes out instead. That is safe and flatter. The prompt rule that tells the model to write the reply in full when a result is not a plain accept cut it but did not remove it (5 empty replies in 547 turns). The reaction wording is the model's and is blind to the question that follows; "El uno, bien." was one odd result.

Since then it has run in the chat, in spoken calls (a median wait of about 2.5 s) and through the full scenario suite (75 of 75), and the product was changed to run it always. If the extra fixed lines turn out to matter, the way back is one argument to `build_agent`.
