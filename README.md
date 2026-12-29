# spendtrace

Spendtrace reads local Claude Code and Codex logs and estimates API list costs.
It flags possible repeated work, separates monitoring and validation, and starts a
fresh analysis when you ask for a follow-up. Analysis runs locally without network calls. Subscription bills and actual savings can differ from these estimates.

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

Codex `.jsonl.zst` logs are read directly in both session folders and when named
explicitly. Python 3.14+ uses the standard library. Pip installs `backports.zstd`
on Python 3.10–3.13. No external decompressor or temporary log copy is needed.
If a plain file and its compressed copy share a path apart from `.zst`, directory
scans prefer the plain file. A damaged archive produces a warning during a scan
and an error if explicitly requested.

It prints a report like this (from `examples/`, one agent rebuilding a library in 225 calls):

```
**$2.87 of $36.44 (8%) flagged for possible waste**, across 2 session(s).

Review $6.72 · Monitoring $0.00 · Validation $0.00 · Follow-up starts outside checks and waits $0.00

| Session | Spend | Flagged | Share | Steps | To review |
|---|---:|---:|---:|---:|---:|
| networkx-single-rounds-1-120.steps | $20.25 | $1.66 | 8% | 12 of 120 | $1.39 |
| networkx-single-rounds-121-225.steps | $16.19 | $1.21 | 7% | 9 of 105 | $5.32 |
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

![Spendtrace reads logs and prices, detects activity for reports, and replays stop rules. Both paths accept optional outcomes.](https://raw.githubusercontent.com/NoahLundSyrdal/spendtrace/main/docs/pipeline.svg)

## Measured on 52 sessions

`results/` holds 52 coding-agent sessions run for this purpose: six models on Amazon Bedrock, six
Python libraries with function bodies removed, up to 100 calls or $2 each, $72.09 in total. The
hidden tests were run after every model call, so each step has a score the agent never saw.

- **34% of spend ($24.65) came after the session had reached its best score.** 18 of the 52
  sessions ended below their own best.
- **The log-only detector flags $1.16 and puts $11.91 in review.** Of the flagged spend,
  $1.04 came after the best score (90.3% precision, 4.2% recall). This misses most spending
  after the best score. The score is a proxy for progress and can miss useful checks.
- **Stopping after 12 steps without new file content** would have saved 15% of spend
  and lowered the mean score from 49.2% to 48.0%. At 16 steps the savings fall to 7%
  and the mean score reaches 48.2%.

For single tool calls in `steps.jsonl`, the reader can recover shell activity, exit status
and unknown-tool errors from a sibling `transcript.jsonl` when the index and command hash match.
This lets the benchmark recognize checks, waits and shell edits. The detector never
reads hidden scores.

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

## SWE-bench Verified

The [second benchmark](https://github.com/NoahLundSyrdal/spendtrace/tree/main/results/swebench)
covers 500 Claude Sonnet 4.5 runs on Django, Requests, pytest and nine other projects.
Spendtrace matched all $328.95 in recorded costs. It identified $37.38 of validation,
put $24.73 in review and flagged $0.00. Final task results alone cannot tell us how
much spending was avoidable. The linked report includes per-task data and rerun instructions.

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

Each model call is one step. The detector resets its history at each subsequent
user request or Codex turn change. A tool result alone does not start a request.
The stop rule also resets, and replay excludes later requests from its savings.

| Finding | Meaning | Treatment |
|---|---|---|
| `monitoring` | Recognized waits, empty process polls and status checks | Activity |
| `validation` | Recognized tests, builds, lint or verification commands | Activity |
| `follow_up` | First response to a subsequent request, unless classified above | Activity |
| `after_done` | Other calls after the log marked the request finished | Flag |
| `loop` | At least 3 consecutive calls repeating earlier actions in the request | Flag |
| `retry` | Repeated failures or interrupted repeats after the last edit | Flag |
| `dead_end` | At least 5 remaining calls after the last detected edit in the request | Review |
| `stall` | At least 10 remaining calls between detected edits | Review |

A retry finding needs at least three failed attempts at the same command or failed
tool type. It excludes the first failure. Before a later edit, failures must be
consecutive. After the last edit, three repeats among at least five tool calls
also qualify even when separated by other work. Only the repeated calls count.
Recognized checks, waits and follow-up starts are excluded. An opaque tool call
immediately after waiting may be polling an external service such as AWS.
It does not count toward interrupted retries based only on repetition. Explicit
failures still count.

When a tool is explicitly unavailable after the last edit or in a request with
no edits, changing its arguments still counts as a retry. For failed single-file
`grep` and `rg` searches, the detector groups variants that change line numbers,
context flags or a leading `^` in the pattern. A successful search resets the
group. Simple searches of `.log`, `.out` and `.jsonl` files count as monitoring.
Quiet searches and tests wrapped in `timeout` count as validation.

Every call belongs to at most one finding. JSON reports separate `monitoring_usd`,
`validation_usd`, `follow_up_usd`, `review_usd` and `wasted_usd` (possible waste).
`follow_up_count` includes requests that began with a check or wait. The dollar
figure for follow-ups covers only the first response outside those two categories.
Older converted logs may lack these signals. Rerun against the original logs for best results.

A changed file or a revert resets repeat history for that agent. Rewriting the same
content still counts as a repeat. Direct Python test scripts such as `python test_api.py`
and `python tests/runtests.py` count as validation.

Ordinary Codex repeats require matching tool arguments and, when recorded, matching results
after removing timing and chunk metadata. Recognition is heuristic. A useful retry
may produce identical output, and a changing timestamp may hide a repeated check.

## Log formats

| Format | Source | Status |
|---|---|---|
| `steps` | spendtrace's own: one step per line, see `spendtrace/model.py` | tested |
| `rounds` | traces with one JSON reply per call (`files`, `check`, `done`) plus a ledger of priced calls | tested on 110 real single-agent sessions |
| `claude-code` | Claude Code session transcripts, `~/.claude/projects` | tested on a hand-made sample and on real transcripts that hold only client error rows; not yet on a real priced session |
| `codex` | Codex CLI rollout files, plain or Zstandard compressed | tested on two real sessions from Codex CLI 0.179 |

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
files. The sample report in `examples/report.md` flags $2.87 (8%) and lists $6.72 for review.

## What it cannot see

- **Wrong work, without an outcome.** A session that writes new files every step and produces
  nothing usable shows no log finding. In `results/`, one session scored 28% at step 7, kept
  writing for 80 more calls and ended at 0%; only `--outcomes` shows that.
- **Useful steps without writes.** Some checks run through scripts or remote tools
  that the detector cannot recognize. A long gap between edits can be legitimate work.
- **Agents without ids.** In the `rounds` format, agents that share a prompt and run side by side
  cannot be separated, so use it for single-agent traces.

## Tests

```
scripts/check.sh
```

It runs the tests, builds the wheel, installs it in a fresh environment and runs the installed
command on a sample log. Install the checkout with `python3 -m pip install -e . pytest`
before running `python3 -m pytest -q` directly.

## License

MIT, see `LICENSE`. `spendtrace/prices.json` is derived from LiteLLM's price table (MIT).
