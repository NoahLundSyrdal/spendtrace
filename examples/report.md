# spendtrace report

**$6.51 of $36.44 (18%) showed no change in the logs**, across 2 session(s).

| Session | Spend | No change | Share | Steps | To review |
|---|---:|---:|---:|---:|---:|
| networkx-single-rounds-121-225.steps | $16.19 | $3.32 | 21% | 23 of 105 | $3.21 |
| networkx-single-rounds-1-120.steps | $20.25 | $3.18 | 16% | 22 of 120 | $0.00 |

## networkx-single-rounds-1-120.steps

120 model calls by 1 agent(s), $20.25. Input tokens are 79% of spend; the log records no cached input. Largest single input: 73,780 tokens.

| Finding | Agent | Steps | Calls | Spend | Why |
|---|---|---|---:|---:|---|
| Dead end: spend after the last file change | agent-1 | 106–119 | 14 | $2.09 | no new file content after step 105; the session ends here |
| Loop: repeating what was already done | agent-1 | 61–65 | 5 | $0.69 | each step only repeats commands, reads or writes already made |
| Loop: repeating what was already done | agent-1 | 69–71 | 3 | $0.41 | each step only repeats commands, reads or writes already made |

## networkx-single-rounds-121-225.steps

105 model calls by 1 agent(s), $16.19. Input tokens are 86% of spend; the log records no cached input. Largest single input: 70,299 tokens.

| Finding | Agent | Steps | Calls | Spend | Why |
|---|---|---|---:|---:|---|
| Dead end: spend after the last file change | agent-1 | 82–104 | 23 | $3.32 | no new file content after step 81; the session ends here |
| Stall (to review) | agent-1 | 31–52 | 22 | $3.21 | no new file content, then work resumes; may be legitimate investigation |

