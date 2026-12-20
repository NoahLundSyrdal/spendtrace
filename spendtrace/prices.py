"""USD per million tokens, at list price. Models not listed are reported in tokens only, never guessed.

Pass --prices FILE to add or override: {"model-name": {"in": 2.0, "out": 10.0, "cache_read": 0.2, "cache_write": 2.5}}
"""
from __future__ import annotations

import json
import re
from pathlib import Path

_LISTED = json.loads((Path(__file__).parent / "prices.json").read_text())

PRICES: dict[str, dict[str, float]] = {
    **_LISTED["models"],  # Anthropic and OpenAI list prices; see tools/update_prices.py
    # Amazon Bedrock on-demand, us-east-1, from the AWS price list on 2026-12-20.
    "qwen.qwen3-coder-next": {"in": 0.50, "out": 1.20},
    "deepseek.v3.2": {"in": 0.62, "out": 1.85},
    "zai.glm-4.7": {"in": 0.60, "out": 2.20},
    "moonshotai.kimi-k2.5": {"in": 0.60, "out": 3.00},
    "mistral.mistral-large-3-675b-instruct": {"in": 0.50, "out": 1.50},
    "minimax.minimax-m2.5": {"in": 0.30, "out": 1.20},
    "openai.gpt-oss-120b": {"in": 0.15, "out": 0.60},
    "amazon.nova-pro": {"in": 0.80, "out": 3.20},
}


_REGION = re.compile(r"^(us|eu|apac|au|jp|global)\.")  # Bedrock inference-profile prefix

_VERSION = re.compile(r"([-:@]v?\d[\w.:]*)*")


def load(path: str | None) -> dict[str, dict[str, float]]:
    table = dict(PRICES)
    if path:
        table.update(json.loads(Path(path).read_text()))
    return table


def lookup(table, model: str) -> dict[str, float] | None:
    model = _REGION.sub("", model)
    if model not in table and model.startswith("anthropic."):  # Claude on Bedrock: anthropic.claude-...-v1:0
        model = model[len("anthropic."):]
    p = table.get(model)
    if p is None:  # the longest listed name followed only by a version or date, e.g. -v1:0 or -2025-04-14
        names = [k for k in table if model.startswith(k) and _VERSION.fullmatch(model[len(k):])]
        p = table[max(names, key=len)] if names else None
    return p


def cost(table, model: str, in_tokens: int, out_tokens: int, cache_read: int = 0, cache_write: int = 0) -> float | None:
    """`in_tokens` excludes cached tokens; those are passed separately."""
    p = lookup(table, model)
    if p is None:
        return None
    return (
        in_tokens * p["in"]
        + out_tokens * p["out"]
        + cache_read * p.get("cache_read", p["in"])
        + cache_write * p.get("cache_write", p["in"])
    ) / 1e6
