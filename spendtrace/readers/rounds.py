"""Round-per-line traces: each line is one model call whose reply is JSON with the files it
writes (`files`), a command to run (`check`) and whether it is finished (`done`).

Lines carry `t`, `prompt_head`, `prompt_chars`, `response`, `out_tokens`. Cost comes from a
ledger of priced calls when given (matched on time and output tokens); otherwise input tokens
are estimated as prompt_chars / 4 and priced for `model`.

The format has no agent id. Calls are grouped by the first 600 characters of their prompt, and a
new agent starts after a `done` reply. Agents that share a prompt and run side by side cannot be
told apart, so findings are only reliable for single-agent traces.
"""
from __future__ import annotations

import json
from pathlib import Path

from .. import prices
from ..model import RUN, WRITE, Action, Session, Step, digest


def _ledger(path: str | None) -> list[dict]:
    return [json.loads(l) for l in open(path) if l.strip()] if path else []


def read(path: Path, price_table=None, ledger: str | None = None, model: str = "", **_) -> Session:
    table = price_table or prices.PRICES
    rows = [json.loads(l) for l in open(path) if l.strip()]
    lo, hi = min(r["t"] for r in rows) - 1, max(r["t"] for r in rows) + 1
    priced = [l for l in _ledger(ledger) if lo <= l["t"] <= hi]
    agents: dict[str, str] = {}
    generation: dict[str, int] = {}
    steps = []
    for i, r in enumerate(rows):
        head = digest(r.get("prompt_head", ""))
        key = f"{head}/{generation.get(head, 0)}"
        agent = agents.setdefault(key, f"agent-{len(agents) + 1}")
        s = Step(index=i, t=r["t"], agent=agent, model=model, out_tokens=r.get("out_tokens", 0))
        match = next((l for l in priced if abs(l["t"] - r["t"]) < 0.5 and l["out"] == s.out_tokens), None)
        if match:
            s.model, s.in_tokens, s.usd = match["model"], match["in"], match["usd"]
        else:
            s.in_tokens = r.get("prompt_chars", 0) // 4
            s.usd = prices.cost(table, model, s.in_tokens, s.out_tokens) if model else None
        try:
            reply = json.loads(r.get("response") or "{}")
        except json.JSONDecodeError:
            reply = {}
        if isinstance(reply, dict):
            files = reply.get("files")
            for name, body in (files.items() if isinstance(files, dict) else []):
                s.actions.append(Action(WRITE, name, digest(str(body))))
            if reply.get("check"):
                s.actions.append(Action(RUN, "check", digest(str(reply["check"]))))
            s.done = bool(reply.get("done"))
            if s.done:
                generation[head] = generation.get(head, 0) + 1
        steps.append(s)
    return Session(path.stem, steps)
