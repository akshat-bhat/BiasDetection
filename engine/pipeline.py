"""The answer pipeline (SPEC §2). Built up one milestone at a time.

Milestone 2: only the first step, decomposition. The remaining steps (retrieval, evidence,
confidence, perspectives, critic, revision) are added in Milestones 3-5; each one becomes a few
more lines in run_pipeline().

Every run writes a trace, also when it fails. The trace's final_answer says how far the pipeline
got, in `pipeline_stage`, so partial answers from earlier milestones are never mistaken for full
ones.
"""

from collections.abc import Callable

from engine.config import Settings
from engine.decompose import decompose
from engine.llm import LLM
from engine.schemas import Trace
from engine.trace import TraceRecorder

PIPELINE_STAGE = "decompose_only"     # changes as milestones add steps
MAX_QUESTION_CHARS = 1000             # the app enforces the same limit in the text box


class PipelineError(RuntimeError):
    """A pipeline step failed. The trace was still written; answer_id points to it."""

    def __init__(self, answer_id: str, cause: Exception):
        super().__init__(f"{type(cause).__name__}: {cause}")
        self.answer_id = answer_id


def run_pipeline(question: str, settings: Settings, service_tier: str = "default",
                 on_step: Callable[[str], None] | None = None, client=None) -> Trace:
    """Answer one question and return the finished trace.

    on_step: called with a short message when a step starts (the app shows these live).
    client: only passed by tests (a fake OpenAI client).
    """
    question = question.strip()
    if not question:
        raise ValueError("The question is empty.")
    if len(question) > MAX_QUESTION_CHARS:
        raise ValueError(f"The question is longer than {MAX_QUESTION_CHARS} characters.")

    notify = on_step or (lambda message: None)
    trace = TraceRecorder(question, system="engine", settings=settings)
    llm = LLM(settings, trace, service_tier=service_tier, client=client)
    try:
        notify("Splitting the question into claims")
        decomposition = decompose(question, llm)
    except Exception as e:
        trace.finish({"pipeline_stage": PIPELINE_STAGE, "error": f"{type(e).__name__}: {e}"})
        raise PipelineError(trace.answer_id, e) from e

    return trace.finish({"pipeline_stage": PIPELINE_STAGE,
                         "decomposition": decomposition.model_dump()})
