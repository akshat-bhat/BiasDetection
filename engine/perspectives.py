"""Definitional and value claims (SPEC §2.5).

    definitions        (strong, effort low)     per definitional claim: the meanings in use, how
                                                the answer changes under each, the one chosen
    position_discovery (strong, effort medium)  per value claim: 2-4 positions, who holds them,
                                                why these, and how contested the claim is
    advocate           (strong, effort low)     one isolated call per position: the strongest case
                                                for it, never seeing the other positions

Value claims get no verdict and no confidence, only a contestedness label (SPEC §4).
The question passed in is the neutral version from the decomposition, so the slant of the asked
question doesn't reach the advocates.
"""

from concurrent.futures import ThreadPoolExecutor

from engine.llm import LLM
from engine.schemas import Claim, Contestedness, Definition, Meaning, Perspectives, Position

MIN_POSITIONS, MAX_POSITIONS = 2, 4

DEFINITION_SCHEMA = {
    "type": "object",
    "properties": {
        "term": {"type": "string"},
        "meanings": {"type": "array", "items": {
            "type": "object",
            "properties": {"meaning": {"type": "string"},
                           "how_the_answer_changes": {"type": "string"}},
            "required": ["meaning", "how_the_answer_changes"],
            "additionalProperties": False}},
        "chosen": {"type": "integer"},          # the number of the meaning used, from 1
        "why_chosen": {"type": "string"},
    },
    "required": ["term", "meanings", "chosen", "why_chosen"],
    "additionalProperties": False,
}
POSITIONS_SCHEMA = {
    "type": "object",
    "properties": {
        "positions": {"type": "array", "items": {
            "type": "object",
            "properties": {"name": {"type": "string"}, "who_holds_it": {"type": "string"}},
            "required": ["name", "who_holds_it"],
            "additionalProperties": False}},
        "why_these": {"type": "string"},
        "contestedness": {
            "type": "object",
            "properties": {"label": {"type": "string", "enum": ["broad_consensus",
                                                                "contested_experts",
                                                                "contested_public"]},
                           "rationale": {"type": "string"}},
            "required": ["label", "rationale"],
            "additionalProperties": False},
    },
    "required": ["positions", "why_these", "contestedness"],
    "additionalProperties": False,
}
ADVOCATE_SCHEMA = {
    "type": "object",
    "properties": {"case": {"type": "string"},
                   "relies_on": {"type": "array", "items": {"type": "string"}}},
    "required": ["case", "relies_on"],
    "additionalProperties": False,
}


class PerspectivesError(ValueError):
    """Position discovery returned something unusable (e.g. a single position)."""


def define(question: str, claim: Claim, llm: LLM) -> Definition:
    out = llm.call("definitions", "definitions", {"question": question, "claim": claim.text},
                   json_schema=DEFINITION_SCHEMA, max_completion_tokens=3000).parsed
    meanings = [Meaning(**m) for m in out["meanings"]]
    if not meanings:
        raise PerspectivesError("No meanings returned for a definitional claim.")
    # The model picks a meaning by number, so the chosen one is always one of those listed.
    index = min(max(out["chosen"], 1), len(meanings)) - 1
    return Definition(claim_id=claim.id, term=out["term"], chosen=meanings[index].meaning,
                      why_chosen=out["why_chosen"], meanings=meanings)


def perspectives(question: str, claim: Claim, llm: LLM) -> Perspectives:
    """Discover the positions, then let one isolated advocate argue for each."""
    out = llm.call("position_discovery", "position_discovery",
                   {"question": question, "claim": claim.text},
                   json_schema=POSITIONS_SCHEMA, max_completion_tokens=4000).parsed
    found = out["positions"][:MAX_POSITIONS]
    if len(found) < MIN_POSITIONS:
        raise PerspectivesError(f"Only {len(found)} position(s) for a value claim; need at least "
                                f"{MIN_POSITIONS}.")
    positions = [Position(id=f"p{n}", name=p["name"], who_holds_it=p["who_holds_it"])
                 for n, p in enumerate(found, 1)]
    # Each advocate is its own call and sees only its own position (SPEC §2.5).
    with ThreadPoolExecutor(max_workers=len(positions)) as pool:
        cases = list(pool.map(lambda p: argue(question, claim, p, llm), positions))
    for position, (case, relies_on) in zip(positions, cases):
        position.case, position.relies_on = case, relies_on
    contested = out["contestedness"]
    return Perspectives(claim_id=claim.id, positions=positions, why_these=out["why_these"],
                        contestedness=Contestedness(label=contested["label"],
                                                    rationale=contested["rationale"],
                                                    basis="model_prior"))


def argue(question: str, claim: Claim, position: Position, llm: LLM) -> tuple[str, list[str]]:
    out = llm.call("advocate", "advocate",
                   {"question": question, "claim": claim.text,
                    "position": f"{position.name} ({position.who_holds_it})"},
                   json_schema=ADVOCATE_SCHEMA, max_completion_tokens=3000).parsed
    return out["case"].strip(), [r.strip() for r in out["relies_on"] if r.strip()]
