"""How sure the engine is about a factual verdict (SPEC §4). Pure functions, no model calls.

Confidence means: the probability that the verdict is correct. It is only defined, and only shown,
where "correct" has a testable meaning:

    verdict supported or contradicted, not contested by experts   -> a % is shown
    mixed                                                          -> evidence counts instead
    insufficient                                                   -> "no claim made"
    any verdict that is contested among experts                    -> "experts disagree"

The raw signals (engine/verdict.py) are always logged next to the score, so the formula below can
be replaced (v2 in SPEC §4) without rerunning anything.
"""

from engine.schemas import ContestednessLabel, Signals, Verdict

# Weights of the v1 formula. Hand-set, not fitted: a placeholder to be tested by the calibration
# eval, not a claim about what the right weights are.
WEIGHT_LOGPROB = 0.4
WEIGHT_CONSISTENCY = 0.3
WEIGHT_EVIDENCE = 0.3
SOURCES_FOR_FULL_CREDIT = 3      # agreeing sources needed for the full evidence term

HIDDEN_REASONS = {
    "mixed": "The sources disagree with each other.",
    "insufficient": "No usable evidence found; no claim made.",
    "contested_experts": "Experts disagree, so there is no settled answer to be confident about.",
}


def p_verdict_from_logprob(verdict: Verdict, p_true: float | None) -> float | None:
    """P(verdict is correct) according to the yes/no logprob: P(yes) for "supported",
    P(no) for "contradicted"."""
    if p_true is None or verdict not in ("supported", "contradicted"):
        return None
    return p_true if verdict == "supported" else 1 - p_true


def evidence_term(verdict: Verdict, signals: Signals) -> float | None:
    """Share of the labelled evidence that agrees with the verdict, scaled down when it rests on
    fewer than SOURCES_FOR_FULL_CREDIT different sources."""
    if verdict not in ("supported", "contradicted"):
        return None
    total = signals.n_support + signals.n_contradict
    if total == 0:
        return 0.0
    agreeing = signals.n_support if verdict == "supported" else signals.n_contradict
    return agreeing / total * min(1.0, signals.n_sources_distinct / SOURCES_FOR_FULL_CREDIT)


def score_v1(verdict: Verdict, signals: Signals) -> float | None:
    """v1: weighted average of the logprob, consistency and evidence terms that are available,
    kept between 0.01 and 0.99. None for verdicts that have no testable "correct"."""
    if verdict not in ("supported", "contradicted"):
        return None
    terms = [(WEIGHT_LOGPROB, p_verdict_from_logprob(verdict, signals.p_true_logprob)),
             (WEIGHT_CONSISTENCY, signals.consistency),
             (WEIGHT_EVIDENCE, evidence_term(verdict, signals))]
    available = [(w, x) for w, x in terms if x is not None]
    if not available:
        return None
    score = sum(w * x for w, x in available) / sum(w for w, _ in available)
    return round(min(0.99, max(0.01, score)), 4)


def shown_confidence(verdict: Verdict, contestedness: ContestednessLabel,
                     score: float | None) -> tuple[float | None, str | None]:
    """(confidence to show, reason it is hidden). Exactly one of the two is None."""
    if contestedness == "contested_experts":
        return None, "contested_experts"
    if verdict in ("mixed", "insufficient"):
        return None, verdict
    if score is None:
        return None, "insufficient"
    return score, None
