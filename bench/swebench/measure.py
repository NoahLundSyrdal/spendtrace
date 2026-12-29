"""Analyze downloaded mini-SWE-agent trajectories with the installed spendtrace."""

import csv
import json
import math
from collections import Counter, defaultdict
from pathlib import Path

from spendtrace import detect, prices, report
from spendtrace.model import Session, Step, digest
from spendtrace.readers import shell


def convert(data):
    results = {
        m["tool_call_id"]: m["extra"] for m in data["messages"] if m["role"] == "tool"
    }
    steps = []
    for message in data["messages"]:
        if message["role"] != "assistant":
            continue
        extra = message["extra"]
        response = extra["response"]
        usage = response["usage"]
        read = usage.get("cache_read_input_tokens") or 0
        write = usage.get("cache_creation_input_tokens") or 0
        step = Step(
            len(steps),
            model=response["model"],
            usd=extra["cost"],
            in_tokens=usage["prompt_tokens"] - read - write,
            cache_read_tokens=read,
            cache_write_tokens=write,
            out_tokens=usage["completion_tokens"],
        )
        if step.in_tokens < 0:
            raise ValueError("Invalid cache counts")
        keys, errors = [], []
        for action in extra.get("actions", []):
            command = action["command"]
            result = results.get(action["tool_call_id"], {})
            step.actions.extend(shell.actions(command))
            keys.append((command, result.get("returncode"), result.get("raw_output")))
            errors.append(result.get("returncode") not in (None, 0))
        if keys:
            step.repeat_key = digest(json.dumps(keys))
            step.failed = all(errors)
        steps.append(step)
    return Session(data["instance_id"], steps)


def main():
    scores = json.loads(Path("scores.json").read_bytes())
    if len(scores) != 500:
        raise ValueError("Expected 500 tasks")
    projects = defaultdict(Counter)
    details = {}
    for key, score in sorted(scores.items()):
        if Path(key).name != key:
            raise ValueError(key)
        session = convert(json.loads(Path("raw", key + ".json").read_bytes()))
        if session.name != key or not math.isclose(
            session.usd, score["cost"], abs_tol=1e-7
        ):
            raise ValueError(f"Task or cost mismatch for {key}")
        findings = detect.analyse(session)
        row = report.summarise(
            session, findings, detect.profile(session, prices.PRICES)
        )
        counts = dict(
            tasks=1,
            resolved=int(score["resolved"]),
            api_calls=score["api_calls"],
            assistant_steps=len(session.steps),
            cost_usd=session.usd,
            unresolved_cost_usd=0 if score["resolved"] else session.usd,
            flagged_usd=row["wasted_usd"],
            review_usd=row["review_usd"],
            validation_usd=row["validation_usd"],
            monitoring_usd=row["monitoring_usd"],
        )
        projects[key.rsplit("-", 1)[0]].update(counts)
        details[key] = counts
    projects["All"] = sum(projects.values(), Counter())
    for name, rows in (("tasks", details), ("projects", projects)):
        with Path(name + ".csv").open("w", newline="") as stream:
            writer = csv.writer(stream, lineterminator="\n")
            writer.writerow([name[:-1], *counts])
            for label, row in rows.items():
                writer.writerow([label, *(round(row[k], 9) for k in counts)])
    print(projects["All"])


if __name__ == "__main__":
    main()
