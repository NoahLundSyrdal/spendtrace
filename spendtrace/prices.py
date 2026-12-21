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


# AWS AmazonBedrockFoundationModels, standard regional inference, 2026-12-18.
# Limit the premium to models with verified regional rates. Older Claude models
# and other providers do not necessarily have a global/regional price split.
_REGIONAL_CLAUDE = {
    "claude-haiku-4-5", "claude-haiku-5-5",
    "claude-sonnet-4-5", "claude-sonnet-4-6", "claude-sonnet-5", "claude-sonnet-5-5",
    "claude-opus-4-5", "claude-opus-4-6", "claude-opus-4-7", "claude-opus-4-8",
    "claude-opus-5", "claude-opus-5-5",
    "claude-fable-5", "claude-fable-5-1", "claude-fable-5-2",
    "claude-mythos-5", "claude-mythos-5-1", "claude-mythos-5-2",
}


def _match(table, model: str) -> str | None:
    if model in table:
        return model
    names = (k for k in table if model.startswith(k) and _VERSION.fullmatch(model[len(k):]))
    return max(names, key=len, default=None)


def lookup(table, model: str) -> dict[str, float] | None:
    region = _REGION.match(model)
    # Prefer explicit profile and provider prices, including dated/versioned IDs.
    if region:
        key = _match(table, model)
        if key is not None:
            return table[key]
        model = model[region.end():]
    if model.startswith("anthropic."):
        key = _match(table, model)
        if key is not None:
            return table[key]
        model = model[len("anthropic."):]
    key = _match(table, model)
    if key is None:
        return None
    price = table[key]
    # load() shallow-copies the defaults. A replacement from --prices is final.
    if region and region[1] != "global" and key in _REGIONAL_CLAUDE and price is _LISTED["models"][key]:
        return {k: round(v * 1.1, 8) for k, v in price.items()}
    return price


# OpenAI standard tier, https://developers.openai.com/api/docs/pricing
_LONG_CONTEXT = {"gpt-6.3-astra", "gpt-6.2-astra", "gpt-6.2-sol", "gpt-6.1-terra", "gpt-6-luna"}


def request_rates(table, model: str, input_tokens: int):
    """Select rates for the entire request, including tokens served from cache."""
    p = lookup(table, model)
    if p is None or input_tokens <= 272_000:
        return p
    # A custom price is a final rate, just as for Bedrock regional pricing.
    base = _match(_LISTED["models"], model)
    if base in _LONG_CONTEXT and p is _LISTED["models"][base]:
        return {k: v * (1.5 if k == "out" else 2) for k, v in p.items()}
    return p


def cost(table, model: str, in_tokens: int, out_tokens: int, cache_read: int = 0, cache_write: int = 0) -> float | None:
    """`in_tokens` excludes cached tokens; those are passed separately."""
    p = request_rates(table, model, in_tokens + cache_read + cache_write)
    if p is None:
        return None
    return (
        in_tokens * p["in"]
        + out_tokens * p["out"]
        + cache_read * p.get("cache_read", p["in"])
        + cache_write * p.get("cache_write", p["in"])
    ) / 1e6
