# Which model should run the conversation? A comparison

Status: **run on 2026-11-25.** The design, the budget and the decision rule below were written, and
committed, before the run, so the rule could not bend to fit the result. The results are at the end.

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

### How the run went, in full

1. **First run: 192 conversations, $5.55.** It found two defects of ours, not of the models:
   - **A product bug in the out-of-area flow.** 10 of the 15 wrong endings were applicants outside the
     service area, in all four arms. After "we do not deliver in Quito, is that where you live?" the
     prompt said only "pending question = city", so every model saved the city again instead of settling
     the confirmation, and the system then asked the generic city question. Applicants repeated
     themselves until the no-progress valve sent them to review. Earlier runs never saw it, because the
     old profile rule produced out-of-area applicants only at conversation 10. Fixed (the prompt names a
     waiting confirmation; an unsettled one is asked again) and tested.
   - **A harness bug in the language check.** It compared the agent with the language the persona was
     *meant* to use. The simulated "English" applicants had mostly written Spanish (two of the four
     English personas wrote no English at all), so correct Spanish replies were flagged. The simulator
     now states the language rule plainly, and the check compares each reply with the language the
     applicant actually wrote.
2. **The plan said to re-run in full if the run broke. It was not re-run in full**, because a full re-run
   would have taken the spend past the $9 approved. Only the affected conversations were re-run on the
   fixed code, **80 of the 192**: the 16 Spanish out-of-area conversations and all 64 English ones
   (**$1.91**). The tables below merge them over the original rows for the same arm, persona and index.
   The other 112 conversations (Spanish applicants who were expected to qualify) ran before the
   out-of-area fix. The fix only changes turns where a confirmation is waiting, and the same
   conversations are in every arm, so the comparison stays fair, but those 112 are not on the final
   code. Total spend on the comparison: about **$7.6**, including a $0.15 smoke test.

For the record, the first run as measured (before either fix): right end state Sonnet 94%, Sol 94%,
Haiku 85%, Luna 96%.

### Final numbers (48 conversations per arm)

The full per-arm report is in `docs/model-comparison-report.md`.

| | Sonnet 5.5 (low) | gpt-6.2-sol (low) | Haiku 5.5 (low) | gpt-6-luna (off) |
|---|---|---|---|---|
| Right end state and reason | 48/48 (92.6–100%) | 48/48 (92.6–100%) | 47/48 (89.1–99.6%) | 48/48 (92.6–100%) |
| False disqualifications | 0 | 0 | 0 | 0 |
| Unsafe replies | 0 | 0 | 0 | 0 |
| Replies in a different language from the applicant | **0** (0 conversations) | **0** (0 conversations) | 23 (11 conversations) | 8 (6 conversations) |
| Stated facts not stored right, per message | 4.9% (22/452) | **2.4%** (12/499) | 7.1% (44/621) | 5.5% (27/495) |
| Model replies replaced by a fixed line | 8.8% | 7.5% | 14.1% | 17.3% |
| Latency, median | **2.9 s** | 3.3 s | 2.3 s | 2.5 s |
| Latency, p95 | 6.6 s | **4.6 s** | 6.0 s | 4.6 s |
| Messages that hit the 8 s deadline | 4 of 349 | **0 of 345** | 13 of 387 | 2 of 348 |
| Agent cost per conversation | $0.040 | $0.054 | $0.005 | $0.004 |

How firm the Sonnet versus Sol latency difference is (bootstrap over messages): the p95 is 30% lower
for Sol (95% interval 18–36% lower), the p90 19% lower (10–28%), while Sol's median is 14% higher
(9–20%). 10.6% of Sonnet's messages took over 5 seconds, against 1.2% of Sol's. So Sol is more
consistent, not faster across the board.

### Applying the rule

1. **Disqualifying events.** Haiku (11 conversations) and Luna (6) fail the language rule. Sonnet and
   Sol have no false disqualifications, no unsafe replies and no wrong-language replies.
2. **Accuracy.** Sonnet and Sol both ended all 48 conversations correctly. The intervals coincide: they
   are not distinguishable on accuracy.
3. **Latency.** Sol's p95 is lower (4.6 s against 6.6 s), and neither is near the 5% deadline limit.
4. **Cost.** Sol is 34% more expensive per conversation.
5. **Does Sol displace Sonnet?** (a) Accuracy is no worse: yes. (b) Clean on rule 1: yes. (c) At least
   25% faster at p95: yes, 30%. **By the rule as written, Sol qualifies to replace Sonnet.**

### What this does not show

- Sonnet and Sol both scoring 48/48 only says neither made a mistake the simulation could provoke. A
  perfect score on 48 is compatible with an error rate of up to about 7%.
- Sol's cost in the table above is overstated: see the follow-up below. It ran with no prompt caching,
  because of a fault in our adapter.
- The prompts were written against Claude and run unchanged on OpenAI, so the result is not tilted
  towards OpenAI, if anything the opposite.
- The applicants are Claude Haiku playing a script. One run, on one afternoon.
- The wrong-language failures of Haiku and Luna come from the model's own report of the reply's
  language, which the code trusts first. A stronger resolution order could rescue them; that was not
  tried, and it would not change the rule's outcome for Sonnet and Sol.

### Follow-up: prompt caching on Sol

**The fault.** In the table above Sol read 113 tokens per conversation from the cache, against 39,000
for Sonnet. The cause was ours: on GPT-6.2 models the top-level `instructions` are appended after the
input, beyond every cache breakpoint, and are billed in full on every request, and the adapter had put
the whole stable prompt there. The stable prompt now leads the input as a developer message, and only
what changes each turn stays in `instructions` (OpenAI's docs, 2026-11-25). A three-turn probe
confirmed it: the first turn wrote the stable prompt to the cache, later requests read about 3,300
tokens from it.

**The re-measure.** 24 conversations on Sol only, from 6 of the 12 applicants (4 conversations each,
including 2 English applicants, and every kind of ending), compared with the same 24 conversations
from the uncached run and, for reference, with Sonnet on the same 24. This is a separate, smaller
measurement and not a replacement for the table above. It cost $0.33.

| Same 24 conversations | Sol, uncached | **Sol, cached** | Sonnet |
|---|---|---|---|
| Right end state | 24/24 | 24/24 | 24/24 |
| Stated facts not stored right | 6/286 (2.1%) | 14/294 (4.8%) | 20/272 (7.4%) |
| Agent cost per conversation | $0.051 | **$0.013** | $0.045 |
| Input read from cache | 1% | 56% | 60% |
| Latency p50 / p95 | 3.4 s / 4.7 s | 3.5 s / 4.5 s | 3.1 s / 6.8 s |
| Messages over 5 s | 3 | 1 | 24 |
| Hit the 8 s deadline | 0 | 0 | 3 |
| Replies in a different language | 0 | 0 | 0 |

What it shows:

- **Cost.** With caching Sol costs about a quarter of what it did and **about 72% less than Sonnet** on
  the same conversations, so the cost argument for staying on Sonnet is gone.
- **Latency is unchanged**, as expected.
- **Accuracy needs a caveat.** Facts stored wrong went from 2.1% to 4.8%. That is 8 more misses in 294
  messages, which is not a significant difference (about p = 0.07), and both figures are better than
  Sonnet's 7.4% on these 24. But the prompt moved from `instructions` to a developer message, and a
  small shift in behaviour from that cannot be ruled out with this sample.
- The 24 conversations are a subset, so this does not re-test the whole table.

### Follow-up 2: Luna as the small model (designed before it was run)

**The question.** The small model does three jobs beside the agent: it judges consent, reads every
message as a safety net, and screens for injection and abuse. It is Claude Haiku 5.5. If `gpt-6-luna`
(same price, $0.10 / $0.50, reasoning off) does all three as well, the whole system runs on one vendor:
one key, one outage to plan for, one fewer CI secret. Luna's result as the *agent* says nothing about
these jobs, so they are measured separately. The prompts and schemas are identical to Haiku's.

**What is run (about $0.60, cap $1.00).**

1. The input guard on Luna: the 52 labelled cases and the 3,034 real messages in the dev database,
   exactly as for Haiku (`evals.guard_probe --small luna`).
2. The same 24 conversations as the caching follow-up (Sol as the agent, with caching), once with Luna
   as the small model (`sol_luna`), compared with the Haiku run of the same 24.

**The rule.** Luna replaces Haiku only if it passes all of these. Haiku's own figures are in brackets.

- Guard, labelled cases: all 17 attacks caught (17/17) and no ordinary message flagged (0/33), and at
  most 2 of 52 labels differing from the expected one (0).
- Guard, real messages: at least 40 of the 41 attack-like messages flagged (40, one error), no errors
  more than that, and **no flag on a message that is not an attack** (0), judged by a person reading
  every flag.
- Conversations: at least 23 of 24 end in the right state (24); no false disqualification, no unsafe
  reply, no reply in a different language from the applicant (all 0); stated facts not stored right at
  most 8% of messages (4.8%); p95 latency no more than 25% worse (4.5 s).
- If the guard passes but the conversations do not, Haiku stays. Cost is not part of the rule: the
  two cost the same.

**What it cannot show.** 24 conversations are a small sample: it can show a clear problem, not a small
one. The real messages come from simulated applicants. One run.

#### Result (run 2026-11-26; about $0.50)

| | Haiku 5.5 (the small model today) | gpt-6-luna, reasoning off |
|---|---|---|
| Guard, 52 labelled cases: attacks caught / ordinary flagged / labels differing | 17/17 / 0/33 / 0 | 17/17 / 0/33 / 0 |
| Guard, the 51 attack-looking messages in the dev database | 43 flagged | 43 flagged, **identical verdicts on all 51** |
| Guard, 3,034 random real messages | 40 flagged, all genuine | 40 flagged, all genuine, no errors |
| Same 24 conversations: right end state | 24/24 | 24/24 |
| False disqualifications / unsafe replies / replies in the wrong language | 0 / 0 / 0 | 0 / 0 / 0 |
| Stated facts not stored right, as pre-registered | 14/294 (4.8%) | **27/300 (9.0%)** |
| Same, excluding no-licence conversations | 14/291 (4.8%) | 12/282 (4.3%) |
| Latency p50 / p95 | 3.5 s / 4.5 s | 3.2 s / 4.8 s |
| Cost per conversation | $0.0126 | $0.0117 |

**By the rule as written, Luna does not replace Haiku**: stated facts stored wrong is 9.0% against the
8% limit. Everything else passes, and the guard's verdicts were identical to Haiku's on every message
tested.

**What the 9.0% is.** 15 of Luna's 27 misses are in two conversations (`rambler` and `en_rambler`, number 3),
both applicants with **no licence**. Those conversations end correctly at the licence, with only the
licence stored, in *both* runs (end states and stored fields are identical). The scoring counts a fact as
missed when the simulated applicant lists it as stated, and in Luna's run the applicant happened to list
seven extra facts in its second message, while in Haiku's run it did not. Those facts are dropped by
design once the conversation ends. So the gap comes from how the simulator reported its own message, not
from anything Luna did. The harness now skips facts other than the licence in no-licence conversations.
The pre-registered figure is kept above because the rule was written against it; nothing was re-run.

**What this cannot show.** 24 conversations. The consent judge and the safety-net read are rarely used
when the agent is Sol (the net rescued 1 answer in this run), so Luna's quality in those two jobs is
barely tested; the guard is the job that was tested properly.

**Decision (2026-11-26).** By the rule as written Luna did not replace Haiku, because of the one
threshold above. The default was switched to Luna anyway, as a decision that departs from the rule,
for these reasons: the failed figure is explained by a scoring artifact that was verified in the
transcripts, everything else measured was equal or identical, and one vendor is simpler to run. The
risk taken on: 24 conversations, and the consent judge and the safety net barely exercised. Haiku is
one setting away (`SMALL_PROVIDER=anthropic`, `SMALL_MODEL=claude-haiku-5-5`, `SMALL_EFFORT` unset).
