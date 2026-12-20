"""What a session achieved, from outside the log: a test score, a pass/fail, a merged change.

An outcomes file is JSON Lines (or a JSON list) of rows:
  {"session": "name", "score": 0.83}                  the final result, 0 to 1
  {"session": "name", "passed": false}                or only pass/fail
  {"session": "name", "step": 41, "score": 0.80}      optional checkpoints: the score after step 41

With only a final result, a session can be priced as passed or failed. With checkpoints, the spend
after the best score was first reached is known too.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from .model import Session


@dataclass
class Outcome:
    score: float | None = None
    passed: bool | None = None
    checkpoints: list[tuple[int, float]] = field(default_factory=list)


def load(paths: list[str | Path]) -> dict[str, Outcome]:
    files: list[Path] = []
    for p in map(Path, paths):
        files += sorted(p.rglob("outcomes.json*")) if p.is_dir() else [p]
    out: dict[str, Outcome] = {}
    for file in files:
        text = file.read_text().strip()
        rows = json.loads(text) if text.startswith("[") else [json.loads(line) for line in text.splitlines() if line.strip()]
        for row in rows:
            o = out.setdefault(str(row["session"]), Outcome())
            if "step" in row and row.get("score") is not None:
                o.checkpoints.append((int(row["step"]), float(row["score"])))
            else:
                o.score = row.get("score", o.score)
                o.passed = row.get("passed", o.passed)
    for o in out.values():
        o.checkpoints.sort()
        if o.score is None and o.checkpoints:
            o.score = o.checkpoints[-1][1]
    return out


def view(session: Session, outcome: Outcome, pass_score: float = 1.0, flagged: set[int] = frozenset()) -> dict:
    """Spend set against the outcome. `flagged`: step indexes the log-only findings count as waste."""
    total = session.usd
    passed = outcome.passed if outcome.passed is not None else (outcome.score is not None and outcome.score >= pass_score)
    out = {"score": outcome.score, "passed": passed, "failed_usd": 0.0 if passed else total,
           "best_score": None, "best_step": None, "after_best_usd": None, "after_best_steps": None,
           "lost_score": None, "after_best_flagged_usd": None}
    if outcome.checkpoints:
        best = max(score for _, score in outcome.checkpoints)
        # No score at all: nothing was ever bought, so the whole session counts.
        best_step = next(step for step, score in outcome.checkpoints if score == best) if best > 0 else -1
        after = [s for s in session.steps if s.index > best_step]
        out.update(best_score=best, best_step=best_step if best > 0 else None,
                   after_best_usd=sum(s.usd or 0.0 for s in after), after_best_steps=len(after),
                   lost_score=best - (outcome.score or 0.0),
                   after_best_flagged_usd=sum(s.usd or 0.0 for s in after if s.index in flagged))
    return out
