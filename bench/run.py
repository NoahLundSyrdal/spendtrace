"""Run agent sessions over models x tasks, then score every distinct state of the target files.

  python bench/run.py --models qwen.qwen3-coder-next deepseek.v3.2 --tasks cachetools tinydb --repeats 2 --limit 20

Sessions already finished are skipped, so the same command resumes an interrupted run.
"""
from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent.parent))

import agent  # noqa: E402
import tasks  # noqa: E402


def short(model: str) -> str:
    return model.split(".", 1)[-1].replace(":", "-")


def score_session(task: tasks.Task, out: Path) -> None:
    """Write outcomes.jsonl: the hidden score after every step."""
    cache_path = out / "scores.json"
    cache = json.loads(cache_path.read_text()) if cache_path.exists() else {}
    rows = [json.loads(line) for line in open(out / "truth.jsonl")]
    for h in dict.fromkeys(r["state"] for r in rows):
        if h not in cache:
            snap = out / "snapshots" / h
            files = {t: (snap / t).read_text() for t in task.targets if (snap / t).is_file()}
            cache[h] = tasks.evaluate(task, files, out / "scratch")
            cache_path.write_text(json.dumps(cache, indent=1))
    with open(out / "outcomes.jsonl", "w") as f:
        for r in rows:
            f.write(json.dumps({"session": out.name, "step": r["index"], "score": round(cache[r["state"]]["score"], 4),
                                "passed": cache[r["state"]]["passed"]}) + "\n")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", nargs="+", required=True)
    ap.add_argument("--tasks", nargs="+", default=list(tasks.LIBS))
    ap.add_argument("--repeats", type=int, default=1)
    ap.add_argument("--out", default=str(tasks.STATE / "sessions"))
    ap.add_argument("--limit", type=float, required=True, help="stop starting model calls at this total USD")
    ap.add_argument("--max-steps", type=int, default=80)
    ap.add_argument("--max-usd", type=float, default=2.5, help="per session")
    ap.add_argument("--workers", type=int, default=6)
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    ledger = agent.Ledger(out / "ledger.jsonl", args.limit)
    built = {name: tasks.build(name) for name in args.tasks}

    def one(job):
        name, model, repeat = job
        folder = out / f"{name}--{short(model)}--{repeat}"
        try:
            if not (folder / "meta.json").exists():
                meta = agent.run(built[name], model, folder, ledger, args.max_steps, args.max_usd)
                print(f"{meta['session']}: {meta['steps']} steps, ${meta['usd']:.2f}, {meta['ended']}; total ${ledger.total:.2f}", flush=True)
            if not (folder / "outcomes.jsonl").exists():
                score_session(built[name], folder)
                last = json.loads(open(folder / "outcomes.jsonl").read().splitlines()[-1])
                print(f"{folder.name}: final score {last['score']}", flush=True)
        except Exception as error:  # noqa: BLE001
            print(f"{folder.name}: FAILED {type(error).__name__}: {error}", flush=True)

    jobs = [(n, m, r) for r in range(args.repeats) for n in args.tasks for m in args.models]
    with ThreadPoolExecutor(args.workers) as pool:
        list(pool.map(one, jobs))
    print(f"ledger total ${ledger.total:.2f}")


if __name__ == "__main__":
    main()
