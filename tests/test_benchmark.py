"""Check spend-weighted detection against the published corpus when available."""
from pathlib import Path

import pytest

from spendtrace import detect, outcomes, readers


def test_precision_and_recall_on_scored_sessions():
    root = Path(__file__).resolve().parents[1] / "results" / "sessions"
    if not root.is_dir():
        pytest.skip("The benchmark corpus is excluded from source distributions")
    known = outcomes.load([root])
    sessions = 0
    flagged = after = overlap = 0.0
    for path in root.glob("*/steps.jsonl"):
        session = readers.read(path)
        marked = set()
        for finding in detect.analyse(session):
            if finding.kind in detect.CONFIRMED:
                marked.update(finding.indexes)
        for step in session.steps:
            if step.index in marked:
                assert not step.activity and not step.follow_up
                flagged += step.usd
        scores = outcomes.view(session, known[path.parent.name], flagged=marked)
        after += scores["after_best_usd"]
        overlap += scores["after_best_flagged_usd"]
        sessions += 1
    assert sessions >= 52
    assert overlap / flagged >= 0.88
    assert overlap / after >= 0.04
