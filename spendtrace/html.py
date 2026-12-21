"""A single self-contained HTML page: one bar per session, each model call a segment as wide as its cost."""
from __future__ import annotations

from html import escape

from .report import activity_summary

COLOUR = {"retry": "#91204d", "monitoring": "#007d87", "validation": "#4759ba", "follow_up": "#8454a6",
          "after_done": "#b42318", "dead_end": "#d9480f", "loop": "#c2255c", "stall": "#e9b949", "": "#c9d1d9"}
NAME = {"retry": "repeated attempts", "monitoring": "monitoring", "validation": "validation", "follow_up": "follow-up start",
        "after_done": "after the task was marked finished", "dead_end": "after last edit (review)", "loop": "loop",
        "stall": "stall (to review)", "": "no finding"}
CSS = """
body{font:14px/1.45 system-ui,sans-serif;margin:32px auto;max-width:1100px;padding:0 20px;color:#1f2328}
h1{font-size:22px;margin-bottom:4px} .lead{font-size:16px;margin:4px 0 20px}
.legend span{display:inline-block;margin-right:16px;font-size:12px} .legend i,.dot{display:inline-block;width:10px;height:10px;margin-right:4px;border-radius:2px}
.s{margin:18px 0;border-top:1px solid #d8dee4;padding-top:10px} .s h2{font-size:14px;margin:0 0 2px;font-weight:600}
.meta{color:#57606a;font-size:12px;margin-bottom:6px}
svg{display:block;width:100%;height:auto} table{border-collapse:collapse;font-size:12px;margin-top:6px}
td,th{padding:2px 10px 2px 0;text-align:left;vertical-align:top} th{color:#57606a;font-weight:500}
"""


def _money(x: float) -> str:
    return f"${x:,.2f}"


def _bar(rows: list[dict]) -> str:
    total = sum(r["usd"] for r in rows)
    width = (lambda r: r["usd"] / total) if total else (lambda r: 1 / len(rows))
    scored = any(r["score"] is not None for r in rows)
    W, H, top = 1000.0, 22.0, 46.0 if scored else 0.0
    parts, x, line, last = [], 0.0, [], None
    for r in rows:
        w = width(r) * W
        tip = f"step {r['i']}: {_money(r['usd'])}, {r['tokens']:,} tokens; {NAME[r['kind']]}" + \
              ("; wrote new file content" if r["new"] else "") + (f"; score {r['score']:.0%}" if r["score"] is not None else "")
        parts.append(f'<rect x="{x:.2f}" y="{top}" width="{max(w - 0.4, 0.2):.2f}" height="{H}" fill="{COLOUR[r["kind"]]}"><title>{escape(tip)}</title></rect>')
        if r["new"]:
            parts.append(f'<rect x="{x:.2f}" y="{top + H + 2}" width="{max(w - 0.4, 0.2):.2f}" height="3" fill="#1a7f37"/>')
        if r["score"] is not None:
            last = r["score"]
        if scored:
            y = top - 4 - (last or 0.0) * (top - 8)
            line += [f"{x:.2f},{y:.2f}", f"{x + w:.2f},{y:.2f}"]
        x += w
    if scored:
        parts.append(f'<line x1="0" x2="{W}" y1="4" y2="4" stroke="#d8dee4" stroke-dasharray="3 3"/>')
        parts.append(f'<polyline points="{" ".join(line)}" fill="none" stroke="#0969da" stroke-width="1.5"/>')
    return f'<svg viewBox="0 0 {W} {top + H + 6}" preserveAspectRatio="none" style="height:{int(top + H + 6)}px">{"".join(parts)}</svg>'


def render(summaries: list[dict]) -> str:
    total = sum(s["usd"] for s in summaries)
    wasted = sum(s["wasted_usd"] for s in summaries)
    lead = f"<b>{_money(wasted)} of {_money(total)}" + (f" ({wasted / total:.0%})" if total else "") + \
           f"</b> flagged for possible waste, across {len(summaries)} session(s)."
    lead += "<br>" + escape(activity_summary(summaries))
    tracked = [s for s in summaries if s.get("outcome") and s["outcome"]["after_best_usd"] is not None]
    if tracked:
        after, spend = sum(s["outcome"]["after_best_usd"] for s in tracked), sum(s["usd"] for s in tracked)
        if spend:
            lead += f" Against outcomes, <b>{_money(after)} of {_money(spend)} ({after / spend:.0%})</b> was spent after the best score was reached."
    legend = "".join(f'<span><i style="background:{COLOUR[k]}"></i>{NAME[k]}</span>' for k in NAME)
    legend += '<span><i style="background:#1a7f37;height:3px"></i>wrote new file content</span><span><i style="background:#0969da;height:2px"></i>score</span>'
    out = [f"<!doctype html><meta charset=utf-8><title>spendtrace report</title><style>{CSS}</style>",
           f"<h1>spendtrace report</h1><p class=lead>{lead}</p><p class=legend>{legend}</p>",
           "<p class=meta>Each bar is one session; each segment is one model call, as wide as its cost. Hover for details.</p>"]
    key = lambda s: -((s.get("outcome") or {}).get("after_best_usd") or s["wasted_usd"])  # noqa: E731
    for s in sorted(summaries, key=key):
        o = s.get("outcome")
        meta = f"{s['steps']} calls, {_money(s['usd'])}; {_money(s['wasted_usd'])} flagged for possible waste"
        if o:
            if o["score"] is not None:
                meta += f"; final score {o['score']:.0%}"
            if o["after_best_usd"] is not None:
                meta += (f"; best score {o['best_score']:.0%} at step {o['best_step']}, {_money(o['after_best_usd'])} spent after it"
                         if o["best_step"] is not None else "; never scored")
        out.append(f'<div class=s><h2>{escape(s["session"])}</h2><div class=meta>{escape(meta)}</div>{_bar(s["timeline"])}')
        if s["findings"]:
            out.append("<table><tr><th>Finding<th>Steps<th>Calls<th>Spend<th>Why</tr>")
            for f in s["findings"]:
                out.append(f'<tr><td><span class=dot style="background:{COLOUR[f["kind"]]}"></span>{NAME[f["kind"]]}<td>{f["first"]}–{f["last"]}'
                           f'<td>{f["steps"]}<td>{_money(f["usd"])}<td>{escape(f["note"])}</tr>')
            out.append("</table>")
        out.append("</div>")
    return "\n".join(out) + "\n"
