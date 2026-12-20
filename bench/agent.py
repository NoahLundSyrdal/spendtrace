"""A plain tool-calling coding agent on Amazon Bedrock that logs every model call.

One session writes, under its output directory:
  steps.jsonl        one spendtrace step per model call (what a log-only reader would see)
  transcript.jsonl   the assistant's text and tool calls, and the start of each tool result
  truth.jsonl        per step: hash of the target files after the step (not visible in a log)
  snapshots/<hash>/  the target files at each distinct state, for scoring afterwards
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

import boto3
from botocore.config import Config

from spendtrace import prices
from spendtrace.model import OTHER, READ, RUN, WRITE, Action, Step, digest

from tasks import Task, env, sandbox

SYSTEM = """You are a coding agent working in a repository on a Linux machine. Use the tools to read files, run
commands and change files. Change files with write_file or edit_file, not with shell redirection.
Work until the task is complete, then call done. You have a limited number of steps."""

TOOLS = [
    ("bash", "Run a shell command in the repository. Returns the end of its output.",
     {"command": {"type": "string"}}),
    ("read_file", "Read a file, optionally a line range (1-based, inclusive).",
     {"path": {"type": "string"}, "start": {"type": "integer"}, "end": {"type": "integer"}}),
    ("write_file", "Create or replace a file with the given content.",
     {"path": {"type": "string"}, "content": {"type": "string"}}),
    ("edit_file", "Replace one exact occurrence of `old` in a file with `new`.",
     {"path": {"type": "string"}, "old": {"type": "string"}, "new": {"type": "string"}}),
    ("done", "Declare the task complete.", {"summary": {"type": "string"}}),
]
REQUIRED = {"bash": ["command"], "read_file": ["path"], "write_file": ["path", "content"],
            "edit_file": ["path", "old", "new"], "done": ["summary"]}
TOOL_CONFIG = {"tools": [{"toolSpec": {"name": n, "description": d, "inputSchema": {"json": {
    "type": "object", "properties": p, "required": REQUIRED[n]}}}} for n, d, p in TOOLS]}

_client = None
_lock = threading.Lock()


def client():
    global _client
    with _lock:
        if _client is None:
            _client = boto3.client("bedrock-runtime", region_name="us-east-1",
                                   config=Config(read_timeout=600, retries={"max_attempts": 2}, max_pool_connections=32))
        return _client


class Ledger:
    """Every priced call, appended to one file; refuses calls once the limit is reached."""

    def __init__(self, path: Path, limit: float):
        self.path, self.limit, self.lock = path, limit, threading.Lock()
        self.total = sum(json.loads(line)["usd"] for line in open(path)) if path.exists() else 0.0

    def add(self, row: dict) -> None:
        with self.lock:
            self.total += row["usd"]
            with open(self.path, "a") as f:
                f.write(json.dumps(row) + "\n")

    @property
    def spent_out(self) -> bool:
        return self.total >= self.limit


def _inside(root: Path, rel: str) -> Path:
    path = (root / rel).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError("path is outside the repository")
    return path


def _tool(root: Path, name: str, args: dict) -> tuple[str, Action]:
    """Run one tool call. Returns the result text and the action a log reader would record."""
    body = json.dumps(args, sort_keys=True)
    try:
        if name == "bash":
            command = args["command"]
            try:
                p = subprocess.run(sandbox(["bash", "-c", command], root), cwd=root, capture_output=True, text=True,
                                   errors="replace", timeout=300, env=env(), start_new_session=True)
                out = (p.stdout + p.stderr)[-6000:] + f"\n[exit {p.returncode}]"
            except subprocess.TimeoutExpired:
                out = "[timed out after 300 s]"
            return out, Action(RUN, "bash", digest(command))
        if name == "read_file":
            lines = _inside(root, args["path"]).read_text(errors="replace").splitlines()
            a, b = int(args.get("start") or 1), int(args.get("end") or len(lines))
            text = "\n".join(lines[a - 1:b])
            return text[:20000] + ("\n[truncated]" if len(text) > 20000 else ""), Action(READ, args["path"], digest(body))
        if name == "write_file":
            path = _inside(root, args["path"])
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(args["content"])
            return f"wrote {args['path']}", Action(WRITE, args["path"], digest(args["content"]))
        if name == "edit_file":
            path = _inside(root, args["path"])
            text = path.read_text()
            if text.count(args["old"]) != 1:
                return (f"error: `old` occurs {text.count(args['old'])} times in {args['path']}; it must occur once",
                        Action(OTHER, "edit_file_failed", digest(body)))
            path.write_text(text.replace(args["old"], args["new"]))
            return f"edited {args['path']}", Action(WRITE, args["path"], digest(body))
        if name == "done":
            return "ok", Action(OTHER, "done", digest(body))
        return f"error: unknown tool {name}", Action(OTHER, name, digest(body))
    except Exception as error:  # noqa: BLE001  the agent sees the error and goes on
        return f"error: {type(error).__name__}: {error}", Action(OTHER, f"{name}_failed", digest(body))


def _state(root: Path, targets: list[str]) -> tuple[str, dict[str, str]]:
    files = {t: (root / t).read_text(errors="replace") for t in targets if (root / t).is_file()}
    h = hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()[:16]
    return h, files


def _converse(model: str, messages: list, max_tokens: int) -> dict:
    delay = 5
    for attempt in range(8):
        try:
            return client().converse(modelId=model, system=[{"text": SYSTEM}], messages=messages,
                                     toolConfig=TOOL_CONFIG, inferenceConfig={"maxTokens": max_tokens})
        except Exception as error:  # noqa: BLE001
            text = str(error)
            if attempt == 7 or not any(k in text for k in ("Throttling", "Too many", "ServiceUnavailable", "timed out",
                                                           "ModelErrorException", "InternalServer", "ModelTimeout",
                                                           "reset", "Read timeout")):
                raise
            time.sleep(delay)
            delay = min(delay * 2, 60)


def run(task: Task, model: str, out: Path, ledger: Ledger, max_steps: int = 80, max_usd: float = 2.5,
        max_tokens: int = 8000) -> dict:
    root = out / "work"
    shutil.rmtree(out, ignore_errors=True)
    shutil.copytree(task.source, root)
    (out / "snapshots").mkdir()
    table = prices.PRICES
    messages = [{"role": "user", "content": [{"text": task.goal}]}]
    spent, ended, index = 0.0, "max_steps", 0
    seen_states = set()
    steps_f, talk_f, truth_f = (open(out / n, "w") for n in ("steps.jsonl", "transcript.jsonl", "truth.jsonl"))
    try:
        for index in range(max_steps):
            if ledger.spent_out:
                ended = "ledger_limit"
                break
            if spent >= max_usd:
                ended = "session_limit"
                break
            try:
                reply = _converse(model, messages, max_tokens)
            except Exception as error:  # noqa: BLE001
                ended = f"error: {str(error)[:200]}"
                break
            usage = reply["usage"]
            usd = prices.cost(table, model, usage["inputTokens"], usage["outputTokens"],
                              usage.get("cacheReadInputTokens", 0), usage.get("cacheWriteInputTokens", 0))
            spent += usd
            ledger.add({"t": time.time(), "session": out.name, "model": model, "in": usage["inputTokens"],
                        "out": usage["outputTokens"], "usd": usd})
            content = [b for b in reply["output"]["message"]["content"] if "text" in b or "toolUse" in b]
            calls = [b["toolUse"] for b in content if "toolUse" in b]
            for call in calls:  # a made-up tool name with other characters is refused when sent back
                if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", call["name"]):
                    call["name"] = "invalid_tool_name"
            results, actions, done = [], [], False
            for call in calls:
                text, action = _tool(root, call["name"], call.get("input") or {})
                actions.append(action)
                done = done or call["name"] == "done"
                results.append({"toolResult": {"toolUseId": call["toolUseId"], "content": [{"text": text or "[no output]"}]}})
            step = Step(index=index, t=time.time(), model=model, in_tokens=usage["inputTokens"],
                        out_tokens=usage["outputTokens"], cache_read_tokens=usage.get("cacheReadInputTokens", 0),
                        cache_write_tokens=usage.get("cacheWriteInputTokens", 0), usd=usd, actions=actions, done=done)
            steps_f.write(step.to_json() + "\n")
            talk_f.write(json.dumps({"index": index, "stop": reply["stopReason"],
                                     "text": "".join(b.get("text", "") for b in content),
                                     "calls": [{"name": c["name"], "input": c.get("input")} for c in calls],
                                     "results": [r["toolResult"]["content"][0]["text"][:2000] for r in results]}) + "\n")
            h, files = _state(root, task.targets)
            if h not in seen_states:
                seen_states.add(h)
                for rel, text in files.items():
                    dest = out / "snapshots" / h / rel
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_text(text)
                (out / "snapshots" / h).mkdir(exist_ok=True)
            truth_f.write(json.dumps({"index": index, "state": h}) + "\n")
            for f in (steps_f, talk_f, truth_f):
                f.flush()
            if done:
                ended = "done"
                break
            if not calls:
                if reply["stopReason"] == "max_tokens":
                    messages.append({"role": "assistant", "content": content or [{"text": "..."}]})
                    messages.append({"role": "user", "content": [{"text": "Your reply was cut off at the output limit. Continue, with smaller tool calls."}]})
                    continue
                ended = "stopped"  # the model ended its turn without calling done
                break
            messages.append({"role": "assistant", "content": content})
            messages.append({"role": "user", "content": results})
    finally:
        for f in (steps_f, talk_f, truth_f):
            f.close()
    meta = {"session": out.name, "task": task.name, "model": model, "steps": index + 1, "usd": spent, "ended": ended}
    (out / "meta.json").write_text(json.dumps(meta, indent=1))
    shutil.rmtree(root, ignore_errors=True)
    return meta
