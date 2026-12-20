# spendtrace replay

Rule: stop a session after 12 steps without new file content or 4 repeat steps in a row, or once it is marked finished.

**It would have stopped 26 of 52 sessions and saved $20.46 of $72.09 (28%).**
Of 52 sessions with a score per step, 14 would have ended with a lower score; the mean score goes from 49.2% to 47.2%.

| Session | Spend | Stop at step | Saved | Score as run | Score if stopped | Why |
|---|---:|---:|---:|---:|---:|---|
| sqlparse--kimi-k2.5--0 | $2.03 | 24 | $1.62 | 55% | 18% | 12 steps without new file content |
| click--glm-4.7--0 | $2.01 | 33 | $1.61 | 91% | 83% | 12 steps without new file content |
| simpy--glm-4.7--1 | $2.02 | 40 | $1.48 | 54% | 61% | 12 steps without new file content |
| tinydb--qwen3-coder-next--1 | $1.76 | 36 | $1.44 | 62% | 60% | 12 steps without new file content |
| tinydb--kimi-k2.5--1 | $2.02 | 37 | $1.43 | 78% | 76% | 12 steps without new file content |
| click--qwen3-coder-next--0 | $2.03 | 39 | $1.38 | 86% | 86% | 12 steps without new file content |
| simpy--qwen3-coder-next--1 | $1.80 | 45 | $1.31 | 42% | 57% | 12 steps without new file content |
| cachetools--glm-4.7--1 | $1.68 | 40 | $1.26 | 45% | 37% | 12 steps without new file content |
| cachetools--qwen3-coder-next--0 | $2.02 | 57 | $1.15 | 46% | 36% | 12 steps without new file content |
| cachetools--kimi-k2.5--0 | $2.04 | 54 | $0.91 | 38% | 32% | 12 steps without new file content |
| cachetools--qwen3-coder-next--1 | $1.83 | 66 | $0.90 | 33% | 33% | 12 steps without new file content |
| tinydb--glm-4.7--1 | $1.53 | 47 | $0.89 | 72% | 72% | 12 steps without new file content |
| marshmallow--qwen3-coder-next--0 | $2.02 | 74 | $0.67 | 90% | 90% | 12 steps without new file content |
| tinydb--v3.2--1 | $1.63 | 58 | $0.66 | 75% | 72% | 12 steps without new file content |
| cachetools--gpt-oss-120b-1-0--1 | $0.56 | 24 | $0.53 | 44% | 1% | 12 steps without new file content |
| cachetools--kimi-k2.5--1 | $1.28 | 33 | $0.50 | 54% | 53% | 12 steps without new file content |
| cachetools--gpt-oss-120b-1-0--0 | $0.55 | 23 | $0.49 | 43% | 36% | 4 steps in a row only repeated earlier actions |
| marshmallow--v3.2--0 | $1.72 | 69 | $0.43 | 94% | 91% | 12 steps without new file content |
| cachetools--v3.2--1 | $1.40 | 60 | $0.33 | 41% | 41% | 12 steps without new file content |
| tinydb--glm-4.7--0 | $1.62 | 69 | $0.33 | 76% | 76% | 12 steps without new file content |
| click--gpt-oss-120b-1-0--0 | $0.75 | 72 | $0.31 | 0% | 0% | 12 steps without new file content |
| tinydb--kimi-k2.5--0 | $1.59 | 67 | $0.31 | 76% | 76% | 12 steps without new file content |
| tinydb--gpt-oss-120b-1-0--1 | $0.46 | 49 | $0.29 | 60% | 60% | 12 steps without new file content |
| simpy--qwen3-coder-next--0 | $1.87 | 95 | $0.13 | 60% | 60% | 12 steps without new file content |
| sqlparse--qwen3-coder-next--0 | $1.76 | 97 | $0.06 | 33% | 33% | 12 steps without new file content |
| marshmallow--gpt-oss-120b-1-0--0 | $0.13 | 34 | $0.04 | 85% | 85% | 12 steps without new file content |

