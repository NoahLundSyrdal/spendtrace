"""Check the log-only findings and the stop rules against the hidden score of every step.

  python bench/measure.py results/sessions

Truth: a step is wasted when it comes after the step where the session first reached its best score.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from spendtrace import detect, guard, outcomes, readers  # noqa: E402


def main(root: Path) -> None:
    known = outcomes.load([root])
    sessions = []
    for path in sorted(root.glob("*/steps.jsonl")):
        s = readers.READERS["steps"].read(path)
        s.name = path.parent.name
        if s.name in known and s.steps:
            sessions.append(s)
    total = flagged = wasted = both = 0.0
    by_model: dict[str, list] = {}
    for s in sessions:
        o = known[s.name]
        marked = {i for f in detect.analyse(s) if f.kind in detect.CONFIRMED for i in f.indexes}
        v = outcomes.view(s, o, flagged=marked)
        total += s.usd
        flagged += sum(x.usd for x in s.steps if x.index in marked)
        wasted += v["after_best_usd"]
        both += v["after_best_flagged_usd"]
        m = by_model.setdefault(s.steps[0].model, [0, 0.0, 0.0, 0.0, 0])
        m[0] += 1; m[1] += s.usd; m[2] += v["after_best_usd"]; m[3] += o.score; m[4] += int(v["lost_score"] > 0)  # noqa: E702
    print(f"{len(sessions)} sessions, ${total:.2f}\n")
    print("| Model | Sessions | Spend | Mean final score | Spent after best score | Share | Ended below their best |\n|---|---:|---:|---:|---:|---:|---:|")
    for name, (n, usd, after, score, lost) in sorted(by_model.items()):
        print(f"| {name} | {n} | ${usd:.2f} | {score / n:.0%} | ${after:.2f} | {after / usd:.0%} | {lost} |")
    print(f"| all | {len(sessions)} | ${total:.2f} | {sum(known[s.name].score for s in sessions) / len(sessions):.0%} | ${wasted:.2f} | {wasted / total:.0%} | |")
    print(f"\nLog-only findings flag ${flagged:.2f}. ${both:.2f} of that is after the best score: "
          f"precision {both / flagged if flagged else 0:.0%}, recall {both / wasted if wasted else 0:.0%}.\n")
    print("| Stop rule | Sessions stopped | Saved | Share of spend | Sessions with a lower score | Mean score as run | Mean score if stopped |\n|---|---:|---:|---:|---:|---:|---:|")
    rules = [("marked finished only", dict(idle=None, repeats=None))]
    rules += [(f"{n} steps without new file content", dict(idle=n, repeats=None)) for n in (5, 8, 12, 16, 20, 30)]
    rules += [(f"{n} repeat steps in a row", dict(idle=None, repeats=n)) for n in (2, 3, 4)]
    for label, rule in rules:
        rows = [guard.replay(s, known[s.name].checkpoints, **rule) for s in sessions]
        saved = sum(r["saved_usd"] for r in rows)
        print(f"| {label} | {sum(r['stop_step'] is not None for r in rows)} | ${saved:.2f} | {saved / total:.0%} | "
              f"{sum(r['score'] < r['final_score'] for r in rows)} | {sum(r['final_score'] for r in rows) / len(rows):.1%} | "
              f"{sum(r['score'] for r in rows) / len(rows):.1%} |")
    print(f"| ceiling: stop at the best score (needs the score) | {len(sessions)} | ${wasted:.2f} | {wasted / total:.0%} | 0 | | |")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
