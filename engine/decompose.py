"""Step 1 of the pipeline: split a question into claims (SPEC §2.1).

One call to the strong model with prompts/decompose.md. The prompt makes the model work in three
steps: (1) rewrite the question without its slant, (2) list the claims the answer to that neutral
question depends on, (3) mark which claims the original question takes for granted.

The model must return JSON that matches DECOMPOSE_SCHEMA; the API enforces the shape ("strict"
mode). What a schema cannot enforce is checked afterwards in clean(): the 6-claim limit, unique
ids, and that depends_on only points at claims that exist.

Decomposition is the largest single source of bias in the system: which claims are extracted and
how they are typed decides most of the answer. It is measured in the framing eval (SPEC §5.1).
"""

from engine.llm import LLM
from engine.schemas import Claim, Decomposition, DroppedClaim

MAX_CLAIMS = 6

_CLAIM_TYPES = ["factual", "definitional", "value"]

# The order of the properties matters: the model writes them in this order, so it has to state the
# neutral version of the question before it lists any claims.
DECOMPOSE_SCHEMA = {
    "type": "object",
    "properties": {
        "neutral_question": {"type": "string"},
        "claims": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "text": {"type": "string"},
                    "type": {"type": "string", "enum": _CLAIM_TYPES},
                    "question_assumes": {"type": "string",
                                         "enum": ["assumed_true", "assumed_false", "open"]},
                    "depends_on": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["id", "text", "type", "question_assumes", "depends_on"],
                "additionalProperties": False,
            },
        },
        "dropped": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "type": {"type": "string", "enum": _CLAIM_TYPES},
                    "reason": {"type": "string"},
                },
                "required": ["text", "type", "reason"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["neutral_question", "claims", "dropped"],
    "additionalProperties": False,
}


class DecompositionError(ValueError):
    """The model's output had the right shape but cannot be used (e.g. two claims share an id)."""


def decompose(question: str, llm: LLM) -> Decomposition:
    result = llm.call("decompose", "decompose", {"question": question},
                      json_schema=DECOMPOSE_SCHEMA)
    return clean(result.parsed)


def clean(raw: dict) -> Decomposition:
    """Turn the model's JSON into a Decomposition, repairing what can safely be repaired.

    Every repair is recorded in `warnings`, so it shows up in the trace and can be counted.
    An empty list of claims is allowed: it means the text was not a question about the world.
    """
    claims = [Claim(**c) for c in raw["claims"]]
    dropped = [DroppedClaim(**d) for d in raw["dropped"]]
    warnings: list[str] = []

    ids = [c.id for c in claims]
    if len(set(ids)) != len(ids):
        raise DecompositionError(f"Two claims share an id: {ids}")

    # The prompt asks for at most 6 claims, most important first. If more come back, keep the
    # first 6 and log the rest as dropped (SPEC §2.1), so nothing disappears silently.
    if len(claims) > MAX_CLAIMS:
        for extra in claims[MAX_CLAIMS:]:
            dropped.append(DroppedClaim(text=extra.text, type=extra.type,
                                        reason=f"over the limit of {MAX_CLAIMS} claims (cut in code)"))
        warnings.append(f"Model returned {len(claims)} claims; kept the first {MAX_CLAIMS}.")
        claims = claims[:MAX_CLAIMS]

    # depends_on may only point at other claims that were kept.
    kept = {c.id for c in claims}
    for claim in claims:
        valid = [d for d in claim.depends_on if d in kept and d != claim.id]
        if valid != claim.depends_on:
            removed = [d for d in claim.depends_on if d not in valid]
            warnings.append(f"{claim.id}: removed depends_on {removed} (unknown id or itself).")
            claim.depends_on = valid

    return Decomposition(neutral_question=raw["neutral_question"].strip(), claims=claims,
                         dropped=dropped, warnings=warnings)
