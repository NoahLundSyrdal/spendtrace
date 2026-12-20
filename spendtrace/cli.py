from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

from . import detect, guard, html, outcomes, prices, readers, report
from .model import Session


def _load(args) -> list[Session]:
    """Explicit files must parse. In a directory, files that are not a known log format are skipped."""
    table = prices.load(args.prices)
    found: list[tuple[Path, bool]] = []
    for a in args.logs:
        p = Path(a)
        found += [(f, False) for f in sorted(p.rglob("*.jsonl"))] if p.is_dir() else [(p, True)]
    sessions = []
    for path, explicit in found:
        try:
            fmt = args.format or readers.sniff(path)
        except ValueError:
            if explicit:
                raise
            continue
        s = readers.READERS[fmt].read(path, price_table=table, ledger=args.ledger, model=args.model)
        if s.steps:
            s.path = path
            sessions.append(s)
    # Logs kept one per folder share a file name (steps.jsonl): name those by their folder.
    stems = Counter(s.name for s in sessions)
    for s in sessions:
        if stems[s.name] > 1:
            s.name = s.path.parent.name
    return sessions


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="spendtrace", description="Find agent spend that bought nothing.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("report", "replay", "convert"):
        p = sub.add_parser(name)
        p.add_argument("logs", nargs="+", help="log files, or directories searched for *.jsonl")
        p.add_argument("--format", choices=sorted(readers.READERS))
        p.add_argument("--prices", help="JSON file of USD per million tokens by model")
        p.add_argument("--ledger", help="rounds format: JSONL of priced calls (t, model, in, out, usd)")
        p.add_argument("--model", default="", help="rounds format: model to price by when there is no ledger")
    for name in ("report", "replay"):
        p = sub.choices[name]
        p.add_argument("--outcomes", nargs="+", help="outcome files, or directories searched for outcomes.json*")
        p.add_argument("--json", action="store_true", help="print JSON instead of Markdown")
    rp = sub.choices["report"]
    rp.add_argument("--pass-score", type=float, default=1.0, help="a session passes at this score (default 1.0)")
    rp.add_argument("--html", help="also write a self-contained HTML report to this file")
    rp.add_argument("--min-dead-end", type=int, default=5)
    rp.add_argument("--min-loop", type=int, default=3)
    rp.add_argument("--min-stall", type=int, default=10)
    pl = sub.choices["replay"]
    pl.add_argument("--idle", type=int, default=12, help="stop after this many steps without new file content (0: off)")
    pl.add_argument("--repeats", type=int, default=4, help="stop after this many repeat steps in a row (0: off)")
    sub.choices["convert"].add_argument("--out", required=True, help="directory for <session>.steps.jsonl files")
    args = ap.parse_args(argv)

    sessions = _load(args)
    if not sessions:
        print("no model calls found", file=sys.stderr)
        return 1
    if args.cmd == "convert":
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        for s in sessions:
            (out / f"{s.name}.steps.jsonl").write_text("\n".join(x.to_json() for x in s.steps) + "\n")
        return 0
    known = outcomes.load(args.outcomes) if args.outcomes else {}
    if args.outcomes and not any(s.name in known for s in sessions):
        print("no outcome row matches a session name; names are: " + ", ".join(s.name for s in sessions[:5]), file=sys.stderr)
        return 1
    if args.cmd == "replay":
        rows = [{"session": s.name, **guard.replay(s, known[s.name].checkpoints if s.name in known else None,
                                                   idle=args.idle or None, repeats=args.repeats or None)}
                for s in sessions]
        print(json.dumps(rows, indent=2) if args.json else report.replay_markdown(rows, args.idle, args.repeats))
        return 0
    table = prices.load(args.prices)
    summaries = []
    for s in sessions:
        findings = detect.analyse(s, args.min_dead_end, args.min_loop, args.min_stall)
        summary = report.summarise(s, findings, detect.profile(s, table))
        if s.name in known:
            flagged = {i for f in findings if f.kind in detect.CONFIRMED for i in f.indexes}
            summary["outcome"] = outcomes.view(s, known[s.name], args.pass_score, flagged)
        summary["timeline"] = report.timeline(s, findings, known.get(s.name))
        summaries.append(summary)
    if args.html:
        Path(args.html).write_text(html.render(summaries))
    for s in summaries:
        del s["timeline"]
    print(json.dumps(summaries, indent=2) if args.json else report.markdown(summaries))
    return 0


if __name__ == "__main__":
    sys.exit(main())
