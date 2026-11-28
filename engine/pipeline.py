"""The answer pipeline (SPEC §2). Built up one milestone at a time.

Milestone 4: decomposition, then for every factual claim: evidence (search queries, retrieval,
BM25, relevance, support check with verified quotes) and a verdict with confidence signals and a
contestedness label. Perspectives, critic and revision are added in Milestone 5.

    run_pipeline(question, ...)   a user's question, from decomposition onwards (the app)
    check_claim(claim_text, ...)  one factual claim, no decomposition (the calibration eval)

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
from engine.verdict import judge_claim

STAGES = ("decompose", "evidence", "verdict")    # grows as milestones add steps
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
            factual = [c for c in decomposition.claims if c.type == "factual"]
            if factual:
                notify(f"Checking {len(factual)} factual claim{'s' if len(factual) != 1 else ''}: "
                       "searching Wikipedia and Semantic Scholar, checking each passage"
                       + (", then weighing the evidence" if until == "verdict" else ""))
            fetcher = fetcher or default_fetcher(settings)
            answer.update(check_claims(factual, llm, fetcher, with_verdict=until == "verdict"))
            answer["pipeline_stage"] = until
    except Exception as e:
        trace.finish({**answer, "error": f"{type(e).__name__}: {e}"})
        raise PipelineError(trace.answer_id, e) from e

    return trace.finish(answer)


def check_claim(claim_text: str, settings: Settings, service_tier: str = "default",
                client=None, fetcher: Fetcher | None = None) -> Trace:
    """Evidence and verdict for one factual claim, without decomposing a question. The trace's
    question is the claim itself. Used by the calibration eval (SPEC §5.2)."""
    trace = TraceRecorder(claim_text, system="engine", settings=settings)
    llm = LLM(settings, trace, service_tier=service_tier, client=client)
    claim = Claim(id="c1", text=claim_text.strip(), type="factual")
    answer: dict = {"pipeline_stage": "verdict", "mode": "single_claim"}
    try:
        answer.update(check_claims([claim], llm, fetcher or default_fetcher(settings),
                                   with_verdict=True))
    except Exception as e:
        trace.finish({**answer, "error": f"{type(e).__name__}: {e}"})
        raise PipelineError(trace.answer_id, e) from e
    return trace.finish(answer)


def default_fetcher(settings: Settings) -> Fetcher:
    return Fetcher(settings.data_dir / "cache", settings.s2_api_key, settings.wikipedia_contact)


def check_claims(claims: list[Claim], llm: LLM, fetcher: Fetcher, with_verdict: bool) -> dict:
    """Evidence (and the verdict) for each claim. Claims are independent, so they run in parallel;
    the LLM wrapper caps how many model calls are in flight at once (MAX_CONCURRENCY)."""
    def one(claim: Claim) -> tuple[ClaimEvidence, dict | None]:
        evidence = evidence_or_error(claim, llm, fetcher)
        if not with_verdict or evidence.error:
            return evidence, None
        try:
            return evidence, judge_claim(claim, evidence, llm).model_dump(mode="json")
        except BudgetExceeded:
            raise
        except Exception as e:
            return evidence, {"claim_id": claim.id, "error": f"{type(e).__name__}: {e}"}

    with ThreadPoolExecutor(max_workers=len(claims) or 1) as pool:
        results = list(pool.map(one, claims))
    out = {"evidence": [e.model_dump(mode="json") for e, _ in results]}
    if with_verdict:
        out["factual_results"] = [r for _, r in results if r is not None]
    return out


def evidence_or_error(claim: Claim, llm: LLM, fetcher: Fetcher) -> ClaimEvidence:
    """One claim's evidence. If it fails, the other claims still get theirs; the error is kept
    with the claim and in the trace. Hitting the spending limit stops the whole run."""
    try:
        return gather_evidence(claim, llm, fetcher)
    except BudgetExceeded:
        raise
    except Exception as e:
        return ClaimEvidence(claim_id=claim.id, error=f"{type(e).__name__}: {e}")
