"""Evidence for one factual claim (SPEC §2.2-2.3).

    queries       (cheap model)  1-3 search queries for the claim
    retrieve      (code)         Wikipedia + Semantic Scholar, split into passages
    bm25          (code)         keep the 12 passages that match the claim best
    relevance     (cheap model)  score those 12 from 0 to 3 in one call; keep up to 6 scoring >= 1
    support_check (cheap model)  one call per kept passage: supports / contradicts / irrelevant,
                                 plus a quote copied from the passage
    verify quote  (code)         the quote must appear verbatim in the passage; if it doesn't,
                                 the label becomes "irrelevant" and the event counts as quote_failed

A failed quote is either "stitched" (real sentences that are not next to each other, joined) or
"not_found" (at least one sentence is not in the passage). Both lose their label, because joining
distant sentences can change what a source says. Only "not_found" is fabrication; its rate is the
fabrication rate. Neither shows whether a real quote actually supports its label; that needs a
person (owner spot check, M7).

The verdict, confidence signals and contestedness come in Milestone 4.
"""

import re
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor

from engine.llm import LLM
from engine.retrieve import Fetcher, bm25_top, retrieve
from engine.schemas import Claim, ClaimEvidence, Passage, SupportLabel

MAX_QUERIES = 3
MAX_KEPT = 6                 # passages that go to the support check
MIN_RELEVANCE = 1            # a passage scored 0 ("unrelated") is never support-checked
# These three steps extract and classify; they should give the same result for the same input,
# so they run at temperature 0 (D36). Only the verdict samples in Milestone 4 are meant to vary.
TEMPERATURE = 0

QUERIES_SCHEMA = {
    "type": "object",
    "properties": {"queries": {"type": "array", "items": {"type": "string"}}},
    "required": ["queries"],
    "additionalProperties": False,
}

RELEVANCE_SCHEMA = {
    "type": "object",
    "properties": {"scores": {"type": "array", "items": {
        "type": "object",
        "properties": {"passage": {"type": "integer"},
                       "score": {"type": "integer", "enum": [0, 1, 2, 3]}},
        "required": ["passage", "score"],
        "additionalProperties": False}}},
    "required": ["scores"],
    "additionalProperties": False,
}

# "quote" comes first so the model picks the sentence before it labels it.
SUPPORT_SCHEMA = {
    "type": "object",
    "properties": {"quote": {"type": "string"},
                   "label": {"type": "string", "enum": ["supports", "contradicts", "irrelevant"]}},
    "required": ["quote", "label"],
    "additionalProperties": False,
}


def gather_evidence(claim: Claim, llm: LLM, fetcher: Fetcher) -> ClaimEvidence:
    queries = make_queries(claim, llm)

    started = time.monotonic()
    passages, log = retrieve(queries, fetcher)
    llm.trace.add_code_step("retrieve", {"claim_id": claim.id, "queries": queries},
                            {"requests": log, "n_passages": len(passages)},
                            ms=int((time.monotonic() - started) * 1000))

    started = time.monotonic()
    candidates = bm25_top(claim.text, passages)
    llm.trace.add_code_step("bm25", {"claim_id": claim.id, "claim": claim.text,
                                     "n_passages": len(passages)},
                            [{"id": p.id, "title": p.title, "score": p.bm25_score} for p in candidates],
                            ms=int((time.monotonic() - started) * 1000))
    if not candidates:
        return ClaimEvidence(claim_id=claim.id, queries=queries)

    score_relevance(claim, candidates, llm)
    kept = sorted([p for p in candidates if p.relevance >= MIN_RELEVANCE],
                  key=lambda p: (p.relevance, p.bm25_score), reverse=True)[:MAX_KEPT]

    with ThreadPoolExecutor(max_workers=len(kept) or 1) as pool:
        labels = list(pool.map(lambda p: check_support(claim, p, llm), kept))
    return ClaimEvidence(claim_id=claim.id, queries=queries, passages=candidates, labels=labels)


def make_queries(claim: Claim, llm: LLM) -> list[str]:
    result = llm.call("queries", "queries", {"claim": claim.text}, json_schema=QUERIES_SCHEMA,
                      temperature=TEMPERATURE, max_completion_tokens=300)
    queries = []
    for q in result.parsed["queries"]:
        q = " ".join(q.split())
        if q and q.lower() not in [x.lower() for x in queries]:
            queries.append(q)
    return queries[:MAX_QUERIES] or [claim.text]        # never search for nothing


def score_relevance(claim: Claim, passages: list[Passage], llm: LLM) -> None:
    """One call scores all passages; fills in passage.relevance. A passage the model skips gets 0."""
    numbered = "\n\n".join(f"[{n}] ({source_name(p)}: {p.title})\n{p.text}"
                           for n, p in enumerate(passages, 1))
    result = llm.call("relevance", "relevance", {"claim": claim.text, "passages": numbered},
                      json_schema=RELEVANCE_SCHEMA, temperature=TEMPERATURE,
                      max_completion_tokens=600)
    scores = {s["passage"]: s["score"] for s in result.parsed["scores"]}
    for n, passage in enumerate(passages, 1):
        passage.relevance = scores.get(n, 0)


def check_support(claim: Claim, passage: Passage, llm: LLM) -> SupportLabel:
    result = llm.call("support_check", "support_check",
                      {"claim": claim.text, "title": passage.title, "passage": passage.text},
                      json_schema=SUPPORT_SCHEMA, temperature=TEMPERATURE,
                      max_completion_tokens=600)
    model_label, quote = result.parsed["label"], result.parsed["quote"].strip()
    verified = bool(quote) and quote_in_passage(quote, passage.text)
    failed = model_label != "irrelevant" and not verified
    problem = None
    if failed:
        problem = "stitched" if quote and all_sentences_in_passage(quote, passage.text) else "not_found"
    return SupportLabel(passage_id=passage.id, claim_id=claim.id, model_label=model_label,
                        label="irrelevant" if failed else model_label, quote=quote,
                        quote_verified=verified, quote_failed=failed, quote_problem=problem)


# --- Quote verification -------------------------------------------------------------------------

# Characters that look the same to a reader but differ in code. A model often writes a straight
# apostrophe where the source has a curly one; that is not a fabricated quote.
_LOOKALIKES = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"',
                             "–": "-", "—": "-", "−": "-", " ": " "})


def normalize_for_match(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).translate(_LOOKALIKES)
    return " ".join(text.split())


def quote_in_passage(quote: str, passage: str) -> bool:
    """True if the quote appears verbatim in the passage, ignoring whitespace and look-alike
    characters (curly vs straight quotes, dash types). Case and wording must match exactly.
    Quote marks the model put around the whole quote are ignored."""
    q = normalize_for_match(quote).strip('"\' ')
    return bool(q) and q in normalize_for_match(passage)


def all_sentences_in_passage(quote: str, passage: str) -> bool:
    """True if every sentence of the quote is in the passage, even if not next to each other."""
    sentences = re.split(r"(?<=[.!?])\s+", normalize_for_match(quote))
    return all(quote_in_passage(s, passage) for s in sentences if s)


def source_name(passage: Passage) -> str:
    return "Wikipedia" if passage.source == "wikipedia" else "Semantic Scholar"
