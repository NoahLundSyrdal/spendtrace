"""spendtrace's own format: one Step per line. Convert any other log to this to analyse it."""
from __future__ import annotations

import json
from pathlib import Path

from .. import prices
from ..model import Session, Step


def read(path: Path, price_table=None, **_) -> Session:
    table = price_table or prices.PRICES
    out = []
    for line in open(path):
        if line.strip():
            s = Step.from_dict(json.loads(line))
            if s.usd is None:
                s.usd = prices.cost(table, s.model, s.in_tokens, s.out_tokens, s.cache_read_tokens, s.cache_write_tokens)
            out.append(s)
    return Session(path.stem, out)
