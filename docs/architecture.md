# How it works, in detail

The short version, with diagrams, is in the [README](../README.md#how-it-works). This is the detail.

The agent is a **bounded tool loop**: the model reasons about each message and acts through three tools, and code is the rulebook it cannot override.

- **The model** works out what the applicant meant, says how sure it is, asks them to confirm when it is not, settles disputes, flags odd conversations, and words its replies.
- **Code** validates every value, makes every state change and every disqualification, fixes the messages that matter (the opening, the read-back, the closes), and stores everything in Postgres in one transaction per turn. On a plain accepted answer it also writes the next question: the model saves the answer with a short reaction and code attaches the fixed question (one-round turns, [`one-round.md`](one-round.md)). A spoken call runs the same turn behind LiveKit and Deepgram ([`voice.md`](voice.md)).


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

