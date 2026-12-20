"""Decide while a session runs whether to stop it, from the same signals the report uses.

    guard = Guard(idle=12, repeats=4)
    for step in live_steps:
        reason = guard.observe(step)
        if reason:
            stop the agent

`replay` applies a guard to a finished session to show what stopping there would have saved.
"""
from __future__ import annotations

from collections import defaultdict

from .model import WRITE, Session, Step


class Marker:
    """Per agent: did this step write file content not written before, and did it only repeat earlier actions?"""

    def __init__(self) -> None:
        self.seen: dict[str, set[tuple]] = defaultdict(set)

    def mark(self, step: Step) -> tuple[bool, bool]:
        seen = self.seen[step.agent]
        sigs = [(a.kind, a.target, a.digest) for a in step.actions]
        progress = any(sig[0] == WRITE and sig not in seen for sig in sigs)
        repeat = bool(sigs) and all(sig in seen for sig in sigs)
        seen.update(sigs)
        return progress, repeat


class Guard:
    def __init__(self, idle: int | None = 12, repeats: int | None = 4, after_done: bool = True):
        self.idle, self.repeats, self.after_done = idle, repeats, after_done
        self.marker = Marker()
        self.state: dict[str, dict] = defaultdict(lambda: {"wrote": False, "idle": 0, "repeats": 0, "done": False})

    def observe(self, step: Step) -> str | None:
        """The reason to stop after this step, or None."""
        st = self.state[step.agent]
        if st["done"] and self.after_done:
            return "the task was already marked finished"
        progress, repeat = self.marker.mark(step)
        st["done"] = st["done"] or step.done
        st["repeats"] = st["repeats"] + 1 if repeat else 0
        if progress:
            st["wrote"], st["idle"] = True, 0
        elif st["wrote"]:
            st["idle"] += 1
        if self.repeats and st["repeats"] >= self.repeats:
            return f"{st['repeats']} steps in a row only repeated earlier actions"
        if self.idle and st["idle"] >= self.idle:
            return f"{st['idle']} steps without new file content"
        return None


def replay(session: Session, checkpoints: list[tuple[int, float]] | None = None, **rules) -> dict:
    """Where a guard with these rules would have stopped the session, and what that changes.

    Only meaningful for one agent; with several, the session is cut at the first agent's stop."""
    guard = Guard(**rules)
    total = session.usd
    scores = dict(checkpoints or [])
    out = {"stop_step": None, "reason": None, "usd": total, "saved_usd": 0.0, "score": None, "final_score": None}
    if scores:
        out["final_score"] = out["score"] = scores[max(scores)]
    spent = 0.0
    for step in session.steps:
        reason = guard.observe(step)
        if reason == "the task was already marked finished":  # this step would not have run
            out.update(stop_step=step.index - 1, reason=reason, usd=spent, saved_usd=total - spent)
            break
        spent += step.usd or 0.0
        if reason and step is not session.steps[-1]:
            out.update(stop_step=step.index, reason=reason, usd=spent, saved_usd=total - spent)
            break
    if out["stop_step"] is not None and scores:
        earlier = [i for i in scores if i <= out["stop_step"]]
        out["score"] = scores[max(earlier)] if earlier else 0.0
    return out
