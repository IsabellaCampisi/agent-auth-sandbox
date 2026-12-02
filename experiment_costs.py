"""Estimated standard Anthropic token charges; not a provider billing cap."""
import math

RATES = {"claude-opus-5": {"input": 5, "output": 25},
         "claude-opus-4-6": {"input": 5, "output": 25},
         "claude-haiku-4-5-20251001": {"input": 1, "output": 5}}


class SpendingLimitReached(RuntimeError):
    pass


def cost(trace, model):
    result = {"input_tokens": 0, "output_tokens": 0, "cache_creation_input_tokens": 0,
              "cache_read_input_tokens": 0, "estimated_usd": 0.0, "missing_usage_responses": 0,
              "responses": len(trace.get("api_responses", []))}
    rates = RATES[model]
    for response in trace.get("api_responses", []):
        usage = response.get("usage")
        if not isinstance(usage, dict) or any(not isinstance(usage.get(k), int) or usage[k] < 0 for k in ("input_tokens", "output_tokens")):
            result["missing_usage_responses"] += 1
            continue
        for key in ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"):
            result[key] += usage.get(key, 0) or 0
        creation = usage.get("cache_creation_input_tokens", 0) or 0
        hourly = (usage.get("cache_creation") or {}).get("ephemeral_1h_input_tokens", 0) or 0
        result["estimated_usd"] += (rates["input"] * (usage["input_tokens"] +
            1.25 * (creation - hourly) + 2 * hourly + .1 * (usage.get("cache_read_input_tokens", 0) or 0)) +
            rates["output"] * usage["output_tokens"]) / 1_000_000
    return result


def total(cells):
    values = [cell.get("billing", {}) for cell in cells]
    keys = ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "estimated_usd", "missing_usage_responses", "responses")
    return {key: sum(value.get(key, 0) for value in values) for key in keys}


def validate_threshold(value):
    if not math.isfinite(value) or value <= 0:
        raise ValueError("Spending threshold must be a finite positive dollar amount")
