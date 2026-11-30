# Why these models

The brief asks for a justified model choice, so the choice was measured, not assumed. The full evidence, with its limits, is in [`docs/tool-loop-evaluation.md`](tool-loop-evaluation.md) and [`docs/model-comparison.md`](model-comparison.md).

**How it was tested.** A model plays each applicant, with a hidden true profile and a way of texting (a rambler, a self-corrector, someone asking about pay, a Spanish/English mixer, a typo-heavy texter, an injector, a terse one, and English versions of several), and every conversation is scored against the truth: right final state, no false disqualification, answers stored correctly, unsafe replies, replies in the wrong language, latency and cost. The comparison's design, budget and decision rule were written and committed before the run.

**The agent model: `gpt-6.2-sol`, low reasoning effort.** Four models ran the conversation on 192 simulated conversations, with the prompts, the guard and the deadline held fixed.

| | Sonnet 5.5 | gpt-6.2-sol | Haiku 5.5 | gpt-6-luna |
|---|---|---|---|---|
| Right end state (of 48) | 48 | 48 | 47 | 48 |
| False disqualifications, unsafe replies | 0, 0 | 0, 0 | 0, 0 | 0, 0 |
| Conversations with a reply in a different language from the applicant's | 0 | 0 | 11 | 6 |
| Latency, p95 | 6.6 s | 4.6 s | 6.0 s | 4.6 s |
| Messages that hit the 8 s deadline | 4 of 349 | 0 of 345 | 13 of 387 | 2 of 348 |

Haiku and Luna were ruled out as the conversation model because they sometimes answer in the wrong language. Sonnet and Sol tied on accuracy; Sol had the steadier tail latency (p95 30% lower, and no message hit the deadline), and with prompt caching it costs about $0.013 a conversation, against about $0.045 for Sonnet on the same 24 conversations. Sonnet's median is faster (2.9 s against 3.3 s), so Sol is more consistent rather than faster in the typical case. Sonnet remains one setting away (`AGENT_PROVIDER=anthropic`).

**The small model: `gpt-6-luna`, reasoning off.** It judges consent, reads every message as a safety net, and runs the input guard. It was chosen to put the whole system on one vendor and one key, at the same price as the alternative (Claude Haiku 5.5). Its guard gave identical verdicts to Haiku's on all 103 messages tested, and 24 of 24 conversations ended correctly with it. The consent judge and the safety net are rarely exercised when Sol is the agent, so those two jobs are thinly tested; the guard is the job that was measured properly. Details and caveats are in `docs/model-comparison.md`; Haiku is one setting away.

**What this cannot show.** The prompts were written against Claude and ran unchanged on OpenAI, so a gap means "on this prompt", not "this model is worse". The applicants are simulated, one run each, and 48 conversations per model only show large gaps. A perfect score on 48 is compatible with an error rate of several percent.

