"""spendtrace's own format: one Step per line. Convert any other log to this to analyse it."""
from __future__ import annotations

import json
import re
from pathlib import Path

from .. import prices
from ..model import OTHER, RUN, Session, Step, digest, unknown_tool
from . import shell


def _restore_commands(path: Path, steps: list[Step]) -> None:
    """Recover shell purposes and exit status from paired tool logs, never scores."""
    transcript = path.with_name("transcript.jsonl")
    if path.name != "steps.jsonl" or not transcript.is_file():
        return
    try:
        with transcript.open() as stream:
            for step, line in zip(steps, stream):
                if len(step.actions) != 1:
                    continue
                action = step.actions[0]
                if action.kind != OTHER and (action.kind != RUN or action.target != "bash"):
                    continue
                try:
                    row = json.loads(line)
                    call, = row["calls"]
                    result, = row["results"]
                    if action.kind == OTHER:
                        if (row["index"] == step.index and call["name"] == action.target
                                and action.target and unknown_tool(result) == action.target
                                and digest(json.dumps(call["input"], sort_keys=True)) == action.digest):
                            step.failed = step.unavailable = True
                        continue
                    cmd = call["input"]["command"]
                    if (row["index"] != step.index or call["name"] != "bash"
                            or not isinstance(cmd, str) or digest(cmd) != action.digest
                            or not isinstance(result, str)):
                        continue
                except (ValueError, KeyError, TypeError):
                    continue
                step.actions = shell.actions(cmd)
                step.repeat_key = digest(cmd + "\0" + result)
                status = result.split("\n")[-1]
                if re.fullmatch(r"\[exit -?[1-9][0-9]*\]", status):
                    step.failed = True
    except (OSError, UnicodeError):
        return


def read(path: Path, price_table=None, **_) -> Session:
    table = price_table or prices.PRICES
    out = []
    for line in open(path):
        if line.strip():
            s = Step.from_dict(json.loads(line))
            if s.usd is None:
                s.usd = prices.cost(table, s.model, s.in_tokens, s.out_tokens, s.cache_read_tokens, s.cache_write_tokens)
            out.append(s)
    _restore_commands(path, out)
    return Session(path.stem, out)
