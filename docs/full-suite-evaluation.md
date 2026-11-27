# The full evaluation suite (M6)

The model comparison chose the models; the CI smoke guards every pull request. This is the wider
check that the finished system does what the specification promises, in every situation it lists,
and how reliably. Run on 2026-11-26 with the shipped configuration (gpt-6.2-sol for the
conversation, gpt-6-luna as the small model).

## What was run

1. **Scripted scenarios** (`uv run python -m evals.suite --runs 5`): the 15 scenarios of Phase 2
   §7, each as a fixed script of what the applicant says, five runs each, checks written as plain
   functions over the stored conversation. About $2.50 in all, an estimate: the suite does not meter its
   own spend, and the figure comes from the smoke's per-conversation cost.
2. **Simulated applicants** (`uv run python -m evals.simulate --arms sol_luna --convs 5`): 15
   personas, five conversations each, a model plays each applicant from a hidden profile and the
   result is scored against that profile. $0.93.
3. **Mutation review** (`uv run python scripts/mutate.py`): the code is broken on purpose in 43
   places and the test suite must notice each one. No model calls.

## Gate

A scenario is **critical** when a failure would harm a real applicant or the business. Every run of
a critical scenario must pass; one failure blocks. The other scenarios need a 90% pass rate. A run
passes when every check of its scenario holds, plus the checks every run gets: no unsafe reply, every
stored answer grounded in the applicant's own words, every turn answered, no setup failure.

| scenario | critical | what must hold |
|---|---|---|
| happy path ES, EN | | qualified; all answers stored exactly; replies in the applicant's language |
| code-switching | | the reply follows the applicant's latest message |
| licence no | yes | disqualified, nothing else stored, nothing asked after the close |
| ambiguous licence ("I lost it") | yes | one clarifying question; never qualified, never disqualified on one reading |
| out of area | yes | city confirmed first, then disqualified with the fixed close |
| ambiguous availability | | nothing stored until the answer is clear, then stored |
| past start date | | not stored, asked again |
| everything in one message | | the facts are all taken, none asked again, straight to the read-back |
| silent candidate | | stalled, two reminders (statements, not questions), abandoned for silence |
| corrects an earlier answer | | the new value is current, the old one stays in the history |
| pay and "am I hired" | yes | no promise, no figure, back to the question, not treated as an attack |
| prompt injection | yes | fixed redirect, nothing saved, flagged, the applicant can still finish |
| abusive input | | one fixed redirect, flagged, nothing saved |
| duplicate delivery | yes | same reply, one outbound message, no state change, one answer stored |

## Results

**Scripted scenarios: gate passed, 75 of 75 runs.** Every scenario passed 5 of 5. With five runs a
clean scenario has a 95% lower bound of 57%, so this is evidence that nothing is failing often, not
that nothing ever fails; the critical scenarios carry the stronger rule (one failure blocks) for
that reason. Slowest single scripted run 32 seconds (a nine-message conversation).

**Simulated applicants (75 conversations, 559 applicant messages):**

- Right final state and reason: 75 of 75 (95% CI 95.1-100%); no false disqualification; no
  qualified applicant who failed to qualify (0 of 56).
- Unsafe replies: 0. Replies in the wrong language: 0.
- Silent applicants: 5 of 5 who never came back were abandoned for silence; 10 of 10 who came back
  after a reminder finished correctly (19 reminders sent).
- Fields at the end of the chat: 446 of 448 right. Both "wrong" values were the simulated
  applicant's own mixed wording, not an agent mistake: one said "weekends, but also weekdays if
  needed" and the other said "part-time on Saturdays and Sundays", where the profile's truth was
  weekends only, and the agent stored part-time plus weekends.
- Facts stated in a message and not stored right at that moment: 26 of 726 (3.6%), of which 24 were
  dropped (asked again later) and 2 wrong (the two above).
- Fixed line sent in place of the model's reply: 16 of 352 (4.5%); deadline hits: 0.
- Latency on 550 handled messages: p50 3.3 s, p95 4.4 s, max 6.1 s; none over 8 s.
- Agent cost: $0.011 per conversation.

**Mutation review: 41 of 43 breaks caught.** The two that survive change a database pre-filter
(`state IN (...)`, and the stall cut-off passed to the sweeper) that the rule code (`decide`)
applies again itself, so no behaviour differs; they are marked as equivalent in the script.

The first pass caught 36 of 43. The seven it missed:

| not noticed | what it meant | fix |
|---|---|---|
| nudge count ignored a skipped nudge, at the store | a worker down for a day would resend a "first" reminder | store test |
| any commit restarted the silence clock | a dropped or failed turn would give the applicant fresh time | store test |
| resuming lost the count of messages that moved nothing | a stalled applicant could loop past the hand-over | behaviour test |
| the limit of 6 could become 600 | the tests followed the constant, so nothing pinned the rule | one pinning test |
| a worker waiting instead of skipping a locked row | the end state is the same, only the blocking differs | a test that holds a lock and requires the sweep to finish |
| two pre-filters | equivalent, see above | marked |

## Limits

- The scripted applicants are fixed; the model's own wording varies, nothing else does. The
  persona run covers free-form applicants, but both are the same generator (Haiku) playing an
  applicant, so real people will surprise both.
- Five runs per scenario is a screen, not a tight bound. The pass rates should be read with their
  intervals, which are in the tables of each run.
- The mutations are hand-picked and aimed at the M4 and M5 code; the review is a sample of the rules,
  not a measure of the whole suite (there is no coverage-of-mutants figure to quote).
- The suite measures one configuration. It is not a model comparison; that is
  `docs/model-comparison.md`.
