# Simulated-candidate report


## sonnet  (48 conversations, 356 candidate messages)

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

## haiku  (48 conversations, 396 candidate messages)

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

## sol  (48 conversations, 353 candidate messages)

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

## luna  (48 conversations, 357 candidate messages)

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

## By persona (final state ok / per-message facts not stored right)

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
