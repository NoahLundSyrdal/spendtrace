from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections import Counter
from pathlib import Path

from . import __version__, detect, guard, html, outcomes, prices, readers, report
from .model import Session
from .readers.streams import logical_path


def default_dirs() -> list[Path]:
    """Where Claude Code and Codex keep their session logs on this machine."""
    home = Path.home()
    codex = Path(os.environ.get("CODEX_HOME") or home / ".codex")
    dirs = [Path(os.environ.get("CLAUDE_CONFIG_DIR") or home / ".claude") / "projects",
            codex / "sessions",
            codex / "archived_sessions"]
    return [d for d in dirs if d.is_dir()]


def _load(args) -> list[Session]:
    """Explicit files must parse. In a directory, files that are not a known log format are skipped."""
    table = prices.load(args.prices)
    found: dict[Path, tuple[Path, bool]] = {}
    for a in args.logs:
        p = Path(a)
        explicit = not p.is_dir()
        paths = [p] if explicit else sorted(f for f in p.rglob("*.jsonl*")
                                           if f.name.endswith((".jsonl", ".jsonl.zst")) and f.is_file())
        for path in paths:
            key = logical_path(path.absolute())
            previous = found.get(key)
            if previous is None or path.suffix != ".zst":
                found[key] = (path, explicit or bool(previous and previous[1]))
    days = getattr(args, "days", None)
    now = time.time()
    cutoff = now - (days or 0) * 86400
    sessions = []
    for path, explicit in found.values():
        fmt = args.format
        try:
            fmt = fmt or readers.sniff(path)
            if path.suffix == ".zst" and fmt != "codex":
                raise ValueError("only compressed Codex logs are supported")
            s = readers.READERS[fmt].read(path, price_table=table, ledger=args.ledger, model=args.model)
        except (ValueError, OSError) as exc:
            if explicit:
                raise
            if path.suffix == ".zst":
                print(f"Skipping {path}: {exc}", file=sys.stderr)
            elif fmt:
                raise
            continue
        if days:
            # Keep original indexes so outcome checkpoints still refer to the same calls.
            mtime = path.stat().st_mtime
            s.steps = [step for step in s.steps if cutoff <= (step.t or mtime) <= now]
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
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("report", "replay", "convert", "-h", "--help", "--version"):
        argv.insert(0, "report")  # `spendtrace` and `spendtrace --html out.html` mean `spendtrace report ...`
    ap = argparse.ArgumentParser(prog="spendtrace", description="Find AI coding agent spend that bought nothing. "
                                 "With no arguments, reports on this machine's Claude Code and Codex sessions.")
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, text in (("report", "what was spent and what it bought (the default)"),
                       ("replay", "what stopping idle sessions early would have saved"),
                       ("convert", "rewrite logs in spendtrace's own step format")):
        p = sub.add_parser(name, help=text)
        p.add_argument("logs", nargs="*" if name != "convert" else "+",
                       help="log files, or directories searched for *.jsonl and *.jsonl.zst (default: Claude Code and Codex sessions)")
        p.add_argument("--format", choices=sorted(readers.READERS))
        p.add_argument("--prices", help="JSON file of USD per million tokens by model")
        p.add_argument("--ledger", help="rounds format: JSONL of priced calls (t, model, in, out, usd)")
        p.add_argument("--model", default="", help="rounds format: model to price by when there is no ledger")
    for name in ("report", "replay"):
        p = sub.choices[name]
        p.add_argument("--outcomes", nargs="+", help="outcome files, or directories searched for outcomes.json*")
        p.add_argument("--json", action="store_true", help="print JSON instead of Markdown")
        p.add_argument("--days", type=int, help="only calls in the last N days (0: all) "
                       "(default: 30 when no logs are named, otherwise all)")
    rp = sub.choices["report"]
    rp.add_argument("--pass-score", type=float, default=1.0, help="a session passes at this score (default 1.0)")
    rp.add_argument("--html", help="also write a self-contained HTML report to this file")
    rp.add_argument("--top", type=int, default=15, help="sessions to list and detail, largest first (0: all)")
    rp.add_argument("--min-dead-end", type=int, default=5)
    rp.add_argument("--min-loop", type=int, default=3)
    rp.add_argument("--min-stall", type=int, default=10)
    pl = sub.choices["replay"]
    pl.add_argument("--idle", type=int, default=12, help="stop after this many steps without new file content (0: off)")
    pl.add_argument("--repeats", type=int, default=4, help="stop after this many repeat steps in a row (0: off)")
    sub.choices["convert"].add_argument("--out", required=True, help="directory for <session>.steps.jsonl files")
    args = ap.parse_args(argv)
    if args.cmd == "convert":
        args.days = None

    if not args.logs:
        args.logs = [str(d) for d in default_dirs()]
        if not args.logs:
            print("No Claude Code (~/.claude/projects) or Codex (~/.codex/sessions) logs on this machine.\n"
                  "Name a log file or folder: spendtrace report path/to/logs", file=sys.stderr)
            return 1
        args.days = args.days if args.days is not None else 30
        print(f"Reading {' and '.join(args.logs)}, last {args.days} days.", file=sys.stderr)
    try:
        sessions = _load(args)
    except (ValueError, OSError) as exc:
        ap.error(str(exc))
    if not sessions:
        print("No model calls found in " + ", ".join(args.logs) + (f" in the last {args.days} days (try --days 365)" if args.days else ""),
              file=sys.stderr)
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
    print(json.dumps(summaries, indent=2) if args.json else report.markdown(summaries, args.top))
    if args.html:
        print(f"Wrote {args.html}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
