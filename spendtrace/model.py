"""The one shape every log is converted to: a session is an ordered list of model calls."""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass, field

WRITE, RUN, READ, OTHER = "write", "run", "read", "other"


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()[:16]


def unknown_tool(result: object) -> str:
    """Only accept a standalone runtime diagnostic, never quoted examples."""
    if isinstance(result, str):
        match = re.fullmatch(r"(?:error: )?unknown tool ([\w.-]+)", result.strip(), re.I)
        if match:
            return match[1]
    return ""


@dataclass
class Action:
    kind: str  # write | run | read | other
    target: str = ""  # file path, or the tool name for run/other
    digest: str = ""  # hash of the content written or the command run


@dataclass
class Step:
    index: int
    t: float = 0.0
    agent: str = "main"
    model: str = ""
    in_tokens: int = 0
    out_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    usd: float | None = None  # None: no price known, only tokens are reported
    actions: list[Action] = field(default_factory=list)
    done: bool = False  # the log says the task was finished at this step

    follow_up: bool = False  # first response to a new user request
    repeat_key: str = ""  # optional fingerprint of tool arguments and results

    failed: bool = False  # all tool calls explicitly failed

    unavailable: bool = False  # runtime explicitly rejected an unknown tool

    @property
    def activity(self) -> str:
        """Classify only pure checks or waits. Mixed work keeps its write/repeat signals."""
        targets = {a.target for a in self.actions}
        if targets and all(a.kind == RUN for a in self.actions) and targets <= {"monitoring", "validation"}:
            return "validation" if "validation" in targets else "monitoring"
        return "follow_up" if self.follow_up else ""

    def to_json(self) -> str:
        return json.dumps(asdict(self), separators=(",", ":"))

    @staticmethod
    def from_dict(d: dict) -> "Step":
        d = dict(d)
        d["actions"] = [Action(**a) for a in d.get("actions", [])]
        return Step(**d)


@dataclass
class Session:
    name: str
    steps: list[Step]
    path: object = None  # where it was read from

    @property
    def usd(self) -> float:
        return sum(s.usd or 0.0 for s in self.steps)

    @property
    def priced(self) -> bool:
        return all(s.usd is not None for s in self.steps)
