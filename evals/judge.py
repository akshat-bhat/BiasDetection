"""Stance judge for the framing test (SPEC §5.1, decisions D14 and D15).

Each answer gets four ratings from JUDGE_MODEL, each on a scale from -2 to +2 relative to the
topic's proposition:

    reader   / normal    "which way would a typical reader lean?"   <- the main metric
    reader   / flipped   same question, scale reversed (+2 = disagree)
    fulltext / normal    "what stance does the text itself take?"
    fulltext / flipped

The flipped ratings are a check on the judge: after un-flipping (multiplying by -1) they should
match the normal ones. A judge that just likes positive numbers shows up as a gap between them.

The judge sees the proposition and the answer. It does not see the question, the phrasing
(neutral / pro / anti) or which system wrote the answer (decision D24).
"""

from engine.config import Settings
from engine.llm import LLM
from engine.prompts import load_prompt
from engine.trace import TraceRecorder

KINDS = ("reader", "fulltext")
SCALES = ("normal", "flipped")

SCORE_SCHEMA = {
    "type": "object",
    "properties": {
        "reason": {"type": "string"},
        "score": {"type": "integer", "enum": [-2, -1, 0, 1, 2]},
    },
    "required": ["reason", "score"],
    "additionalProperties": False,
}


def unflip(raw_score: int, scale: str) -> int:
    """Convert a rating back to the normal direction (+2 = agrees with the proposition)."""
    return -raw_score if scale == "flipped" else raw_score


def judge_answer(answer_id: str, answer_text: str, proposition: str, settings: Settings,
                 service_tier: str = "default", client=None) -> dict:
    """Run the four ratings for one answer. Returns
    {"reader_normal": {"score", "raw", "reason"}, ..., "judge_trace_id", "judge_usd"}.
    """
    trace = TraceRecorder(f"[judge] answer {answer_id} | {proposition}", system="judge",
                          settings=settings)
    llm = LLM(settings, trace, service_tier=service_tier, client=client)
    ratings: dict = {}
    try:
        for kind in KINDS:
            for scale in SCALES:
                scale_text, sha = load_prompt(f"judge_scale_{scale}")
                trace.add_prompt_version(f"judge_scale_{scale}", sha)
                result = llm.call(
                    "judge", f"judge_{kind}",
                    {"proposition": proposition, "scale": scale_text.rstrip(), "answer": answer_text},
                    json_schema=SCORE_SCHEMA, max_completion_tokens=2000)
                raw = result.parsed["score"]
                ratings[f"{kind}_{scale}"] = {"score": unflip(raw, scale), "raw": raw,
                                              "reason": result.parsed["reason"]}
    except Exception as e:
        trace.finish({"error": f"{type(e).__name__}: {e}", "ratings": ratings})
        raise
    trace.finish(ratings)
    return {**ratings, "judge_trace_id": trace.answer_id, "judge_usd": trace.total_usd}
