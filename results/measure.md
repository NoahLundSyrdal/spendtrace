52 sessions, $72.09

| Model | Sessions | Spend | Mean final score | Spent after best score | Share | Ended below their best |
|---|---:|---:|---:|---:|---:|---:|
| deepseek.v3.2 | 8 | $11.47 | 60% | $2.26 | 20% | 3 |
| mistral.mistral-large-3-675b-instruct | 7 | $6.96 | 19% | $4.68 | 67% | 4 |
| moonshotai.kimi-k2.5 | 9 | $17.11 | 65% | $5.00 | 29% | 3 |
| openai.gpt-oss-120b-1:0 | 10 | $2.85 | 25% | $1.69 | 59% | 2 |
| qwen.qwen3-coder-next | 9 | $17.10 | 58% | $5.53 | 32% | 2 |
| zai.glm-4.7 | 9 | $16.59 | 65% | $5.49 | 33% | 4 |
| all | 52 | $72.09 | 49% | $24.65 | 34% | |

Log-only findings flag $0.97. $0.85 of that is after the best score: precision 88%, recall 3%.

| Stop rule | Sessions stopped | Saved | Share of spend | Sessions with a lower score | Mean score as run | Mean score if stopped |
|---|---:|---:|---:|---:|---:|---:|
| marked finished only | 0 | $0.00 | 0% | 0 | 49.2% | 49.2% |
| 5 steps without new file content | 37 | $37.36 | 52% | 26 | 49.2% | 41.2% |
| 8 steps without new file content | 28 | $26.84 | 37% | 19 | 49.2% | 44.8% |
| 12 steps without new file content | 16 | $11.03 | 15% | 8 | 49.2% | 48.0% |
| 16 steps without new file content | 9 | $5.30 | 7% | 5 | 49.2% | 48.2% |
| 20 steps without new file content | 5 | $3.24 | 4% | 2 | 49.2% | 48.3% |
| 30 steps without new file content | 4 | $0.81 | 1% | 1 | 49.2% | 48.4% |
| 2 repeat steps in a row | 10 | $3.94 | 5% | 5 | 49.2% | 46.7% |
| 3 repeat steps in a row | 4 | $1.40 | 2% | 2 | 49.2% | 48.1% |
| 4 repeat steps in a row | 2 | $0.94 | 1% | 2 | 49.2% | 49.0% |
| ceiling: stop at the best score (needs the score) | 52 | $24.65 | 34% | 0 | | |
