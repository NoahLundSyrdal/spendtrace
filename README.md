# spendtrace

Reads the run logs of AI coding agents and reports the spend that bought no change: money spent
after the last file was written, on repeating commands already run, or after the task was marked
finished. It needs only the logs, not the repository or the task.

```
pip install -e .
spendtrace report path/to/logs/            # Markdown report
spendtrace report session.jsonl --json     # the same as JSON
spendtrace convert path/to/logs --out out/ # write the common step format
```

## What it reports

Each model call is one step. A step makes progress when it writes file content the agent has not
written before. A step is a repeat when everything it does was already done earlier.

| Finding | Meaning | Counted as waste |
|---|---|---|
| `after_done` | steps after the log marked the task finished | yes |
| `dead_end` | 5 or more steps after an agent's last new file content, when the session ends there | yes |
| `loop` | 3 or more consecutive repeat steps | yes |
| `stall` | 10 or more steps without new file content, after which work resumes | no, listed for review |

Every step belongs to at most one finding, so the amounts add up. The report also gives the share
of spend that is input tokens and how much input came from cache.

## Log formats

| Format | Source | Status |
|---|---|---|
| `steps` | spendtrace's own: one step per line, see `spendtrace/model.py` | tested |
| `rounds` | traces with one JSON reply per call (`files`, `check`, `done`) plus a ledger of priced calls | tested on 110 real single-agent sessions |
| `claude-code` | Claude Code session transcripts | written from the documented shape, tested only on a hand-made sample |

Prices are in `spendtrace/prices.py`. A model that is not listed is reported in tokens with no
cost; add it with `--prices file.json`.

## Example

`examples/` holds one agent rebuilding a 111,000-line library in 225 calls for $36.44, as two log
files. `examples/report.md` is the output: $6.51 (18%) bought no change, and a further $3.21 is
listed for review.

## What it cannot see

- **Wrong work.** A session that writes new files every step and produces nothing usable shows no
  finding. Catching that needs an outcome (tests, a merged change), which logs alone don't carry.
- **Useful steps without writes.** Reading and testing before the last write is never flagged;
  a final verification pass longer than 5 steps is.
- **Agents without ids.** In the `rounds` format, agents that share a prompt and run side by side
  cannot be separated, so use it for single-agent traces.

## Tests

```
python3 -m pytest -q
```
