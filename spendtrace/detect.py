"""Find spend that bought no change. Every step lands in at most one finding, so findings add up.

A step makes progress when it writes file content this agent has not written before.
A step is a repeat when everything it does (same command, same read, same content) was
already done earlier by the same agent.

Kinds, in the order a step is claimed:
  after_done   steps after the log said the task was finished
  dead_end     the steps after an agent's last progress, when the session ends there
  loop         a run of repeat steps
  stall        a long run without progress in the middle of a session (to review, not counted as waste)
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict, dataclass, field

from . import prices
from .guard import Marker
from .model import Session, Step

CONFIRMED = ("after_done", "dead_end", "loop")


@dataclass
class Finding:
    kind: str
    agent: str
    first: int  # step index, inclusive
    last: int
    steps: int
    usd: float
    tokens: int
    note: str
    indexes: list[int] = field(default_factory=list)  # the steps counted, for cross-referencing

    def to_dict(self) -> dict:
        d = asdict(self)
        del d["indexes"]
        return d


def _runs(flags: list[bool]) -> list[tuple[int, int]]:
    """(start, end) position pairs of maximal runs of True, end inclusive."""
    out, start = [], None
    for i, f in enumerate(flags + [False]):
        if f and start is None:
            start = i
        elif not f and start is not None:
            out.append((start, i - 1))
            start = None
    return out


def analyse(session: Session, min_dead_end: int = 5, min_loop: int = 3, min_stall: int = 10) -> list[Finding]:
    by_agent: dict[str, list[Step]] = defaultdict(list)
    for s in session.steps:
        by_agent[s.agent].append(s)
    findings: list[Finding] = []
    for agent, steps in by_agent.items():
        marker = Marker()
        progress, repeat = map(list, zip(*(marker.mark(s) for s in steps)))
        claimed = [False] * len(steps)

        def claim(kind: str, a: int, b: int, note: str) -> None:
            part = [s for i, s in enumerate(steps[a : b + 1], a) if not claimed[i]]
            if not part:
                return
            for i in range(a, b + 1):
                claimed[i] = True
            findings.append(
                Finding(
                    kind, agent, part[0].index, part[-1].index, len(part),
                    sum(s.usd or 0.0 for s in part),
                    sum(s.in_tokens + s.out_tokens + s.cache_read_tokens + s.cache_write_tokens for s in part),
                    note, [s.index for s in part],
                )
            )

        done_at = next((i for i, s in enumerate(steps) if s.done), None)
        if done_at is not None and done_at < len(steps) - 1:
            claim("after_done", done_at + 1, len(steps) - 1, f"the log marks the task finished at step {steps[done_at].index}")

        last = max((i for i, p in enumerate(progress) if p), default=None)
        if last is not None and len(steps) - 1 - last >= min_dead_end:
            claim("dead_end", last + 1, len(steps) - 1, f"no new file content after step {steps[last].index}; the session ends here")

        for a, b in _runs(repeat):
            if b - a + 1 >= min_loop:
                claim("loop", a, b, "each step only repeats commands, reads or writes already made")

        first = next((i for i, p in enumerate(progress) if p), None)
        if first is not None:
            idle = [not p and i > first and not claimed[i] for i, p in enumerate(progress)]
            for a, b in _runs(idle):
                if b - a + 1 >= min_stall:
                    claim("stall", a, b, "no new file content, then work resumes; may be legitimate investigation")
    return sorted(findings, key=lambda f: -f.usd)


def profile(session: Session, price_table: dict) -> dict:
    """Where the money went, independent of findings."""
    steps = session.steps
    in_usd = 0.0
    for s in steps:
        p = prices.request_rates(price_table, s.model, s.in_tokens + s.cache_read_tokens + s.cache_write_tokens)
        if p and s.usd is not None:
            in_usd += (s.in_tokens * p["in"] + s.cache_read_tokens * p.get("cache_read", p["in"])
                       + s.cache_write_tokens * p.get("cache_write", p["in"])) / 1e6
    total = session.usd
    return {
        "steps": len(steps),
        "agents": len({s.agent for s in steps}),
        "usd": total,
        "priced": session.priced,
        "unpriced_models": sorted({s.model or "unnamed model" for s in steps if s.usd is None}),
        "in_tokens": sum(s.in_tokens for s in steps),
        "out_tokens": sum(s.out_tokens for s in steps),
        "cache_read_tokens": sum(s.cache_read_tokens for s in steps),
        "input_share": in_usd / total if total else None,
        "cached_share_of_input": (
            sum(s.cache_read_tokens for s in steps)
            / max(1, sum(s.in_tokens + s.cache_read_tokens + s.cache_write_tokens for s in steps))
        ),
        "largest_input": max((s.in_tokens + s.cache_read_tokens + s.cache_write_tokens for s in steps), default=0),
    }
