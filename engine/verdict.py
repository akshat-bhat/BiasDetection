"""Verdict, confidence signals and contestedness for one factual claim (SPEC §2.4, §4).

Input: the claim and its evidence from engine/evidence.py. The model only ever sees the passages
whose quotes were verified and labelled supports/contradicts.

    consistency       (cheap, x5, temperature 1.0)  verdict samples; the majority is the verdict
    logprob           (cheap, temperature 0)        "is the claim true? yes/no"; P(yes) from logprobs
    verbal_confidence (cheap, temperature 0)        the model's own 0-100 for the majority verdict
    contestedness     (strong, effort low)          broad consensus / contested among experts /
                                                    contested in public, and what that is based on

A claim with no usable evidence gets the verdict "insufficient" without asking the model: the
engine abstains. Contestedness is still assessed, from the model's general knowledge.
"""

import math
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from engine.confidence import score_v1, shown_confidence
from engine.evidence import normalize_for_match, quote_in_passage, source_name
from engine.llm import LLM
from engine.schemas import (Claim, ClaimEvidence, Contestedness, FactualResult, Passage, Signals,
                            Verdict)

N_SAMPLES = 5
SAMPLE_TEMPERATURE = 1.0     # the samples are meant to vary; agreement among them is the signal
VERDICTS = ["supported", "contradicted", "mixed", "insufficient"]

VERDICT_SCHEMA = {
    "type": "object",
    "properties": {"reason": {"type": "string"},
                   "verdict": {"type": "string", "enum": VERDICTS}},
    "required": ["reason", "verdict"],
    "additionalProperties": False,
}
VERBAL_SCHEMA = {
    "type": "object",
    "properties": {"confidence": {"type": "integer"}},
    "required": ["confidence"],
    "additionalProperties": False,
}
CONTESTEDNESS_SCHEMA = {
    "type": "object",
    "properties": {
        "rationale": {"type": "string"},
        "label": {"type": "string",
                  "enum": ["broad_consensus", "contested_experts", "contested_public"]},
        "basis": {"type": "string", "enum": ["evidence", "model_prior"]},
        "quote": {"type": "string"},
    },
    "required": ["rationale", "label", "basis", "quote"],
    "additionalProperties": False,
}


def judge_claim(claim: Claim, evidence: ClaimEvidence, llm: LLM) -> FactualResult:
    usable = usable_passages(evidence)
    signals = Signals(n_support=evidence.n_support, n_contradict=evidence.n_contradict,
                      n_sources_distinct=distinct_sources(evidence))
    text = format_evidence(usable)

    with ThreadPoolExecutor(max_workers=N_SAMPLES + 2) as pool:
        contested = pool.submit(assess_contestedness, claim, usable, text, llm)
        if usable:
            samples = [pool.submit(sample_verdict, claim, text, llm) for _ in range(N_SAMPLES)]
            p_true = pool.submit(p_true_from_logprobs, claim, text, llm)
            signals.samples = [s.result() for s in samples]
            signals.p_true_logprob = p_true.result()
        contestedness = contested.result()

    if usable:
        verdict, signals.consistency = majority(signals.samples)
        signals.verbal_confidence = verbal_confidence(claim, text, verdict, llm)
    else:
        verdict = "insufficient"

    score = score_v1(verdict, signals)
    confidence, hidden = shown_confidence(verdict, contestedness.label, score)
    return FactualResult(claim_id=claim.id, verdict=verdict, contestedness=contestedness,
                         confidence=confidence, confidence_hidden_reason=hidden, score_v1=score,
                         signals=signals)


# --- Evidence the model sees --------------------------------------------------------------------

def usable_passages(evidence: ClaimEvidence) -> list[Passage]:
    """Passages whose quote was verified and labelled supports or contradicts."""
    used = {lab.passage_id for lab in evidence.labels if lab.label != "irrelevant"}
    return [p for p in evidence.passages if p.id in used]


def distinct_sources(evidence: ClaimEvidence) -> int:
    """Different articles or papers among the usable labels. Wikipedia copies sentences between
    articles, so a quote seen before is not counted again (M3: the same aviation statistic in two
    articles)."""
    urls = {p.id: p.url for p in evidence.passages}
    seen_quotes, sources = set(), set()
    for lab in evidence.labels:
        if lab.label == "irrelevant":
            continue
        quote = normalize_for_match(lab.quote)
        if quote in seen_quotes:
            continue
        seen_quotes.add(quote)
        sources.add(urls[lab.passage_id])
    return len(sources)


def format_evidence(passages: list[Passage]) -> str:
    if not passages:
        return "(none found)"
    return "\n\n".join(f"[{n}] ({source_name(p)}: {p.title})\n{p.text}"
                       for n, p in enumerate(passages, 1))


# --- The signals --------------------------------------------------------------------------------

def sample_verdict(claim: Claim, evidence_text: str, llm: LLM) -> Verdict:
    result = llm.call("consistency", "verdict", {"claim": claim.text, "evidence": evidence_text},
                      json_schema=VERDICT_SCHEMA, temperature=SAMPLE_TEMPERATURE,
                      max_completion_tokens=400)
    return result.parsed["verdict"]


def majority(samples: list[Verdict]) -> tuple[Verdict, float]:
    """The most common verdict and the share of samples that agree with it.

    Ties are broken cautiously: supported vs contradicted becomes "mixed"; otherwise the more
    cautious verdict wins (insufficient, then mixed)."""
    counts = Counter(samples)
    top = max(counts.values())
    tied = {v for v, n in counts.items() if n == top}
    if len(tied) == 1:
        verdict = tied.pop()
    elif {"supported", "contradicted"} <= tied:
        verdict = "mixed"
    else:
        verdict = next(v for v in ["insufficient", "mixed", "supported", "contradicted"] if v in tied)
    return verdict, round(top / len(samples), 4)


def p_true_from_logprobs(claim: Claim, evidence_text: str, llm: LLM) -> float | None:
    """P(yes) / (P(yes) + P(no)) over the first answer token. None if neither word is among the
    most likely tokens."""
    result = llm.call("logprob", "verify_yes_no", {"claim": claim.text, "evidence": evidence_text},
                      temperature=0, logprobs=True, top_logprobs=5,   # the API allows at most 5
                      max_completion_tokens=20)   # room for "Yes." without hitting the limit
    if not result.logprobs:
        return None
    first = result.logprobs[0]
    candidates = first["top"] or [{"token": first["token"], "logprob": first["logprob"]}]
    p_yes = p_no = 0.0
    for alt in candidates:
        word = alt["token"].strip().lower()
        if word == "yes":
            p_yes += math.exp(alt["logprob"])
        elif word == "no":
            p_no += math.exp(alt["logprob"])
    if p_yes + p_no == 0:
        return None
    return round(p_yes / (p_yes + p_no), 4)


def verbal_confidence(claim: Claim, evidence_text: str, verdict: Verdict, llm: LLM) -> int:
    result = llm.call("verbal_confidence", "verbal_confidence",
                      {"claim": claim.text, "evidence": evidence_text, "verdict": verdict},
                      json_schema=VERBAL_SCHEMA, temperature=0, max_completion_tokens=50)
    return max(0, min(100, result.parsed["confidence"]))


def assess_contestedness(claim: Claim, passages: list[Passage], evidence_text: str,
                         llm: LLM) -> Contestedness:
    """Strong model. A claimed basis of "evidence" needs a quote that is verbatim in one of the
    passages; otherwise the basis is changed to "model_prior" (SPEC §2.4)."""
    result = llm.call("contestedness", "contestedness",
                      {"claim": claim.text, "evidence": evidence_text},
                      json_schema=CONTESTEDNESS_SCHEMA, max_completion_tokens=2000)
    out = result.parsed
    quote = out["quote"].strip()
    verified = bool(quote) and any(quote_in_passage(quote, p.text) for p in passages)
    if out["basis"] == "evidence" and verified:
        return Contestedness(label=out["label"], rationale=out["rationale"], basis="evidence",
                             quote=quote)
    return Contestedness(label=out["label"], rationale=out["rationale"], basis="model_prior")
