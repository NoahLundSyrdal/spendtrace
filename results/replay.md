# spendtrace replay

Rule: stop a session after 12 steps without new file content or 4 repeat steps in a row, or once it is marked finished.

**It would have stopped 16 of 52 sessions and saved $11.08 of $72.09 (15%).**
Of 52 sessions with a score per step, 8 would have ended with a lower score; the mean score goes from 49.2% to 48.0%.

| Session | Spend | Stop at step | Saved | Score as run | Score if stopped | Why |
|---|---:|---:|---:|---:|---:|---|
| simpy--glm-4.7--1 | $2.02 | 40 | $1.48 | 54% | 61% | 12 steps without new file content |
| tinydb--kimi-k2.5--1 | $2.02 | 38 | $1.41 | 78% | 76% | 12 steps without new file content |
| click--qwen3-coder-next--0 | $2.03 | 40 | $1.35 | 86% | 86% | 12 steps without new file content |
| cachetools--glm-4.7--1 | $1.68 | 40 | $1.26 | 45% | 37% | 12 steps without new file content |
| tinydb--qwen3-coder-next--1 | $1.76 | 53 | $1.12 | 62% | 60% | 12 steps without new file content |
| cachetools--kimi-k2.5--0 | $2.04 | 54 | $0.91 | 38% | 32% | 12 steps without new file content |
| tinydb--glm-4.7--1 | $1.53 | 50 | $0.82 | 72% | 72% | 12 steps without new file content |
| tinydb--v3.2--1 | $1.63 | 58 | $0.66 | 75% | 72% | 12 steps without new file content |
| cachetools--gpt-oss-120b-1-0--1 | $0.56 | 24 | $0.53 | 44% | 1% | 12 steps without new file content |
| cachetools--gpt-oss-120b-1-0--0 | $0.55 | 24 | $0.49 | 43% | 36% | 4 steps in a row only repeated earlier actions |
| click--gpt-oss-120b-1-0--0 | $0.75 | 72 | $0.31 | 0% | 0% | 12 steps without new file content |
| cachetools--v3.2--1 | $1.40 | 61 | $0.30 | 41% | 41% | 12 steps without new file content |
| tinydb--gpt-oss-120b-1-0--1 | $0.46 | 50 | $0.28 | 60% | 60% | 12 steps without new file content |
| simpy--qwen3-coder-next--0 | $1.87 | 96 | $0.10 | 60% | 60% | 12 steps without new file content |
| sqlparse--qwen3-coder-next--0 | $1.76 | 98 | $0.03 | 33% | 33% | 12 steps without new file content |
| marshmallow--gpt-oss-120b-1-0--0 | $0.13 | 37 | $0.03 | 85% | 85% | 12 steps without new file content |

