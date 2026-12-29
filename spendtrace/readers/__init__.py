"""Readers turn one log file into a Session. `read` picks the reader from the first line."""
from __future__ import annotations

import json
from pathlib import Path

from ..model import Session
from .streams import open_log
from . import claude_code, codex, rounds, steps

READERS = {"steps": steps, "claude-code": claude_code, "codex": codex, "rounds": rounds}


def sniff(path: Path) -> str:
    with open_log(path) as f:
        for line in f:
            if not line.strip():
                continue
            first = json.loads(line)
            if "index" in first and "actions" in first:
                return "steps"
            if "response" in first and "prompt_chars" in first:
                return "rounds"
            if first.get("type") == "session_meta" and "payload" in first:
                return "codex"
            if "sessionId" in first or first.get("type") in ("user", "assistant", "summary", "system"):
                return "claude-code"
            break
    raise ValueError(f"{path}: format not recognised; pass --format ({', '.join(READERS)})")


def read(path: str | Path, fmt: str | None = None, **options) -> Session:
    path = Path(path)
    return READERS[fmt or sniff(path)].read(path, **options)
