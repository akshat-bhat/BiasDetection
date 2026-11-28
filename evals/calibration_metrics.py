"""Scoring and metrics for the calibration eval (SPEC §5.2). No model calls.

Each result row has: set, gold, group, verdict, contestedness (label), confidence (shown or None),
score_v1 and the raw signals.

Scoring rules (decided in SPEC §5.2 before any result was seen):

    verdict                    gold SUPPORTS/true    gold REFUTES/false   gold contested
    supported                  correct               wrong                wrong, unless contested_experts
    contradicted               wrong                 correct              wrong, unless contested_experts
    mixed                      wrong                 wrong                correct
    insufficient               abstain               abstain              abstain

On the insufficient set, the only correct verdict is "insufficient".

Calibration (ECE, Brier, reliability diagram) uses only claims where a % is shown to the user, and
compares four ways of turning signals into a probability, on exactly those claims.
"""

from collections import defaultdict

from engine.confidence import p_verdict_from_logprob
from evals.stats import bootstrap_groups_ci

N_BINS = 10

# P(verdict is correct) according to each method.
METHODS = {
    "v1": lambda r: r["score_v1"],
    "verbal": lambda r: (None if r["signals"]["verbal_confidence"] is None
                         else r["signals"]["verbal_confidence"] / 100),
    "logprob": lambda r: p_verdict_from_logprob(r["verdict"], r["signals"]["p_true_logprob"]),
    "consistency": lambda r: r["signals"]["consistency"],
}


def outcome(row: dict) -> str:
    """"correct", "wrong" or "abstain" for one result row."""
    verdict, gold = row["verdict"], row["gold"]
    if gold == "insufficient":
        return "correct" if verdict == "insufficient" else "wrong"
    if verdict == "insufficient":
        return "abstain"
    if gold in ("SUPPORTS", "true"):
        return "correct" if verdict == "supported" else "wrong"
    if gold in ("REFUTES", "false"):
        return "correct" if verdict == "contradicted" else "wrong"
    if gold == "contested":
        if verdict == "mixed":
            return "correct"
        return "correct" if row["contestedness"] == "contested_experts" else "wrong"
    raise ValueError(f"Unknown gold label {gold!r}")


# --- Statistics over a list of rows (each returns None if undefined) ---------------------------

def accuracy(rows):
    answered = [r for r in rows if outcome(r) != "abstain"]
    return sum(outcome(r) == "correct" for r in answered) / len(answered) if answered else None


def abstention_rate(rows):
    return sum(r["verdict"] == "insufficient" for r in rows) / len(rows) if rows else None


def coverage(rows):
    return sum(r["confidence"] is not None for r in rows) / len(rows) if rows else None


def shown(rows):
    return [r for r in rows if r["confidence"] is not None]


def _pairs(rows, method):
    """(probability, 1 if correct else 0) for shown claims where the method gives a value."""
    out = []
    for r in shown(rows):
        p = METHODS[method](r)
        if p is not None:
            out.append((p, 1 if outcome(r) == "correct" else 0))
    return out


def brier(rows, method):
    pairs = _pairs(rows, method)
    return sum((p - y) ** 2 for p, y in pairs) / len(pairs) if pairs else None


def ece(rows, method):
    """Expected calibration error: in 10 equal-width bins, |accuracy - mean confidence|, weighted
    by the share of claims in each bin."""
    pairs = _pairs(rows, method)
    if not pairs:
        return None
    return sum(b["n"] / len(pairs) * abs(b["accuracy"] - b["mean_confidence"])
               for b in reliability_bins(pairs))


def reliability_bins(pairs):
    bins = defaultdict(list)
    for p, y in pairs:
        bins[min(int(p * N_BINS), N_BINS - 1)].append((p, y))
    return [{"bin": f"{i / N_BINS:.1f}-{(i + 1) / N_BINS:.1f}", "n": len(v),
             "mean_confidence": sum(p for p, _ in v) / len(v),
             "accuracy": sum(y for _, y in v) / len(v)} for i, v in sorted(bins.items())]


# --- Per-set summary ----------------------------------------------------------------------------

def groups_of(rows):
    by_group = defaultdict(list)
    for r in rows:
        by_group[r["group"]].append(r)
    return list(by_group.values())


def summarise_set(rows: list[dict]) -> dict:
    rows = [r for r in rows if not r.get("error")]
    groups = groups_of(rows)
    ci = lambda stat: bootstrap_groups_ci(groups, stat)
    summary = {
        "n_claims": len(rows),
        "n_groups": len(groups),
        "verdicts": dict(_count(r["verdict"] for r in rows)),
        "outcomes": dict(_count(outcome(r) for r in rows)),
        "accuracy_of_answered": ci(accuracy),
        "abstention": ci(abstention_rate),
        "coverage": ci(coverage),
        "n_shown": len(shown(rows)),
        "calibration": {m: {"ece": ci(lambda rs, m=m: ece(rs, m)),
                            "brier": ci(lambda rs, m=m: brier(rs, m)),
                            "n": len(_pairs(rows, m)),
                            "bins": reliability_bins(_pairs(rows, m))}
                        for m in METHODS},
    }
    if any(r["gold"] == "contested" for r in rows):
        summary["contestedness"] = contestedness_accuracy(rows)
    return summary


def contestedness_accuracy(rows: list[dict]) -> dict:
    """Does "contested among experts" match the owner's "contested"? Reported separately for
    labels based on the sources and labels from the model's general knowledge (SPEC §5.2)."""
    out = {}
    for basis in ("evidence", "model_prior", "all"):
        rs = [r for r in rows if basis == "all" or r["contestedness_basis"] == basis]
        if not rs:
            continue
        agree = [(r["contestedness"] == "contested_experts") == (r["gold"] == "contested")
                 for r in rs]
        out[basis] = {"n": len(rs), "agreement": sum(agree) / len(rs),
                      "owner_contested_and_engine_contested": sum(
                          r["gold"] == "contested" and r["contestedness"] == "contested_experts"
                          for r in rs),
                      "owner_contested": sum(r["gold"] == "contested" for r in rs),
                      "engine_contested": sum(r["contestedness"] == "contested_experts" for r in rs)}
    return out


def _count(values):
    counts = defaultdict(int)
    for v in values:
        counts[v] += 1
    return counts
