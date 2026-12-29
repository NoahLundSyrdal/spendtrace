"""Assign each model call to at most one finding within its own request."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict, dataclass, field

from . import prices
from .guard import Marker
from .model import OTHER, RUN, Session, Step

CONFIRMED = ("after_done", "loop", "retry")
REVIEW = ("dead_end", "stall")
ACTIVITY = {
    "monitoring": "waiting for a job or checking status",
    "validation": "running a test, build or verification command",
    "follow_up": "first response to a subsequent request",
}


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


def _retries(steps: list[Step], writes: list[int], minimum: int, threshold: int) -> set[int]:
    """Only flag the attempts themselves, never the investigation between them."""
    start = writes[-1] + 1 if writes else 0
    local = Marker()
    repeats = []
    failures = defaultdict(list)
    attempts = 0
    flagged = set()
    for i, step in enumerate(steps):
        if step.done:
            break
        if step.activity or not step.actions:
            continue
        if i >= start:
            attempts += 1
            # A wrapper with no recognized command immediately after waiting
            # can be polling external state. Keep explicit error evidence below.
            possible_poll = (i > 0 and steps[i - 1].activity == "monitoring"
                             and all(a.kind == OTHER for a in step.actions))
            if local.mark(step)[1] and not possible_poll:
                repeats.append(i)

        # Display flags don't change the query. Keep distinct files, tools and
        # patterns separate, and reset the group on a successful search.
        signature = tuple((a.kind, a.target, a.digest) for a in step.actions)
        single = step.actions[0] if len(step.actions) == 1 else None
        if single and single.kind == RUN and single.target.startswith("search:"):
            signature = (RUN, single.target)
        if single and single.kind == OTHER and i >= start:
            # Changing arguments cannot make an unavailable tool exist.
            missing = ("unavailable", single.target)
            if step.unavailable:
                signature = missing
            else:
                failures.pop(missing, None)
        if all(a.kind == OTHER and a.target.endswith("_failed") for a in step.actions):
            key = tuple(a.target for a in step.actions)
        elif step.failed:
            key = signature
        else:
            failures.pop(signature, None)
            continue
        group = failures[key]
        if group and group[-1] < start and (i >= start or i != group[-1] + 1):
            group.clear()
        group.append(i)
        if len(group) == threshold:
            flagged.update(group[1:])  # the initial failure is information
        elif len(group) > threshold:
            flagged.add(i)

    # Before any edit, require explicit errors. Read-only exploration is common.
    if writes and attempts >= minimum and len(repeats) >= threshold:
        flagged.update(repeats)
    return flagged


def analyse(session: Session, min_dead_end: int = 5, min_loop: int = 3, min_stall: int = 10) -> list[Finding]:
    requests: dict[tuple[str, int], list[Step]] = defaultdict(list)
    request = 0
    for s in session.steps:
        if s.follow_up:
            request += 1
        requests[s.agent, request].append(s)
    findings: list[Finding] = []
    for (agent, _), steps in requests.items():
        marker = Marker()
        progress, repeat = map(list, zip(*(marker.mark(s) for s in steps)))
        labels = [s.activity for s in steps]
        notes = dict(ACTIVITY)

        def claim(kind: str, flags: list[bool], minimum: int, note: str) -> None:
            notes[kind] = note
            for a, b in _runs([flag and not labels[i] for i, flag in enumerate(flags)]):
                if b - a + 1 >= minimum:
                    labels[a:b + 1] = [kind] * (b - a + 1)

        done = next((i for i, s in enumerate(steps) if s.done), None)
        if done is not None:
            claim("after_done", [i > done for i in range(len(steps))], 1,
                  f"the log marks the task finished at step {steps[done].index}")
        claim("loop", repeat, min_loop, "only actions already seen in this request")
        writes = [i for i, changed in enumerate(progress) if changed]
        if writes:
            claim("dead_end", [i > writes[-1] for i in range(len(steps))], min_dead_end,
                  "no further edit detected in this request; review the outcome")
            claim("stall", [writes[0] < i < writes[-1] and not p for i, p in enumerate(progress)],
                  min_stall, "between detected edits; may be investigation")

        notes["retry"] = "repeated actions after the last edit or repeated tool failures"
        for i in _retries(steps, writes, min_dead_end, min_loop):
            if labels[i] in ("", "dead_end"):
                labels[i] = "retry"

        for kind in notes:
            for a, b in _runs([label == kind for label in labels]):
                part = steps[a:b + 1]
                findings.append(Finding(
                    kind, agent, part[0].index, part[-1].index, len(part),
                    sum(s.usd or 0.0 for s in part),
                    sum(s.in_tokens + s.out_tokens + s.cache_read_tokens + s.cache_write_tokens for s in part),
                    notes[kind], [s.index for s in part],
                ))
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
