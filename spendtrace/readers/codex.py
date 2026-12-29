"""Codex CLI session files (~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl).

Each model response ends with a `token_usage_record` row (older versions: a `token_count` event)
carrying that response's tokens; the tool calls it made are the `response_item` rows before it.
`input_tokens` includes cached tokens, which are split out here.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from .. import prices
from ..model import OTHER, RUN, Action, Session, Step, digest, unknown_tool
from . import shell, wrappers
from .streams import logical_path, open_log
from .claude_code import _time

SHELL_TOOLS = {"exec_command", "shell", "local_shell", "container.exec", "shell_command"}


def _call(payload: dict, helpers: dict[str, str]) -> list[Action]:
    name = payload.get("name") or payload.get("type", "")
    raw = payload.get("arguments") or payload.get("input") or ""
    if payload.get("type") == "local_shell_call":
        name, raw = "shell", json.dumps(payload.get("action") or {})
    if name.startswith(("functions.", "container.", "mcp__node_repl.", "mcp__cua_repl.")):
        name = name.rsplit(".", 1)[-1]
    if isinstance(raw, dict):
        args, raw = raw, json.dumps(raw, sort_keys=True)
    else:
        try:
            args = json.loads(raw)
        except (ValueError, TypeError):
            args = {}
        if not isinstance(args, dict):
            args = {}
    if name in {"wait", "wait_agent", "sleep", "list_agents"} or (
        name == "write_stdin" and args.get("chars", "") == ""
    ):
        return [Action(RUN, "monitoring", digest(raw))]
    if name == "apply_patch":
        patch = args.get("patch") or args.get("input") or raw
        return shell.actions("*** Begin Patch\n" + str(patch))
    direct = args.get("cmd") or args.get("command")
    if name in {"exec", "js"} and not direct:
        code = args.get("code") or args.get("input") or raw
        if isinstance(code, str):
            actions = wrappers.actions(code, helpers)
            if actions:
                return actions
            if name == "js" or any(x in code for x in ("tools.", "load(", "=>", "await ", "store(")):
                return [Action(OTHER, name, digest(code))]
    if name in SHELL_TOOLS or name in {"exec", "js"}:
        command = direct or raw
        if isinstance(command, list):  # ["bash", "-lc", "..."]
            command = command[-1] if command[:1] in (["bash"], ["/bin/bash"], ["sh"], ["zsh"]) else " ".join(map(str, command))
        return shell.actions(str(command))
    return [Action(OTHER, name, digest(raw if isinstance(raw, str) else json.dumps(raw)))]


_META = re.compile(r"(?m)^(?:Chunk ID: [\w-]+|Wall time:? [\d.]+ seconds|Original token count: \d+)\n")
_TEST_COMMAND = re.compile(r"\b(?:pytest|unittest|cargo test|go test|npm test|vitest|jest|pnpm test)\b")
_TEST_RESULT = re.compile(r"\b(?:\d+ passed|\d+ failed|Ran \d+ tests?|test result: (?:ok|FAILED)|Test Suites:)\b")


def _fingerprint(payload: dict) -> str:
    raw = payload.get("arguments") or payload.get("input") or payload.get("action")
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            pass
    if isinstance(raw, dict) and "code" in raw:
        raw = {k: v for k, v in raw.items() if k != "title"}
    return digest(json.dumps([payload.get("name"), raw], sort_keys=True))


def _result(value) -> str:
    if isinstance(value, list):
        value = "\n".join(b.get("text", "") if isinstance(b, dict) and b.get("type") == "input_text"
                          else json.dumps(b, sort_keys=True) for b in value)
    return _META.sub("", value) if isinstance(value, str) else json.dumps(value, sort_keys=True)


def _events(path: Path):
    # Keep only events used for accounting. A rollout can expand to gigabytes
    # of assistant text, images, reasoning and repeated context.
    with open_log(path) as stream:
        for line in stream:
            if not line.strip():
                continue
            row = json.loads(line)
            kind, p = row.get("type"), row.get("payload")
            if not isinstance(p, dict):
                continue
            if kind == "turn_context":
                row["payload"] = {"model": p.get("model"), "turn_id": p.get("turn_id")}
            elif kind == "response_item" and p.get("type") == "message" and p.get("role") == "user":
                row["payload"] = {"type": "message", "role": "user"}
            elif kind == "event_msg" and p.get("type") == "user_message":
                row["payload"] = {"type": "user_message"}
            elif not (kind == "token_usage_record"
                      or (kind == "event_msg" and p.get("type") == "token_count")
                      or (kind == "response_item" and p.get("type") in {
                          "function_call", "custom_tool_call", "local_shell_call",
                          "function_call_output", "custom_tool_call_output"})):
                continue
            yield row


def read(path: Path, price_table=None, **_) -> Session:
    table = price_table or prices.PRICES
    # Results usually arrive after the usage row. Join by call id, never by proximity.
    results = {}
    rows = []
    for row in _events(path):
        p = row["payload"]
        if (row.get("type") == "response_item" and isinstance(p, dict) and p.get("call_id")
                and p.get("type") in {"function_call_output", "custom_tool_call_output"}):
            text = _result(p.get("output"))
            results[p["call_id"]] = (
                digest(text), bool(_TEST_RESULT.search(text)),
                bool(re.match(r"Process exited with code [1-9]\d*\b", text.strip())),
                unknown_tool(text),
            )
        else:
            rows.append(row)
    records = any(r.get("type") == "token_usage_record" for r in rows)
    failures = []
    fingerprints = []
    steps: list[Step] = []
    pending: list[Action] = []
    helpers: dict[str, str] = {}
    model, last_total = "", None
    new_request = False
    turn_id = context_turn = None
    for row in rows:
        kind, payload = row.get("type"), row.get("payload")
        if not isinstance(payload, dict):
            continue
        if ((kind == "response_item" and payload.get("type") == "message" and payload.get("role") == "user")
                or (kind == "event_msg" and payload.get("type") == "user_message")):
            new_request = bool(steps)
            pending = []
            failures = []
            fingerprints = []
        if kind == "turn_context":
            context_turn = payload.get("turn_id")
            model = payload.get("model") or model
        elif kind == "response_item" and payload.get("type") in ("function_call", "custom_tool_call", "local_shell_call"):
            actions = _call(payload, helpers)
            result, tested, failed, unknown = results.get(payload.get("call_id"), ("", False, False, ""))
            unavailable = bool(unknown and unknown == payload.get("name") and len(actions) == 1
                               and actions[0].kind == OTHER)
            failures.append((failed or unavailable, unavailable))
            fingerprints.append((_fingerprint(payload), result))
            # A test summary corroborates wrapped commands with setup or cleanup.
            code = payload.get("input") or payload.get("arguments") or ""
            if (tested and isinstance(code, str) and _TEST_COMMAND.search(code)
                    and not any(a.kind == "write" for a in actions)):
                actions = [Action(RUN, "validation", digest(code))]
            pending += actions
        usage = None
        if kind == "token_usage_record":
            usage, model = payload.get("usage"), payload.get("model") or model
        elif not records and kind == "event_msg" and payload.get("type") == "token_count":
            info = payload.get("info") or {}
            # The event repeats without a new response; only a changed running total is a new call.
            if info.get("total_token_usage") != last_total:
                last_total, usage = info.get("total_token_usage"), info.get("last_token_usage")
        if not usage:
            continue
        current = payload.get("turn_id") or context_turn
        if current and turn_id and current != turn_id:
            new_request = True
        turn_id = current or turn_id
        cached = usage.get("cached_input_tokens", 0)
        step = Step(index=len(steps), t=_time(row.get("timestamp")), model=model,
                    in_tokens=max(usage.get("input_tokens", 0) - cached, 0), out_tokens=usage.get("output_tokens", 0),
                    cache_read_tokens=cached, cache_write_tokens=usage.get("cache_write_input_tokens", 0), actions=pending, follow_up=new_request)
        new_request = False
        if fingerprints:
            step.failed = all(failed for failed, _ in failures)
            step.unavailable = len(failures) == 1 and failures[0][1]
            failures = []
            step.repeat_key = digest(json.dumps(fingerprints))
            fingerprints = []
        step.usd = prices.cost(table, model, step.in_tokens, step.out_tokens, step.cache_read_tokens, step.cache_write_tokens)
        steps.append(step)
        pending = []
    return Session(logical_path(path).stem, steps)
