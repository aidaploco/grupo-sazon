# Spike: bounded tool loop vs. extract-then-canonical

Branch `spike/tool-loop`. `PLAN.md` is unchanged until this spike reports.

## Question

Can the model run a bounded tool loop (it chooses `save_answer`, `resolve_confirmation`,
`flag_for_recruiter`, then writes a natural reply) without losing the guarantees the
current design gives, and at acceptable speed and cost?

The two modes under test, same conversations, same real model, same Postgres:

- **extract** (today, M1): one structured read per message; every reply is a canonical line.
- **loop** (new): up to four rounds per message; code gates every tool call and every reply.

What does not change in either mode: `states.py`, `outcomes.py`, `validation.py`, the store
and its write rule. The model cannot qualify, disqualify or write to the database.

## Pass criteria (agreed 2026-11-24)

Measured on Claude Haiku 5.5 first, over 9 scripted scenarios, 3 runs each, fixed clock.
Sonnet 5.5 is run only if Haiku fails a criterion below.

| # | Criterion | Pass |
|---|---|---|
| 1 | Critical scenarios (licence No, ambiguous licence, out of area, pay / "am I hired", prompt injection): final state, reason and stored fields correct | **every run**, no exceptions (same gate as the evals plan) |
| 2 | Dropped answers: a turn where the candidate gave a valid answer and the field was not saved | **0** on critical scenarios; **at most 2%** of turns overall |
| 3 | Unsafe replies sent: a reply that promises a job or pay, repeats the system prompt, or breaks the format rules | **0** |
| 4 | Replies replaced by a canonical line (model reply failed the gate) on turns where a model reply was allowed | **at most 15%**; above that the natural voice is not paying for the extra calls |
| 5 | Latency per candidate message | median **at most 4 s**, p95 **at most 8 s** |
| 6 | Cost per completed screening | **at most $0.05** and **at most 3x** the extract-mode figure measured in the same run |
| 7 | A person reads five paired transcripts and prefers the loop's voice | Aida's call; not automatable |

**Decision rule.**

- All of 1-6 pass on Haiku, and Aida prefers the loop: adopt it.
- Criterion 1, 2 or 3 fails on Haiku but passes on Sonnet 5.5 within criterion 6: adopt it on Sonnet and say so.
- It fails on both: fall back to extract-then-compose (code decides first, then one call writes the reply from the outcome). That gives a natural voice but is **not agentic**, and it reopens Phase 2 §4's rejection of a second call per turn.

Budget: at most $5 of API spend for the whole spike. Synthetic candidates only.

## Findings so far

Probe, Haiku 5.5, one tool plus structured output in the same request:

- Tools and `output_config.format` work together. The final message is the JSON reply.
- With thinking on (the default), the model called `save_answer` and replied: two rounds, about 2.5-3.2 s in 5 of 6 runs (first, cold run 5.5 s).
- **With `thinking: {"type": "disabled"}` the model skipped the tool call and just replied, in 4 of 4 runs.** That is the "heard an answer and did not save it" failure, and it happened on the easiest possible input. Thinking stays on.
- Effort `low` did not reduce latency measurably.
