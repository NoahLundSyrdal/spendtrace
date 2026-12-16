"""USD per million tokens. Models not listed are reported in tokens only, never guessed.

Pass --prices FILE to add or override: {"model-name": {"in": 2.0, "out": 10.0, "cache_read": 0.2, "cache_write": 2.5}}
"""
from __future__ import annotations

import json
from pathlib import Path

PRICES: dict[str, dict[str, float]] = {
    "gpt-6-luna": {"in": 0.10, "out": 0.50},
    "gpt-6.1-terra": {"in": 1.00, "out": 5.00},
    "gpt-6.2-sol": {"in": 2.00, "out": 10.00},
    "gpt-4.1": {"in": 2.00, "out": 8.00},
    "gpt-4.1-mini": {"in": 0.40, "out": 1.60},
    "gpt-4o-mini": {"in": 0.15, "out": 0.60},
}


def load(path: str | None) -> dict[str, dict[str, float]]:
    table = dict(PRICES)
    if path:
        table.update(json.loads(Path(path).read_text()))
    return table


def cost(table, model: str, in_tokens: int, out_tokens: int, cache_read: int = 0, cache_write: int = 0) -> float | None:
    """`in_tokens` excludes cached tokens; those are passed separately."""
    p = table.get(model)
    if p is None:
        p = next((v for k, v in table.items() if model.startswith(k)), None)
    if p is None:
        return None
    return (
        in_tokens * p["in"]
        + out_tokens * p["out"]
        + cache_read * p.get("cache_read", p["in"])
        + cache_write * p.get("cache_write", p["in"])
    ) / 1e6
