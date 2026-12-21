"""Claude Code session transcripts (~/.claude/projects/<project>/<session>.jsonl).

One assistant message is written as several lines, one per content block, each repeating the
same `usage`. Lines are merged by message id so tokens are counted once.
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from .. import prices
from ..model import OTHER, READ, WRITE, Action, Session, Step, digest, unknown_tool
from . import shell

WRITE_TOOLS = {"Write", "Edit", "MultiEdit", "NotebookEdit"}
READ_TOOLS = {"Read", "Grep", "Glob", "LS", "WebFetch", "WebSearch"}
RUN_TOOLS = {"Bash"}


def _actions(block: dict) -> list[Action]:
    name, inp = block.get("name", ""), block.get("input") or {}
    body = json.dumps(inp, sort_keys=True)
    if name in WRITE_TOOLS:
        return [Action(WRITE, inp.get("file_path") or inp.get("notebook_path", ""), digest(body))]
    if name in RUN_TOOLS:
        return shell.actions(str(inp.get("command", body)))
    if name in READ_TOOLS:
        return [Action(READ, inp.get("file_path") or inp.get("path") or name, digest(body))]
    return [Action(OTHER, name, digest(body))]


def _time(stamp: str | None) -> float:
    if not stamp:
        return 0.0
    try:
        return datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def read(path: Path, price_table=None, **_) -> Session:
    table = price_table or prices.PRICES
    merged: dict[str, Step] = {}
    hour: dict[str, int] = {}  # cache writes kept for an hour cost twice the input price, not 1.25 times
    calls = {}
    results = {}
    new_request = False
    for n, line in enumerate(open(path)):
        if not line.strip():
            continue
        row = json.loads(line)
        msg = row.get("message")
        if row.get("type") == "user" and isinstance(msg, dict) and not row.get("isMeta"):
            content = msg.get("content")
            if isinstance(content, list):
                for block in content:
                    if isinstance(block, dict) and block.get("type") == "tool_result" and block.get("tool_use_id"):
                        body = digest(json.dumps(block.get("content"), sort_keys=True))
                        unknown = unknown_tool(block.get("content"))
                        results[block["tool_use_id"]] = (bool(block.get("is_error")), body, unknown)
            if (isinstance(content, str) and content.strip()) or (
                isinstance(content, list) and any(isinstance(b, dict) and b.get("type") == "text" for b in content)
            ):
                new_request = bool(merged)
        if row.get("type") != "assistant" or not isinstance(msg, dict):
            continue
        if row.get("isApiErrorMessage") or msg.get("model") == "<synthetic>":  # written by the client, not a model call
            continue
        key = msg.get("id") or f"line-{n}"
        step = merged.get(key)
        if step is None:
            u = msg.get("usage") or {}
            step = merged[key] = Step(
                index=len(merged), follow_up=new_request,
                t=_time(row.get("timestamp")),
                agent="subagent" if row.get("isSidechain") else "main",
                model=msg.get("model", ""),
                in_tokens=u.get("input_tokens", 0),
                out_tokens=u.get("output_tokens", 0),
                cache_read_tokens=u.get("cache_read_input_tokens", 0),
                cache_write_tokens=u.get("cache_creation_input_tokens", 0),
            )
            new_request = False
            hour[key] = (u.get("cache_creation") or {}).get("ephemeral_1h_input_tokens", 0)
        else:  # later lines of a streamed message carry the final output count
            step.out_tokens = max(step.out_tokens, (msg.get("usage") or {}).get("output_tokens", 0))
        content = msg.get("content")
        for block in content if isinstance(content, list) else []:
            if isinstance(block, dict) and block.get("type") == "tool_use":
                step.actions += _actions(block)
                calls.setdefault(key, []).append(block.get("id"))
    steps = list(merged.values())
    for key, s in merged.items():
        ids = calls.get(key, [])
        if ids and all(cid in results for cid in ids):
            s.failed = all(results[cid][0] for cid in ids)
            if s.failed and len(ids) == len(s.actions) == 1 and s.actions[0].kind == OTHER:
                s.unavailable = bool(results[ids[0]][2] and results[ids[0]][2] == s.actions[0].target)
            s.repeat_key = digest(json.dumps([[a.digest for a in s.actions], [results[cid][:2] for cid in ids]]))
        long = min(hour[key], s.cache_write_tokens)
        s.usd = prices.cost(table, s.model, s.in_tokens, s.out_tokens, s.cache_read_tokens, s.cache_write_tokens - long)
        if s.usd is not None and long:
            s.usd += long * 2 * prices.lookup(table, s.model)["in"] / 1e6
    return Session(path.stem, steps)
