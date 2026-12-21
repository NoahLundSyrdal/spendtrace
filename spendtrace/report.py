from __future__ import annotations

from .detect import ACTIVITY, CONFIRMED, REVIEW, Finding
from .guard import Marker
from .model import Session

LABEL = {
    "after_done": "Work after the task was marked finished",
    "dead_end": "After last detected edit (review)",
    "monitoring": "Monitoring",
    "validation": "Validation",
    "follow_up": "Follow-up request",
    "retry": "Repeated actions or tool failures",
    "loop": "Loop: repeating what was already done",
    "stall": "Stall (to review)",
}


def _money(x: float) -> str:
    return f"${x:,.2f}"


def summarise(session: Session, findings: list[Finding], prof: dict) -> dict:
    wasted = sum(f.usd for f in findings if f.kind in CONFIRMED)
    review = sum(f.usd for f in findings if f.kind in REVIEW)
    return {
        "session": session.name,
        **prof,
        "wasted_usd": wasted,
        "wasted_share": wasted / prof["usd"] if prof["usd"] else None,
        "review_usd": review,
        **{kind + "_usd": sum(f.usd for f in findings if f.kind == kind) for kind in ACTIVITY},
        "follow_up_count": sum(s.follow_up for s in session.steps),
        "wasted_steps": sum(f.steps for f in findings if f.kind in CONFIRMED),
        "findings": [f.to_dict() for f in findings],
    }


def timeline(session: Session, findings: list[Finding], outcome=None) -> list[dict]:
    """One row per step for drawing: cost, the finding it belongs to, whether it wrote something new, score."""
    kind = {i: f.kind for f in findings for i in f.indexes}
    scores = dict(outcome.checkpoints) if outcome else {}
    marker = Marker()
    return [{"i": s.index, "usd": s.usd or 0.0, "tokens": s.in_tokens + s.out_tokens + s.cache_read_tokens + s.cache_write_tokens,
             "kind": kind.get(s.index, ""), "new": marker.mark(s)[0], "score": scores.get(s.index)}
            for s in session.steps]


def _outcome_lines(summaries: list[dict]) -> list[str]:
    rows = [s for s in summaries if s.get("outcome")]
    if not rows:
        return []
    total = sum(s["usd"] for s in rows)
    tracked = [s for s in rows if s["outcome"]["after_best_usd"] is not None]
    failed = [s for s in rows if not s["outcome"]["passed"]]
    out = ["## Against outcomes", ""]
    out.append(f"{len(rows)} session(s) have an outcome, covering {_money(total)}. "
               f"{len(failed)} did not pass and cost {_money(sum(s['usd'] for s in failed))}.")
    if tracked:
        after = sum(s["outcome"]["after_best_usd"] for s in tracked)
        seen = sum(s["outcome"]["after_best_flagged_usd"] for s in tracked)
        spend = sum(s["usd"] for s in tracked)
        out.append(f"In the {len(tracked)} with a score per step, **{_money(after)} of {_money(spend)} "
                   f"({after / spend:.0%}) was spent after the best score was reached**. "
                   f"The log findings above cover {_money(seen)} of that ({seen / after:.0%})." if after and spend else
                   f"In the {len(tracked)} with a score per step, nothing was spent after the best score was reached.")
    out += ["", "| Session | Spend | Final score | Best score | Reached at step | Spent after it | Seen in logs |",
            "|---|---:|---:|---:|---:|---:|---:|"]
    for s in sorted(rows, key=lambda s: -(s["outcome"]["after_best_usd"] or 0)):
        o = s["outcome"]
        final = "passed" if o["score"] is None and o["passed"] else "failed" if o["score"] is None else f"{o['score']:.0%}"
        if o["after_best_usd"] is None:
            out.append(f"| {s['session']} | {_money(s['usd'])} | {final} | | | | |")
            continue
        at = "never scored" if o["best_step"] is None else str(o["best_step"])
        out.append(f"| {s['session']} | {_money(s['usd'])} | {final} | {o['best_score']:.0%} | {at} | "
                   f"{_money(o['after_best_usd'])} | {_money(o['after_best_flagged_usd'])} |")
    return out + [""]


def replay_markdown(rows: list[dict], idle: int, repeats: int) -> str:
    rules = " or ".join(filter(None, [f"{idle} steps without new file content" if idle else "",
                                      f"{repeats} repeat steps in a row" if repeats else ""]))
    total = sum(r["usd"] + r["saved_usd"] for r in rows)
    saved = sum(r["saved_usd"] for r in rows)
    stopped = [r for r in rows if r["stop_step"] is not None]
    out = ["# spendtrace replay", "",
           f"Rule: stop a session after {rules}, or once it is marked finished.", "",
           f"**It would have stopped {len(stopped)} of {len(rows)} sessions and saved {_money(saved)} of {_money(total)}"
           + (f" ({saved / total:.0%})" if total else "") + ".**"]
    scored = [r for r in rows if r["final_score"] is not None]
    if scored:
        lost = [r for r in scored if r["score"] < r["final_score"]]
        mean = lambda key: sum(r[key] for r in scored) / len(scored)  # noqa: E731
        out.append(f"Of {len(scored)} sessions with a score per step, {len(lost)} would have ended with a lower score; "
                   f"the mean score goes from {mean('final_score'):.1%} to {mean('score'):.1%}.")
    out += ["", "| Session | Spend | Stop at step | Saved | Score as run | Score if stopped | Why |", "|---|---:|---:|---:|---:|---:|---|"]
    pct = lambda x: "" if x is None else f"{x:.0%}"  # noqa: E731
    for r in sorted(stopped, key=lambda r: -r["saved_usd"]):
        out.append(f"| {r['session']} | {_money(r['usd'] + r['saved_usd'])} | {r['stop_step']} | {_money(r['saved_usd'])} | "
                   f"{pct(r['final_score'])} | {pct(r['score'])} | {r['reason']} |")
    return "\n".join(out) + "\n"


def activity_summary(summaries: list[dict]) -> str:
    fields = [("review", "Review"), ("monitoring", "Monitoring"), ("validation", "Validation"),
              ("follow_up", "Follow-up starts outside checks and waits")]
    return " · ".join(f"{label} {_money(sum(s.get(k + '_usd', 0) for s in summaries))}" for k, label in fields)


def markdown(summaries: list[dict], top: int = 0) -> str:
    out = ["# spendtrace report", ""]
    total = sum(s["usd"] for s in summaries)
    wasted = sum(s["wasted_usd"] for s in summaries)
    if any(not s["priced"] for s in summaries):
        unknown = sorted({m for s in summaries for m in s.get("unpriced_models", [])})
        out += [f"No price is known for {', '.join(unknown) or 'some models'}; those calls are counted as $0. "
                "Add prices with --prices FILE.", ""]
    share = f" ({wasted / total:.0%})" if total else ""
    out += [f"**{_money(wasted)} of {_money(total)}{share} flagged for possible waste**, across {len(summaries)} session(s).", ""]
    out += [activity_summary(summaries), ""]
    if len(summaries) > 1:
        out += ["| Session | Spend | Flagged | Share | Steps | To review |", "|---|---:|---:|---:|---:|---:|"]
        ranked = sorted(summaries, key=lambda s: (-s["wasted_usd"], -s["usd"]))
        for s in ranked[:top or None]:
            sh = f"{s['wasted_share']:.0%}" if s["wasted_share"] is not None else "n/a"
            out.append(f"| {s['session']} | {_money(s['usd'])} | {_money(s['wasted_usd'])} | {sh} | "
                       f"{s['wasted_steps']} of {s['steps']} | {_money(s['review_usd'])} |")
        if top and len(ranked) > top:
            out += ["", f"{len(ranked) - top} more session(s) not listed; pass --top 0 for all."]
        out.append("")
        summaries = ranked[:top or None] if top else summaries
    out += _outcome_lines(summaries)
    for s in summaries:
        out += [f"## {s['session']}", ""]
        inp = f"{s['input_share']:.0%}" if s["input_share"] is not None else "n/a"
        cache = (f"{s['cached_share_of_input']:.0%} of input was served from cache"
                 if s["cache_read_tokens"] else "the log records no cached input")
        out += [f"{s['steps']} model calls by {s['agents']} agent(s), {_money(s['usd'])}. "
                f"Input tokens are {inp} of spend; {cache}. "
                f"Largest single input: {s['largest_input']:,} tokens.", ""]
        if not s["findings"]:
            out += ["Nothing found.", ""]
            continue
        out += ["| Finding | Agent | Steps | Calls | Spend | Why |", "|---|---|---|---:|---:|---|"]
        for f in s["findings"]:
            out.append(f"| {LABEL[f['kind']]} | {f['agent']} | {f['first']}–{f['last']} | {f['steps']} | "
                       f"{_money(f['usd'])} | {f['note']} |")
        out.append("")
    return "\n".join(out)
