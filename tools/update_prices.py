"""Regenerate spendtrace/prices.json: list prices of Anthropic and OpenAI models, USD per million tokens.

Source: LiteLLM's model_prices_and_context_window.json (MIT licence).
  python tools/update_prices.py
"""
import json
import re
import urllib.request
from datetime import date
from pathlib import Path

URL = "https://raw.githubusercontent.com/BerriAI/litellm/main/model_prices_and_context_window.json"
OUT = Path(__file__).parent.parent / "spendtrace" / "prices.json"
SKIP = re.compile(r"audio|realtime|search|image|tts|transcribe|embedding|moderation|latest$|^ft:")
DATED = re.compile(r"-(\d{4}-\d{2}-\d{2}|\d{8}|\d{4})$")


def main() -> None:
    data = json.load(urllib.request.urlopen(URL, timeout=60))
    models = {}
    for name, row in sorted(data.items()):
        if row.get("litellm_provider") not in ("anthropic", "openai") or row.get("mode") not in ("chat", "responses"):
            continue
        if "/" in name or SKIP.search(name) or not row.get("input_cost_per_token"):
            continue
        price = {"in": row["input_cost_per_token"], "out": row.get("output_cost_per_token") or 0,
                 "cache_read": row.get("cache_read_input_token_cost"), "cache_write": row.get("cache_creation_input_token_cost")}
        # A dated name is listed under its undated name, unless that one has its own row.
        base = DATED.sub("", name)
        if base != name and (base in data or base in models):
            continue
        models[base] = {k: round(v * 1e6, 6) for k, v in price.items() if v}
    OUT.write_text(json.dumps({"source": URL, "fetched": date.today().isoformat(), "models": models}, indent=1) + "\n")
    print(len(models), "models")


if __name__ == "__main__":
    main()
