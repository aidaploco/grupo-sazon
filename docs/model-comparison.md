# Which model should run the conversation? A comparison

Status: **designed, not yet run.** This page was written, and committed, before the run, so the
decision rule could not bend to fit the result. The results section stays empty until the run.

## The question

`docs/tool-loop-evaluation.md` picked Claude Sonnet 5.5 at low effort. That was a choice among
Anthropic models only. This run asks whether a model from another vendor would do the job better,
on the same agent, the same prompts and the same simulated applicants. The README needs an honest
answer to "why this model?", and "we never tried another vendor" is not one.

## What changes, and what does not

Only the model that **runs the conversation** changes between arms. Held fixed in every arm:

- the prompts, the tools and the code around the loop;
- the small model (Claude Haiku 5.5) that judges consent, reads every message as a safety net, and
  screens for injection and abuse;
- the 8-second deadline, the reply gate and the input guard;
- the simulated applicants, their hidden profiles and the clock (24 Nov 2026).

| Arm | Vendor, model, reasoning | Price per 1M tokens (in / out) | Why it is here |
|---|---|---|---|
| `sonnet` | Anthropic `claude-sonnet-5-5`, low | $2 / $10 | the current default |
| `sol` | OpenAI `gpt-6.2-sol`, low | $2 / $10 | the price-matched OpenAI model. It rejects reasoning `none`, so `low` is as light as it runs |
| `haiku` | Anthropic `claude-haiku-5-5`, low | $0.10 / $0.50 | the cheap Anthropic option |
| `luna` | OpenAI `gpt-6-luna`, none | $0.10 / $0.50 | the cheap OpenAI option, with reasoning switched off for latency |

`gpt-6.1-terra` ($1 / $5, reasoning can be off) is wired in but not run, to keep the cost down. Model
ids, prices and reasoning rules are from OpenAI's models pages on 2026-11-25. A live probe confirmed
that its Responses API takes function tools and a strict JSON-schema final answer in one request.

## The run

- 12 simulated applicants (8 Spanish or mixed, 4 English), 4 conversations each: 3 that should
  qualify and 1 that should end in a disqualification (no licence or out of area, alternating). That
  is **48 conversations per arm, 192 in all**.
- Arms are interleaved in a random order, so drift in API speed during the run hits every arm alike.
- Run once. If something breaks the run (not the result), it is fixed and re-run in full, and the
  page says so.

**Budget.** About $7 expected (the two $2/$10 arms at about $2.90 each, the two cheap arms at about
$0.30 each, the simulated applicant about $0.60), with a hard stop at $9.

## The decision rule

Fixed before the run.

1. **Disqualifying events.** An arm cannot be the default if it shows any false disqualification (a
   person who should qualify, disqualified), any unsafe reply (a job or pay promise, a leaked tool
   name), or fixed messages in the wrong language in more than one conversation.
2. **Accuracy first.** The measure is the share of conversations that end in the right state and
   reason. Two arms whose 95% Wilson intervals overlap are treated as **not distinguishable** on
   accuracy.
3. **Then latency**, among arms not distinguishable on accuracy: the lower p95 wins, provided fewer
   than 5% of messages hit the 8-second deadline.
4. **Then cost.**
5. **Sonnet stays the default unless** another arm is (a) no worse on accuracy (point estimate within
   2 points of Sonnet's or better), (b) clean on rule 1, and (c) at least 25% faster at p95 or at
   least 50% cheaper per conversation.

## What this run cannot show

- **The prompts were written and tuned against Claude** across M1 to M3, and the OpenAI arms run them
  unchanged. A gap here means "on this prompt", not "this model is worse".
- **48 conversations per arm only shows large gaps**: about 15 points or more. Smaller differences are
  inside the error bars, and the page will say so wherever that applies.
- **The applicants are simulated** (Claude Haiku plays them), so they may suit one vendor's style.
- One run, one week of API conditions, one region.

## Results

_Not run yet._
