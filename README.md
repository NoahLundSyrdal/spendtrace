# spendtrace

Reads the run logs of AI coding agents and reports the spend that bought nothing. From the logs
alone it finds money spent after the last file was written, on repeating commands already run, or
after the task was marked finished. Given an outcome per session (a test score, pass or fail), it
also reports what failed sessions cost and what was spent after the best result was reached.

```
pip install .
spendtrace report path/to/logs/                          # Markdown report from logs alone
spendtrace report logs/ --outcomes outcomes.jsonl        # set spend against outcomes
spendtrace report logs/ --html report.html               # also a page with one bar per session
spendtrace replay logs/ --outcomes outcomes.jsonl        # what a stop rule would have saved
spendtrace report session.jsonl --json                   # any report as JSON
spendtrace convert path/to/logs --out out/               # write the common step format
```

## Measured on 52 sessions

`results/` holds 52 coding-agent sessions run for this purpose: six models on Amazon Bedrock, six
Python libraries with function bodies removed, up to 100 calls or $2 each, $72.09 in total. The
hidden tests were run after every model call, so each step has a score the agent never saw.

- **34% of spend ($24.65) came after the session had reached its best score.** 18 of the 52
  sessions ended below their own best.
- **The log-only findings flag 18% of spend ($12.78).** 73% of what they flag is after the best
  score (precision); they cover 38% of the spend after the best score (recall).
- **A stop rule from logs alone recovers part of it.** Stopping after 12 steps without new file
  content would have saved 28% of spend and lowered the mean score from 49.2% to 47.2%; at 16 steps
  it saves 15% for a drop to 48.1%. Stopping exactly at the best score would save 34%, and needs
  the score.

| Model | Sessions | Spend | Mean final score | Spent after best score |
|---|---:|---:|---:|---:|
| DeepSeek v3.2 | 8 | $11.47 | 60% | 20% |
| Kimi K2.5 | 9 | $17.11 | 65% | 29% |
| Qwen3 Coder Next | 9 | $17.10 | 58% | 32% |
| GLM 4.7 | 9 | $16.59 | 65% | 33% |
| gpt-oss-120b | 10 | $2.85 | 25% | 59% |
| Mistral Large 3 | 7 | $6.96 | 19% | 67% |

Limits of this measurement: one or two sessions per model and library, a plain agent written for
this benchmark (`bench/agent.py`) and not a commercial one, small tasks, and no model from OpenAI's
or Anthropic's current line. No session reached 100%, partly because some hidden tests depend on
attribute names the removed bodies had defined. "After the best score" counts later steps as waste
even when the agent could not have known it was done. Full tables: `results/measure.md`,
`results/report.md`, `results/replay.md`; open `results/report.html` for the per-session bars.

To rerun: `python bench/run.py --models <bedrock ids> --limit <usd>` builds the tasks from local
checkouts of the libraries (see `bench/tasks.py`; needs `bwrap`, `boto3` and AWS credentials), runs
the sessions and scores every step. `python bench/measure.py results/sessions` prints the tables.

## Outcomes

`--outcomes` takes files, or directories searched for `outcomes.json*`. Rows are matched to
sessions by name (the log's file name, or its folder when several logs share a file name):

```
{"session": "fix-login", "passed": false}             pass or fail
{"session": "fix-login", "score": 0.83}               or a final score, 0 to 1
{"session": "fix-login", "step": 41, "score": 0.80}   optional: the score after step 41
```

With a final result the report prices the sessions that did not pass (`--pass-score`, default 1.0).
With scores per step it also gives the spend after the best score was first reached and how much
of that the log findings saw.

## Stopping a session while it runs

`spendtrace.guard.Guard` applies the same signals step by step:

```python
guard = Guard(idle=12, repeats=4)
reason = guard.observe(step)   # a spendtrace.model.Step; returns why to stop, or None
```

`spendtrace replay` runs it over finished sessions and reports what stopping would have saved and,
with scores per step, what it would have cost in score.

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

Prices are in `spendtrace/prices.py` (OpenAI models, and eight models at Amazon Bedrock prices). A model that is not listed is reported in tokens with no
cost; add it with `--prices file.json`.

## Example

`examples/` holds one agent rebuilding a 111,000-line library in 225 calls for $36.44, as two log
files. `examples/report.md` is the output: $6.51 (18%) showed no change in the logs, and a further
$3.21 is listed for review.

## What it cannot see

- **Wrong work, without an outcome.** A session that writes new files every step and produces
  nothing usable shows no log finding. In `results/`, one session scored 28% at step 7, kept
  writing for 80 more calls and ended at 0%; only `--outcomes` shows that.
- **Useful steps without writes.** Reading and testing before the last write is never flagged;
  a final verification pass longer than 5 steps is.
- **Agents without ids.** In the `rounds` format, agents that share a prompt and run side by side
  cannot be separated, so use it for single-agent traces.

## Tests

```
python3 -m pytest -q
```
