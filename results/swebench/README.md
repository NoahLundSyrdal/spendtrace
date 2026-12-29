# SWE-bench Verified

Spendtrace 0.2.6 analyzed the public [Claude Sonnet 4.5 high run](https://github.com/SWE-bench/experiments/tree/40f164d5b8f1d249bf95a6df8b74b577fd8e519d/evaluation/verified/20260217_mini-v2.0.0_claude-4-5-sonnet-high) from mini-SWE-agent 2.0.0. The 500 tasks cover 12 open-source projects. These were benchmark runs, independent of the projects' maintainers.

[Project totals](projects.csv) · [All 500 tasks](tasks.csv)

| Measure | Result |
|---|---:|
| Resolved | 357 of 500 |
| Reported API calls | 24,150 |
| Recorded assistant messages | 24,143 |
| Recorded cost | $328.95 |
| Cost of unresolved tasks | $122.35 |
| Flagged for possible waste | $0.00 |
| For review | $24.73 |
| Recognized validation | $37.38 |
| Recognized monitoring | $1.49 |

The adapter uses the costs recorded by the agent. It checks every session total against the published figures. Seven calls have no corresponding assistant message, so no actions are inferred for them. Tool results are matched by call ID. The adapter reads command text without executing it.

The $122.35 overlaps the activity categories. Unresolved tasks can include useful work. This dataset gives a final result per task and cannot measure per-step precision or recall. Zero flags leaves open the possibility of missed waste. See the [scored benchmark](../measure.md) for a step-level comparison.

In 0.2.5, three sessions triggered $0.20 in loop flags. Django and Requests ran Python test scripts after changes. Sphinx rebuilt HTML with a different configuration and checked the links again. These cases informed the 0.2.6 changes, so this is a regression check on known examples.

## Reproduce from the repository root

Use Python 3.10+ and curl. The download is about 300 MB. This runs offline analysis after fetching the data and requires no model credentials.

```sh
python3 -m venv build/venv-swe
build/venv-swe/bin/python -m pip install spendtrace-cli==0.2.6
root="$PWD"
mkdir -p build/swebench
cd build/swebench
"$root/build/venv-swe/bin/python" "$root/bench/swebench/fetch.py"
"$root/build/venv-swe/bin/python" "$root/bench/swebench/measure.py"
diff "$root/results/swebench/projects.csv" projects.csv
diff "$root/results/swebench/tasks.csv" tasks.csv
```
