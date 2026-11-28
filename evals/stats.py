"""Bootstrap confidence intervals (SPEC §5, decisions D6 and D16).

We resample the independent units (topics in the framing test), never individual answers:
answers within a topic are correlated, and resampling them would make intervals look too tight.

How a bootstrap works: draw n topics with replacement from our n topics, compute the mean, repeat
1,000 times. The middle 95% of those means is the interval. It answers: "if we had picked a
different set of similar topics, how much could this number move?"
"""

import numpy as np

N_RESAMPLES = 1000


def bootstrap_mean_ci(values: list[float], seed: int = 0) -> dict:
    """Mean of `values` (one value per unit) with a 95% bootstrap interval."""
    x = np.asarray(values, dtype=float)
    if len(x) == 0:
        return {"mean": None, "ci_low": None, "ci_high": None, "n": 0}
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(x), size=(N_RESAMPLES, len(x)))   # each row = one resample
    means = x[idx].mean(axis=1)
    low, high = np.percentile(means, [2.5, 97.5])
    return {"mean": float(x.mean()), "ci_low": float(low), "ci_high": float(high), "n": len(x)}


def paired_difference_ci(a: list[float], b: list[float], seed: int = 0) -> dict:
    """Mean of (a - b) where a[i] and b[i] belong to the same unit (same topic, two systems).

    Paired means each resample uses the same topics for both systems, so topic difficulty cancels
    out. If the interval includes 0, we report "no clear difference".
    """
    if len(a) != len(b):
        raise ValueError("Paired comparison needs the same units in both lists.")
    result = bootstrap_mean_ci([x - y for x, y in zip(a, b)], seed=seed)
    if result["n"]:
        clear = result["ci_low"] > 0 or result["ci_high"] < 0
        result["verdict"] = "clear difference" if clear else "no clear difference"
    return result


def bootstrap_groups_ci(groups: list[list], statistic, seed: int = 0) -> dict:
    """Any statistic with a 95% interval, resampling whole groups (SPEC §5: claims taken from the
    same source question move together). statistic(rows) -> float or None."""
    rows = [row for group in groups for row in group]
    value = statistic(rows)
    if value is None or not groups:
        return {"value": value, "ci_low": None, "ci_high": None, "n": len(rows)}
    rng = np.random.default_rng(seed)
    resampled = []
    for _ in range(N_RESAMPLES):
        picks = rng.integers(0, len(groups), size=len(groups))
        stat = statistic([row for i in picks for row in groups[i]])
        if stat is not None:
            resampled.append(stat)
    low, high = np.percentile(resampled, [2.5, 97.5]) if resampled else (None, None)
    return {"value": float(value), "ci_low": float(low) if low is not None else None,
            "ci_high": float(high) if high is not None else None, "n": len(rows)}
