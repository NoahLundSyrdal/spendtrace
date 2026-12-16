from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import detect, prices, readers, report


def _paths(args: list[str]) -> list[Path]:
    out: list[Path] = []
    for a in args:
        p = Path(a)
        out += sorted(p.rglob("*.jsonl")) if p.is_dir() else [p]
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="spendtrace", description="Find agent spend that bought no change.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("report", "convert"):
        p = sub.add_parser(name)
        p.add_argument("logs", nargs="+", help="log files, or directories searched for *.jsonl")
        p.add_argument("--format", choices=sorted(readers.READERS))
        p.add_argument("--prices", help="JSON file of USD per million tokens by model")
        p.add_argument("--ledger", help="rounds format: JSONL of priced calls (t, model, in, out, usd)")
        p.add_argument("--model", default="", help="rounds format: model to price by when there is no ledger")
    rp = sub.choices["report"]
    rp.add_argument("--json", action="store_true", help="print JSON instead of Markdown")
    rp.add_argument("--min-dead-end", type=int, default=5)
    rp.add_argument("--min-loop", type=int, default=3)
    rp.add_argument("--min-stall", type=int, default=10)
    sub.choices["convert"].add_argument("--out", required=True, help="directory for <session>.steps.jsonl files")
    args = ap.parse_args(argv)

    table = prices.load(args.prices)
    sessions = [readers.read(p, args.format, price_table=table, ledger=args.ledger, model=args.model)
                for p in _paths(args.logs)]
    sessions = [s for s in sessions if s.steps]
    if not sessions:
        print("no model calls found", file=sys.stderr)
        return 1
    if args.cmd == "convert":
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        for s in sessions:
            (out / f"{s.name}.steps.jsonl").write_text("\n".join(x.to_json() for x in s.steps) + "\n")
        return 0
    summaries = [
        report.summarise(s, detect.analyse(s, args.min_dead_end, args.min_loop, args.min_stall), detect.profile(s, table))
        for s in sessions
    ]
    print(json.dumps(summaries, indent=2) if args.json else report.markdown(summaries))
    return 0


if __name__ == "__main__":
    sys.exit(main())
