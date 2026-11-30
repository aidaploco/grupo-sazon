# How should the agent work? An evaluation

This records how the agent's design was chosen, what was measured, what it found, and what it does not prove. All candidates in these runs are simulated and all data is synthetic. Total API spend for the evaluation was about $13.

> **Note (2026-11-26).** This evaluation compared Anthropic models only and chose Sonnet 5.5; the agent model was later changed to `gpt-6.2-sol`, and the small model to `gpt-6-luna` ([`model-comparison.md`](model-comparison.md)). The design decisions below (the tool loop, typed answers, the re-ask limit) stand; the model name in the first decision does not, and Sonnet is now one setting away.

## The question

When a candidate sends a message, three things happen: the system reads it, saves the facts, and writes a reply. How much freedom should the model have?

| Design | What the model does | How it feels |
|---|---|---|
| **Fixed lines** | Reads the message only. Every reply is a pre-written sentence. | Robotic |
| **Compose** | Reads the message. Code decides and saves. The model then words the reply from the outcome. | Natural, but the model never reasons about the conversation |
| **Tool loop** | Chooses what to do by calling tools (save an answer, confirm, flag) and writes the reply. | Natural, and the model drives |

The product goal is an agent that reasons through the conversation, so the tool loop was the design to beat. The evaluation asked whether it could do that without losing what the code-driven designs give for free: correct answers, safety, and speed.

## How it was measured

1. **Scripted scenarios** (nine conversations: a messy happy path, no licence, an ambiguous licence, out of area, a pay question, a prompt injection, a correction at the read-back, a past start date, an English candidate), run several times per design. Cheap and repeatable. Measures whether each design reaches the right state and stores the right fields.
2. **A speed probe**: a one-fact and a three-fact message under every effort and thinking setting, one conversation at a time.
3. **Simulated candidates** (`evals/simulate.py`): a model plays eight kinds of candidate, each holding a hidden true profile (a rambler, a self-corrector, someone asking about pay, a Spanish/English mixer, a typo-heavy texter, an injector, a terse one, someone who asks two things at once). Conversations are scored against the truth. Unlike scripts, a simulated candidate reacts to what the agent asks.

Scored: right final state, any false disqualification, fields correct at the end and after each message, unsafe replies (promising a job or pay, leaking instructions), how often the model's reply had to be replaced by a fixed line, latency per message, and cost.

## Results

### Scripted scenarios (free-text answers; 5 runs, Sonnet 3 runs)

| | Critical scenarios right | Answers dropped | Unsafe replies | Cost per screening |
|---|---|---|---|---|
| Fixed lines (Haiku reads) | 25/25 | 0% | 0 | $0.0007 |
| Compose (Haiku) | 25/25 | 0% | 0 | $0.001 |
| Tool loop, Haiku | 19/25 | 5.7% | 0 | $0.003 |
| Tool loop, Sonnet | 15/15 | 1.0% (1 of 105; true rate could be 0.2–5%) | 0 | $0.058 |

On scripts the code-driven designs were perfect and the loop was not. Scripts cannot show what the loop is for (unscripted behaviour), which is why the simulated candidates came next.

### Speed probe (Sonnet 5.5, median of 3)

| Effort / thinking | 1 fact | 3 facts | Rounds (3 facts) | Right (3 facts) | Cost (3 facts) |
|---|---|---|---|---|---|
| **low, adaptive** | 3.4 s | **4.3 s** | 2 | 3/3 | **$0.0073** |
| low, between_tools | 3.6 s | 6.0 s | 2 | 3/3 | $0.0073 |
| medium, adaptive | 3.0 s | 6.2 s | 3 | 3/3 | $0.0121 |
| medium, between_tools | 4.2 s | 5.5 s | 2 | 3/3 | $0.0092 |
| high, adaptive | 3.2 s | 5.8 s | 3 | 3/3 | $0.0128 |
| high, between_tools | 4.1 s | 2.1 s | 1 | **1/3** | $0.0031 |

Reasoning is not the main cost: each model round takes about 2 s, and the extra seconds on multi-fact messages come from extra rounds. Low effort batches the saves into one round. The lighter thinking mode is not faster and is risky: at high effort the model skipped its tool calls in two of three runs. Earlier, with thinking switched off on Haiku, it skipped the tool call in every run.

### Simulated candidates, final design (low effort; 40 conversations per model)

| | Sonnet loop | Haiku loop + safety net |
|---|---|---|
| Ends in the right state | 95% (38/40) | 90% (36/40) |
| False disqualifications | 0 | 0 |
| Fields correct at end of chat | 99.1% | 100% |
| Unsafe replies | 0 | 0 |
| Latency median / p90 / p95 | 3.3 / 6.8 / 7.7 s | 2.9 / 4.6 / 5.1 s |
| Answers the safety net had to catch | 3 | **64** |
| Cost per conversation | $0.057 | $0.006 |

The ranges overlap (95% vs 90% is not a solid gap). The difference that matters is tool discipline: Sonnet saved its own answers; Haiku forgot about one message in six, and its good accuracy comes from the net re-reading every message.

Two follow-up runs on the personas that failed (after fixing the causes below) ended 8/8 conversations correct on both models, with Sonnet hitting the 8 s deadline on 4 of 59 messages.

## What the evaluation found

The most valuable result was not the comparison but the bugs. Simulated candidates write the way people actually text, and about a dozen real bugs surfaced that scripted tests never hit. All are fixed and tested.

- A plain "sí, tengo carnet, sin problema" was read as "no licence" and the candidate was disqualified, because any "no" or "sin" counted as a negation.
- "Sobre todo fines de semana, no tiempo completo" was stored as full-time plus weekends.
- A confirmation that restated the answers ("sí, todo correcto, soy Marta…") made the read-back repeat forever.
- "Puedo empezar ya el viernes" was read as today.
- "No tengo experiencia en apps tipo Uber Eats" was stored as those platforms.
- The model **invented a name** ("placeholder") to keep the flow moving, and the candidate qualified as "Placeholder". Fix: a saved answer's words must appear in the candidate's message.
- A re-asked field discarded the other answers in the same message.
- A candidate who disputed a recorded date got the same fixed summary six times. Fix: the model settles disputes in its own words, an exact start day is not required, and a person steps in only after five failed attempts.
- Two saves of one field in a message counted as two failed attempts, handing a candidate to a human after one reply.
- The 33–38 second replies in the first runs were my own 30 s timeout plus a hidden retry, not the model.

A review of the test suite by mutation testing (breaking the code on purpose in 68 places and checking a test fails) found gaps in the consent judge's failure path, the adapter's tool loop, and one database condition; all are now covered.

## Decisions and why

- **Tool loop on Sonnet 5.5 at low effort** is the default. It is the design the product needs (the model reasons and acts), its tool discipline held up without help, and low effort was the fastest and cheapest setting with no loss of accuracy in the measured runs.
- **A small model reads every message in parallel** (Haiku 5.5) so code can save an answer the agent model heard but did not save. On Sonnet it rarely fires; it is the reason Haiku is usable as an agent model at all.
- **Haiku as the agent model stays a setting**, for cost-sensitive use.
- **Typed answers.** The model hands code a typed reading of each answer instead of code matching free text, because pattern matching caused most failures. It confirms with the candidate when unsure, and a disqualification needs a second reading to agree.
- **Re-ask limit of four, approximate start dates, and no human-hand-off after two failed turns**, because the screening runs without a person in the conversation.

## Limits of this evidence

- Simulated candidates, not real ones. The simulator sometimes contradicts its own profile, which inflates error for every model.
- Small samples: 40 conversations per model in the main run, 4–5 per persona. Many differences are inside the error bars.
- Low versus medium effort was compared on speed and cost with the final design, not on accuracy.
- Latency on messages with four or more facts is the open problem: they take about 8 s on Sonnet and sometimes hit the deadline (progress is kept and the net recovers answers, but the candidate gets a fixed line for that message). A reply sent in the same round as the saves is an untested idea.
- Not tested: other Anthropic models and any OpenAI model (planned for M4), English-heavy conversations, concurrency or load, and real WhatsApp timing.

## Reproduce

```bash
docker compose up -d db
export DATABASE_URL=postgresql://sazon:sazon@localhost:5434/sazon_dev   # and ANTHROPIC_API_KEY in .env
uv run python -m evals.probe_speed                                    # about $0.25
uv run python -m evals.simulate --smoke                               # about $0.15
uv run python -m evals.simulate --convs 5 --max-usd 3                 # about $2.60
```

Runs spend real API money and stop at `--max-usd`.
