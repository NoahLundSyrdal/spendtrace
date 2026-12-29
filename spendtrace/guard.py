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
    """Per agent: track repeats within the current file state."""

    def __init__(self) -> None:
        self.responses: dict[str, set[str]] = defaultdict(set)
        self.files: dict[str, dict[str, str]] = defaultdict(dict)
        self.seen: dict[str, set[tuple]] = defaultdict(set)

    def mark(self, step: Step) -> tuple[bool, bool]:
        if step.follow_up:
            self.seen.clear()
            self.responses.clear()
            self.files.clear()
        seen = self.seen[step.agent]
        sigs = [(a.kind, a.target, a.digest, step.failed) for a in step.actions]
        files = self.files[step.agent]
        responses = self.responses[step.agent]
        writes = {a.target: a.digest for a in step.actions if a.kind == WRITE and not step.failed}
        progress = any(files.get(path) != body for path, body in writes.items())
        if progress:
            # Rechecking a result after an edit (including a revert) can be useful.
            files.update(writes)
            seen.clear()
            responses.clear()
        repeat = bool(sigs) and all(sig in seen for sig in sigs)
        if step.repeat_key:
            repeat = repeat and step.repeat_key in responses
            responses.add(step.repeat_key)
        seen.update(sigs)
        return progress, repeat


class Guard:
    def __init__(self, idle: int | None = 12, repeats: int | None = 4, after_done: bool = True):
        self.idle, self.repeats, self.after_done = idle, repeats, after_done
        self.marker = Marker()
        self.state: dict[str, dict] = defaultdict(lambda: {"wrote": False, "idle": 0, "repeats": 0, "done": False})

    def observe(self, step: Step) -> str | None:
        """The reason to stop after this step, or None."""
        if step.follow_up:
            self.state.clear()
            self.marker = Marker()
        st = self.state[step.agent]
        if step.activity in ("validation", "monitoring"):
            st.update(idle=0, repeats=0, done=st["done"] or step.done)
            return None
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
    for pos, step in enumerate(session.steps):
        reason = guard.observe(step)
        if not reason:
            continue
        # A stop applies only until the next user request. Never count a later
        # request as savings, even if the current request had a long idle tail.
        start = pos if reason == "the task was already marked finished" else pos + 1
        if start == len(session.steps) or session.steps[start].follow_up:
            continue
        end = next((i for i in range(start + 1, len(session.steps)) if session.steps[i].follow_up), len(session.steps))
        saved = sum(s.usd or 0.0 for s in session.steps[start:end])
        out.update(stop_step=session.steps[start - 1].index, reason=reason, usd=total - saved, saved_usd=saved)
        break
    if out["stop_step"] is not None and scores:
        earlier = [i for i in scores if i <= out["stop_step"]]
        out["score"] = scores[max(earlier)] if earlier else 0.0
    return out
