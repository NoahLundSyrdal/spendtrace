from __future__ import annotations

from .detect import CONFIRMED, Finding
from .model import Session

LABEL = {
    "after_done": "Work after the task was marked finished",
    "dead_end": "Dead end: spend after the last file change",
    "loop": "Loop: repeating what was already done",
    "stall": "Stall (to review)",
}


def _money(x: float) -> str:
    return f"${x:,.2f}"


def summarise(session: Session, findings: list[Finding], prof: dict) -> dict:
    wasted = sum(f.usd for f in findings if f.kind in CONFIRMED)
    review = sum(f.usd for f in findings if f.kind not in CONFIRMED)
    return {
        "session": session.name,
        **prof,
        "wasted_usd": wasted,
        "wasted_share": wasted / prof["usd"] if prof["usd"] else None,
        "review_usd": review,
        "wasted_steps": sum(f.steps for f in findings if f.kind in CONFIRMED),
        "findings": [f.to_dict() for f in findings],
    }


def markdown(summaries: list[dict]) -> str:
    out = ["# spendtrace report", ""]
    total = sum(s["usd"] for s in summaries)
    wasted = sum(s["wasted_usd"] for s in summaries)
    if any(not s["priced"] for s in summaries):
        out += ["Some calls use a model with no known price; their cost is counted as $0. Pass --prices.", ""]
    share = f" ({wasted / total:.0%})" if total else ""
    out += [f"**{_money(wasted)} of {_money(total)}{share} bought no change**, across {len(summaries)} session(s).", ""]
    if len(summaries) > 1:
        out += ["| Session | Spend | No change | Share | Steps | To review |", "|---|---:|---:|---:|---:|---:|"]
        for s in sorted(summaries, key=lambda s: -s["wasted_usd"]):
            sh = f"{s['wasted_share']:.0%}" if s["wasted_share"] is not None else "n/a"
            out.append(f"| {s['session']} | {_money(s['usd'])} | {_money(s['wasted_usd'])} | {sh} | "
                       f"{s['wasted_steps']} of {s['steps']} | {_money(s['review_usd'])} |")
        out.append("")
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
