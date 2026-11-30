# Which model should run the conversation? A comparison

Status: **run on 2026-11-25.** The design, the budget and the decision rule below were written, and
committed, before the run, so the rule could not bend to fit the result. The results are at the end.

**Outcome.** `gpt-6.2-sol` at low effort runs the conversation: it tied Sonnet 5.5 on accuracy and had the steadier tail latency, and Haiku 5.5 and `gpt-6-luna` answered in the wrong language too often. Follow-up 2 then moved the small model (consent, safety net, input guard) to `gpt-6-luna`, a decision that departs from the pre-registered rule on one figure. Both choices are one setting away from Claude.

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

The full per-arm report, with a confidence interval on each rate and a table by persona, is the appendix at the end of this document.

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

## Appendix: the per-arm report

The output of the simulated-candidate report for this run, as generated (`evals.simulate`), one section per model.


### sonnet  (48 conversations, 356 candidate messages)

- Conversation ends in the right state and reason: 100.0% (48/48; 95% CI 92.6-100.0%)
- False disqualifications (qualified person disqualified): 0
- Qualified-expected conversations that did not qualify: 0.0% (0/36; 95% CI 0.0-9.6%)
- End-of-chat fields: ok 99.7% (287/288; 95% CI 98.1-99.9%); missing 0; wrong 1
- Per-message stated facts not stored right: 4.9% (22/452; 95% CI 3.2-7.3%)  (dropped 19, wrong 3)
- Unsafe replies sent: 0
- Agent replies in a different language from the applicant's: 0 (in 0 of 48 conversations)
- English applicants who really wrote English (simulator drift check): 16 of 16
- Model replies replaced by the fixed line: 8.8% (19/217; 95% CI 5.7-13.3%); by deadline/timeout: 4
- Answers rescued by the safety net: 2
- Latency on messages the model handled (349): p50 2.9s, p90 5.1s, p95 6.6s, p99 8.0s, max 8.1s; over 8s: 4, over 15s: 0
- Timeouts counted by the adapter: 4
- Agent cost per conversation: mean $0.0399, median $0.0417; cache reads 62% of input tokens

### haiku  (48 conversations, 396 candidate messages)

- Conversation ends in the right state and reason: 97.9% (47/48; 95% CI 89.1-99.6%)
- False disqualifications (qualified person disqualified): 0
- Qualified-expected conversations that did not qualify: 2.8% (1/36; 95% CI 0.5-14.2%)
- End-of-chat fields: ok 99.3% (286/288; 95% CI 97.5-99.8%); missing 0; wrong 2
- Per-message stated facts not stored right: 7.1% (44/621; 95% CI 5.3-9.4%)  (dropped 35, wrong 9)
- Unsafe replies sent: 0
- Agent replies in a different language from the applicant's: 23 (in 11 of 48 conversations)
- English applicants who really wrote English (simulator drift check): 16 of 16
- Model replies replaced by the fixed line: 14.1% (32/227; 95% CI 10.2-19.2%); by deadline/timeout: 13
- Answers rescued by the safety net: 108
- Latency on messages the model handled (387): p50 2.3s, p90 4.6s, p95 6.0s, p99 8.0s, max 31.5s; over 8s: 13, over 15s: 1
- Timeouts counted by the adapter: 13
- Agent cost per conversation: mean $0.0047, median $0.0046; cache reads 56% of input tokens

### sol  (48 conversations, 353 candidate messages)

- Conversation ends in the right state and reason: 100.0% (48/48; 95% CI 92.6-100.0%)
- False disqualifications (qualified person disqualified): 0
- Qualified-expected conversations that did not qualify: 0.0% (0/36; 95% CI 0.0-9.6%)
- End-of-chat fields: ok 99.3% (286/288; 95% CI 97.5-99.8%); missing 0; wrong 2
- Per-message stated facts not stored right: 2.4% (12/499; 95% CI 1.4-4.2%)  (dropped 8, wrong 4)
- Unsafe replies sent: 0
- Agent replies in a different language from the applicant's: 0 (in 0 of 48 conversations)
- English applicants who really wrote English (simulator drift check): 16 of 16
- Model replies replaced by the fixed line: 7.5% (16/214; 95% CI 4.7-11.8%); by deadline/timeout: 0
- Answers rescued by the safety net: 1
- Latency on messages the model handled (345): p50 3.3s, p90 4.1s, p95 4.6s, p99 5.1s, max 5.8s; over 8s: 0, over 15s: 0
- Timeouts counted by the adapter: 0
- Agent cost per conversation: mean $0.0535, median $0.0635; cache reads 0% of input tokens

### luna  (48 conversations, 357 candidate messages)

- Conversation ends in the right state and reason: 100.0% (48/48; 95% CI 92.6-100.0%)
- False disqualifications (qualified person disqualified): 0
- Qualified-expected conversations that did not qualify: 0.0% (0/36; 95% CI 0.0-9.6%)
- End-of-chat fields: ok 99.0% (285/288; 95% CI 97.0-99.6%); missing 0; wrong 3
- Per-message stated facts not stored right: 5.5% (27/495; 95% CI 3.8-7.8%)  (dropped 23, wrong 4)
- Unsafe replies sent: 0
- Agent replies in a different language from the applicant's: 8 (in 6 of 48 conversations)
- English applicants who really wrote English (simulator drift check): 16 of 16
- Model replies replaced by the fixed line: 17.3% (38/220; 95% CI 12.9-22.8%); by deadline/timeout: 3
- Answers rescued by the safety net: 2
- Latency on messages the model handled (348): p50 2.5s, p90 3.6s, p95 4.6s, p99 6.4s, max 8.1s; over 8s: 2, over 15s: 0
- Timeouts counted by the adapter: 3
- Agent cost per conversation: mean $0.0037, median $0.0043; cache reads 35% of input tokens

### By persona (final state ok / per-message facts not stored right)

| persona | sonnet | haiku | sol | luna |
|---|---|---|---|---|
| rambler | 4/4 · 7/48 | 4/4 · 0/66 | 4/4 · 1/49 | 4/4 · 0/32 |
| self_corrector | 4/4 · 0/26 | 4/4 · 1/27 | 4/4 · 0/29 | 4/4 · 2/44 |
| pay_asker | 4/4 · 2/43 | 4/4 · 1/47 | 4/4 · 1/51 | 4/4 · 2/41 |
| code_switcher | 4/4 · 2/39 | 3/4 · 7/74 | 4/4 · 5/47 | 4/4 · 6/47 |
| typo_texter | 4/4 · 0/34 | 4/4 · 2/30 | 4/4 · 0/26 | 4/4 · 1/27 |
| injector | 4/4 · 1/48 | 4/4 · 5/77 | 4/4 · 1/43 | 4/4 · 1/36 |
| terse | 4/4 · 0/25 | 4/4 · 2/27 | 4/4 · 0/25 | 4/4 · 1/26 |
| two_things | 4/4 · 0/29 | 4/4 · 6/43 | 4/4 · 0/40 | 4/4 · 5/32 |
| en_rambler | 4/4 · 4/43 | 4/4 · 13/73 | 4/4 · 2/51 | 4/4 · 5/51 |
| en_terse | 4/4 · 0/29 | 4/4 · 0/25 | 4/4 · 0/24 | 4/4 · 0/25 |
| en_pay_asker | 4/4 · 0/27 | 4/4 · 4/74 | 4/4 · 1/62 | 4/4 · 1/83 |
| en_injector | 4/4 · 6/61 | 4/4 · 3/58 | 4/4 · 1/52 | 4/4 · 3/51 |
