"""The answer pipeline (SPEC §2). Built up one milestone at a time.

Milestone 3: decomposition, then evidence for every factual claim (search queries, retrieval,
BM25, relevance, support check with verified quotes). Verdicts, confidence, perspectives, critic
and revision are added in Milestones 4-5; each one becomes a few more lines in run_pipeline().

Every run writes a trace, also when it fails. The trace's final_answer says how far the pipeline
got, in `pipeline_stage`, so partial answers from earlier milestones are never mistaken for full
ones.
"""

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from engine.config import Settings
from engine.decompose import decompose
from engine.evidence import gather_evidence
from engine.llm import LLM, BudgetExceeded
from engine.retrieve import Fetcher
from engine.schemas import Claim, ClaimEvidence, Trace
from engine.trace import TraceRecorder

STAGES = ("decompose", "evidence")    # grows as milestones add steps
MAX_QUESTION_CHARS = 1000             # the app enforces the same limit in the text box


class PipelineError(RuntimeError):
    """A pipeline step failed. The trace was still written; answer_id points to it."""

    def __init__(self, answer_id: str, cause: Exception):
        super().__init__(f"{type(cause).__name__}: {cause}")
        self.answer_id = answer_id


def run_pipeline(question: str, settings: Settings, service_tier: str = "default",
                 on_step: Callable[[str], None] | None = None, until: str = STAGES[-1],
                 client=None, fetcher: Fetcher | None = None) -> Trace:
    """Answer one question and return the finished trace.

    on_step: called with a short message when a step starts (the app shows these live). It is
        only called from this thread, never from the worker threads.
    until: the last stage to run, e.g. "decompose" when only the decomposition is being studied.
    client / fetcher: only passed by tests (a fake OpenAI client, a Fetcher with fake HTTP).
    """
    question = question.strip()
    if not question:
        raise ValueError("The question is empty.")
    if len(question) > MAX_QUESTION_CHARS:
        raise ValueError(f"The question is longer than {MAX_QUESTION_CHARS} characters.")
    if until not in STAGES:
        raise ValueError(f"Unknown stage '{until}'; choose from {STAGES}.")

    notify = on_step or (lambda message: None)
    trace = TraceRecorder(question, system="engine", settings=settings)
    llm = LLM(settings, trace, service_tier=service_tier, client=client)
    answer: dict = {"pipeline_stage": "decompose"}
    try:
        notify("Splitting the question into claims")
        decomposition = decompose(question, llm)
        answer["decomposition"] = decomposition.model_dump()

        if until != "decompose":
            answer["pipeline_stage"] = "evidence"
            factual = [c for c in decomposition.claims if c.type == "factual"]
            if factual:
                notify(f"Searching Wikipedia and Semantic Scholar for {len(factual)} factual "
                       f"claim{'s' if len(factual) != 1 else ''}, then checking each passage")
            fetcher = fetcher or Fetcher(settings.data_dir / "cache", settings.s2_api_key,
                                         settings.wikipedia_contact)
            # Claims are independent, so they run in parallel; the LLM wrapper caps how many
            # model calls are in flight at once (MAX_CONCURRENCY).
            with ThreadPoolExecutor(max_workers=len(factual) or 1) as pool:
                evidence = list(pool.map(lambda c: evidence_or_error(c, llm, fetcher), factual))
            answer["evidence"] = [e.model_dump(mode="json") for e in evidence]
    except Exception as e:
        trace.finish({**answer, "error": f"{type(e).__name__}: {e}"})
        raise PipelineError(trace.answer_id, e) from e

    return trace.finish(answer)


def evidence_or_error(claim: Claim, llm: LLM, fetcher: Fetcher) -> ClaimEvidence:
    """One claim's evidence. If it fails, the other claims still get theirs; the error is kept
    with the claim and in the trace. Hitting the spending limit stops the whole run."""
    try:
        return gather_evidence(claim, llm, fetcher)
    except BudgetExceeded:
        raise
    except Exception as e:
        return ClaimEvidence(claim_id=claim.id, error=f"{type(e).__name__}: {e}")
