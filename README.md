# spendtrace

Shows how much of your AI coding agent bill bought nothing. It reads the session logs that Claude
Code and Codex already keep on your machine and reports the calls made after the work stopped
changing: after the last file was written, repeating commands already run, or after the task was
marked finished. Nothing is uploaded; it has no dependencies and makes no network calls.

Not for you if you want a billing dashboard: it prices tokens at list price, so on a subscription
plan the dollar figures are what the same calls would cost through the API, not what you paid.

## Quickstart

Use Python 3.10 or newer in a fresh virtual environment. This distribution is called
`spendtrace-cli` and installs the `spendtrace` command. The PyPI package named
`spendtrace` belongs to a different project.

```
pip install spendtrace-cli
spendtrace
```

With no arguments it reads `~/.claude/projects`, `~/.codex/sessions` and
`~/.codex/archived_sessions`. It counts calls in the last 30 days using each call's timestamp.
Only undated calls fall back to the file modification time. Use `--days 0` for all history.
Explicit paths default to all history unless you specify `--days`.

It prints a report like this (from `examples/`, one agent rebuilding a library in 225 calls):

```
**$6.51 of $36.44 (18%) showed no change in the logs**, across 2 session(s).

| Session | Spend | No change | Share | Steps | To review |
|---|---:|---:|---:|---:|---:|
| networkx-single-rounds-121-225.steps | $16.19 | $3.32 | 21% | 23 of 105 | $3.21 |
| networkx-single-rounds-1-120.steps | $20.25 | $3.18 | 16% | 22 of 120 | $0.00 |
```

To try it without any logs of your own, clone the repo and run `spendtrace examples/`.

More:

```
spendtrace --html report.html                    # also a page with one bar per session
spendtrace --days 7                              # only the last week
spendtrace path/to/logs/                         # any file or folder of logs
spendtrace replay                                # what stopping idle sessions early would have saved
spendtrace logs/ --outcomes outcomes.jsonl       # set spend against test results, see Outcomes
spendtrace --json                                # the report as JSON
spendtrace convert path/to/logs --out out/       # rewrite logs in the common step format
```

```mermaid
flowchart LR
    Logs["session logs (*.jsonl)"] --> Readers["readers: claude-code, codex, rounds, steps"]
    Prices["prices.json + --prices"] --> Readers
    Readers --> Detect["detect: after_done, dead_end, loop, stall"]
    Outcomes["--outcomes (optional)"] --> Report
    Detect --> Report["report: Markdown, JSON, HTML"]
    Readers --> Guard["guard: stop rule, replay"]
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
| `claude-code` | Claude Code session transcripts, `~/.claude/projects` | tested on a hand-made sample and on real transcripts that hold only client error rows; not yet on a real priced session |
| `codex` | Codex CLI rollout files, `~/.codex/sessions` | tested on two real sessions from Codex CLI 0.179 |

Claude Code's `Bash` tool and Codex's shell tool change files through commands. `apply_patch`,
output redirects, `tee` and `sed -i` are counted as file writes; a script or formatter that changes
files is seen as a plain command.

Codex's `exec` and `js` wrappers are inspected as text. Spendtrace recognizes literal shell
commands, patches, common JavaScript file operations and simple stored command helpers.
It never executes the logged code. Dynamic commands and external work such as deployment
or browser actions can be missed. Review flagged calls before treating them as savings.

Prices are per million tokens at list price: `spendtrace/prices.json` holds Anthropic and OpenAI
models (from LiteLLM's price table, regenerate with `python tools/update_prices.py`), and
`spendtrace/prices.py` adds eight models at Amazon Bedrock prices.

For GPT-6.3 Astra, GPT-6.2 Astra and Sol, GPT-6.1 Terra and GPT-6 Luna, requests above
272,000 input tokens including cached tokens use [OpenAI standard long-context rates](https://developers.openai.com/api/docs/pricing)
for the whole request. Custom prices are used as supplied.

For supported Claude models, regional Bedrock profiles such as
`us.anthropic.claude-haiku-4-5-20251001-v1:0` use the regional standard rates for input,
output, cache reads and writes. These are 10% above global rates. Global profiles and
plain Claude names use the base rates. If a log omits the region, spendtrace cannot infer it.
To override a price, use `--prices file.json` with the full profile ID or model name.
The most specific match wins. Unlisted models appear in the report with zero cost.

```
{"my-model": {"in": 2.0, "out": 10.0, "cache_read": 0.2, "cache_write": 2.5}}
```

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
scripts/check.sh
```

It runs the tests, builds the wheel, installs it in a fresh environment and runs the installed
command on a sample log. `python3 -m pytest -q` runs the tests alone.

## License

MIT, see `LICENSE`. `spendtrace/prices.json` is derived from LiteLLM's price table (MIT).
