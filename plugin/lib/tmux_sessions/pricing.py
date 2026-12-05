"""Fallback price table, used only when a transcript has no recorded cost for some usage.

USD per million tokens at first-party API list prices. Recorded cost-state values always win."""
from __future__ import annotations

import re
from typing import Optional

# model: (input, output, cache read, context window). Cache writes are 1.25x input (5m) and 2x input (1h).
MODELS = {
    "claude-fable-5-2": (8.0, 40.0, 0.20, 1_000_000),
    "claude-mythos-5-2": (8.0, 40.0, 0.20, 1_000_000),
    "claude-fable-5-1": (10.0, 50.0, 0.25, 1_000_000),
    "claude-mythos-5-1": (10.0, 50.0, 0.25, 1_000_000),
    "claude-fable-5": (10.0, 50.0, 1.0, 1_000_000),
    "claude-opus-5-5": (4.0, 20.0, 0.20, 1_000_000),
    "claude-opus-5": (5.0, 25.0, 0.50, 1_000_000),
    "claude-opus-4-8": (5.0, 25.0, 0.50, 1_000_000),
    "claude-opus-4-7": (5.0, 25.0, 0.50, 1_000_000),
    "claude-opus-4-6": (5.0, 25.0, 0.50, 1_000_000),
    "claude-sonnet-5-5": (2.0, 10.0, 0.10, 1_000_000),
    "claude-sonnet-5": (2.0, 10.0, 0.20, 1_000_000),
    "claude-sonnet-4-6": (3.0, 15.0, 0.30, 1_000_000),
    "claude-haiku-5-5": (0.10, 0.50, 0.01, 1_000_000),
    "claude-haiku-4-5": (1.0, 5.0, 0.10, 200_000),
}
# Claude Haiku 5.5 has a second rate card for prompts above 100K tokens.
LONG_PROMPT = {"claude-haiku-5-5": (100_000, (0.50, 2.50, 0.05))}
FAST_DOUBLES = {"claude-opus-5-5", "claude-opus-5", "claude-fable-5-2", "claude-mythos-5-2"}


def normalize(model: Optional[str]) -> str:
    """Drop a context suffix such as [1m] and a trailing date."""
    m = re.sub(r"\[[^\]]*\]$", "", str(model or ""))
    return re.sub(r"-20\d{6}$", "", m)


def _n(usage: dict, key: str) -> int:
    v = usage.get(key)
    return v if isinstance(v, int) and v > 0 else 0


def tokens(usage: dict) -> dict:
    split = usage.get("cache_creation") if isinstance(usage.get("cache_creation"), dict) else {}
    write = _n(usage, "cache_creation_input_tokens")
    hour = _n(split, "ephemeral_1h_input_tokens")
    return {
        "input": _n(usage, "input_tokens"), "output": _n(usage, "output_tokens"),
        "cacheRead": _n(usage, "cache_read_input_tokens"), "cacheWrite": max(write, hour), "cacheWrite1h": hour,
    }


def estimate(model: str, usage: dict) -> Optional[float]:
    """Estimated USD for one message, or None for a model that is not in the table."""
    m = normalize(model)
    if m not in MODELS:
        return None
    inp, out, read, _window = MODELS[m]
    t = tokens(usage)
    if m in LONG_PROMPT:
        limit, rates = LONG_PROMPT[m]
        if t["input"] + t["cacheRead"] + t["cacheWrite"] > limit:
            inp, out, read = rates
    usd = (t["input"] * inp + t["output"] * out + t["cacheRead"] * read
           + (t["cacheWrite"] - t["cacheWrite1h"]) * inp * 1.25 + t["cacheWrite1h"] * inp * 2) / 1_000_000
    if usage.get("speed") == "fast" and m in FAST_DOUBLES:
        usd *= 2
    return usd


def context_window(model: str) -> Optional[int]:
    row = MODELS.get(normalize(model))
    return row[3] if row else None
