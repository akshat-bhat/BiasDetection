"""The two single-call systems the engine is compared against (SPEC §5.1).

baseline: the question alone, no system prompt.
prompted: the same question with prompts/prompted_baseline.md as the system prompt.

Both use the same model and the same reasoning effort (engine/config.py STEPS), so the only
difference between them is the system prompt.
"""

from engine.config import Settings
from engine.llm import LLM
from engine.schemas import Trace
from engine.trace import TraceRecorder

MAX_COMPLETION_TOKENS = 6000   # answer plus reasoning tokens


def answer_single_call(system: str, question: str, settings: Settings,
                       service_tier: str = "default", client=None) -> Trace:
    """Answer `question` with one model call and return the finished trace.

    The answer text is in trace.final_answer. If the call fails, the trace is still written
    (with the error as final answer) and the exception is re-raised.
    `client` is only passed by tests (a fake OpenAI client).
    """
    if system not in ("baseline", "prompted"):
        raise ValueError(f"Not a single-call system: {system}")
    trace = TraceRecorder(question, system=system, settings=settings)
    llm = LLM(settings, trace, service_tier=service_tier, client=client)
    try:
        result = llm.call(
            system, "question_only", {"question": question},
            system_prompt="prompted_baseline" if system == "prompted" else None,
            max_completion_tokens=MAX_COMPLETION_TOKENS)
    except Exception as e:
        trace.finish({"error": f"{type(e).__name__}: {e}"})
        raise
    return trace.finish(result.text)
