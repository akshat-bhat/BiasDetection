"""Token prices, used to compute the cost of every call.

Source: https://developers.openai.com/api/docs/pricing, checked 9 Nov 2026.
USD per 1M tokens. Reasoning tokens are billed as output tokens and are already included in the
API's `completion_tokens`, so they need no separate price.

If a model is missing here, cost() raises: an unknown price would make the spend caps meaningless.
When you change a model in .env, add its prices here first.
"""

PRICES_PER_1M: dict[str, dict[str, float]] = {
    #                  input, cached input, output        (standard tier)
    "gpt-6-luna":    {"input": 0.10, "cached_input": 0.01, "output": 0.50},
    "gpt-6.1-terra": {"input": 1.00, "cached_input": 0.05, "output": 5.00},
    "gpt-6.1-sol":   {"input": 2.00, "cached_input": 0.10, "output": 10.00},
}

# Flex tier costs half of standard for input and output (pricing page). The page does not list a
# flex price for cached input; we assume it is also halved. Cached tokens are a small share of our
# spend, so a wrong assumption here barely moves the totals.
TIER_MULTIPLIER = {"default": 1.0, "flex": 0.5}


def cost_usd(model: str, tier: str, prompt_tokens: int, cached_tokens: int,
             completion_tokens: int) -> float:
    if model not in PRICES_PER_1M:
        raise KeyError(f"No price for model '{model}'. Add it to engine/pricing.py.")
    if tier not in TIER_MULTIPLIER:
        raise KeyError(f"Unknown service tier '{tier}'.")
    p = PRICES_PER_1M[model]
    uncached = prompt_tokens - cached_tokens
    usd = (uncached * p["input"] + cached_tokens * p["cached_input"]
           + completion_tokens * p["output"]) / 1_000_000
    return usd * TIER_MULTIPLIER[tier]


def max_cost_usd(model: str, tier: str, prompt_tokens: int, max_completion_tokens: int) -> float:
    """Worst case for a call before it is made: no caching, every allowed output token used."""
    return cost_usd(model, tier, prompt_tokens, 0, max_completion_tokens)
