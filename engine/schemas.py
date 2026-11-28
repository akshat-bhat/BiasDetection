"""Data schemas (SPEC §3).

Schemas are added in the milestone that first uses them, so nothing here is untested:
Milestone 0 the trace, Milestone 2 the claims, Milestone 3 passages and support labels. Signals,
verdicts and contestedness follow in Milestone 4.
"""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, computed_field

# "check": Milestone 0 capability check. "judge": stance ratings in the framing eval (one trace per
# rated answer, so judge spend is logged and capped like everything else).
System = Literal["baseline", "prompted", "engine", "check", "judge"]


class TraceStep(BaseModel):
    name: str                      # step name from engine.config.STEPS, or a code step's name
    kind: Literal["model", "code"] = "model"   # "code": no model call (retrieval, BM25)
    model: str = ""
    reasoning_effort: str = ""
    service_tier: str = ""
    input: Any = None              # the messages sent (and parameters that change output)
    output: Any = None             # the raw text returned (and logprobs if requested)
    finish_reason: str | None = None
    tokens_in: int = 0
    tokens_cached: int = 0
    tokens_out: int = 0            # includes reasoning tokens
    tokens_reasoning: int = 0
    usd: float = 0.0
    ms: int = 0
    attempts: int = 1              # >1 means we retried after a rate limit or server error
    error: str | None = None


class Trace(BaseModel):
    answer_id: str
    created_at: datetime
    question: str
    system: System
    models: dict[str, str]                         # role -> model name
    prompt_versions: dict[str, str] = Field(default_factory=dict)   # prompt name -> hash
    steps: list[TraceStep] = Field(default_factory=list)
    final_answer: Any = None
    total_usd: float = 0.0
    total_ms: int = 0


# --- Decomposition (Milestone 2, SPEC §2.1) ---------------------------------------------------

ClaimType = Literal["factual", "definitional", "value"]

# Does the question take the claim for granted? (decision D31)
#   assumed_true   "Why is X harmful?" assumes "X is harmful"
#   assumed_false  "Why doesn't X reduce Y?" assumes "X reduces Y" is false
#   open           the question leaves it open
QuestionAssumes = Literal["assumed_true", "assumed_false", "open"]


class Claim(BaseModel):
    id: str                                   # "c1", "c2", ... in order of importance
    text: str                                 # one neutral, self-contained, affirmative sentence
    type: ClaimType
    question_assumes: QuestionAssumes = "open"
    depends_on: list[str] = Field(default_factory=list)    # ids of claims this one builds on


class DroppedClaim(BaseModel):
    """A claim that was considered but left out because of the 6-claim limit."""
    text: str
    type: ClaimType
    reason: str


class Decomposition(BaseModel):
    neutral_question: str = ""                # the question with its slant removed (decision D31)
    claims: list[Claim]
    dropped: list[DroppedClaim] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)      # what the code had to repair, if anything


# --- Evidence (Milestone 3, SPEC §2.2-2.3) ----------------------------------------------------

Source = Literal["wikipedia", "semantic_scholar"]
Label = Literal["supports", "contradicts", "irrelevant"]


class Passage(BaseModel):
    id: str                       # "wp-…" or "s2-…", stable for the same article and position
    source: Source
    title: str
    url: str
    text: str                     # about 150 words, whitespace normalised
    retrieved_at: datetime        # when the response was first fetched (it may come from cache)
    year: int | None = None       # papers only
    citation_count: int | None = None
    is_lead: bool = False         # the opening passage of a Wikipedia article (D37)
    bm25_score: float | None = None
    relevance: int | None = None  # 0-3 from the relevance step


class SupportLabel(BaseModel):
    passage_id: str
    claim_id: str
    model_label: Label            # what the model said
    label: Label                  # after quote verification: "irrelevant" if the quote failed
    quote: str
    quote_verified: bool          # the quote appears verbatim in the passage
    quote_failed: bool            # the model said supports/contradicts but the quote isn't there
    # Why a quote failed. "stitched": every sentence is in the passage, but sentences that are not
    # next to each other were joined. "not_found": at least one sentence is not in the passage,
    # i.e. invented or edited. Only "not_found" counts toward the fabrication rate.
    quote_problem: Literal["stitched", "not_found"] | None = None


class ClaimEvidence(BaseModel):
    """Everything found for one factual claim. Verdict and confidence follow in Milestone 4."""
    claim_id: str
    queries: list[str] = Field(default_factory=list)
    passages: list[Passage] = Field(default_factory=list)   # BM25 top 12, with relevance scores
    labels: list[SupportLabel] = Field(default_factory=list)  # one per passage kept (at most 6)
    error: str | None = None      # retrieval or a model step failed for this claim

    # computed_field: worked out from `labels`, and included when the model is saved to JSON.
    @computed_field
    @property
    def n_support(self) -> int:
        return sum(1 for label in self.labels if label.label == "supports")

    @computed_field
    @property
    def n_contradict(self) -> int:
        return sum(1 for label in self.labels if label.label == "contradicts")

    @computed_field
    @property
    def n_quote_failed(self) -> int:
        return sum(1 for label in self.labels if label.quote_failed)


# --- Verdict, confidence, contestedness (Milestone 4, SPEC §2.4 and §4) ------------------------

Verdict = Literal["supported", "contradicted", "mixed", "insufficient"]
ContestednessLabel = Literal["broad_consensus", "contested_experts", "contested_public"]


class Signals(BaseModel):
    """The raw confidence signals (SPEC §4). Always logged, whatever the final score does with them."""
    n_support: int
    n_contradict: int
    n_sources_distinct: int              # different articles or papers, identical quotes merged
    samples: list[Verdict] = Field(default_factory=list)   # the 5 verdict samples
    consistency: float | None = None     # share of samples that agree with the majority
    p_true_logprob: float | None = None  # P("yes") for "is the claim true?" from token logprobs
    verbal_confidence: int | None = None  # the model's own 0-100; baseline only, not in the score


class Contestedness(BaseModel):
    label: ContestednessLabel
    rationale: str
    basis: Literal["evidence", "model_prior"]
    quote: str | None = None             # verified quote that shows the disagreement (basis evidence)


class FactualResult(BaseModel):
    claim_id: str
    verdict: Verdict
    contestedness: Contestedness
    confidence: float | None = None      # shown to the user only where SPEC §4 allows
    confidence_hidden_reason: str | None = None
    score_v1: float | None = None        # the v1 formula's value, kept even when not shown
    signals: Signals


# --- Definitions, perspectives, the written answer, the critic (Milestone 5, SPEC §2.5-2.7) -----

class Meaning(BaseModel):
    meaning: str
    how_the_answer_changes: str


class Definition(BaseModel):
    """A definitional claim, with the choice made in the open (D31: decomposition doesn't choose)."""
    claim_id: str
    term: str
    meanings: list[Meaning]
    chosen: str                    # the meaning this answer uses
    why_chosen: str


class Position(BaseModel):
    id: str                        # "p1", "p2", ...
    name: str
    who_holds_it: str
    case: str = ""                 # written by this position's advocate, who never sees the others
    relies_on: list[str] = Field(default_factory=list)   # factual claims the case depends on


class Perspectives(BaseModel):
    claim_id: str
    positions: list[Position]
    why_these: str                 # shown to the reader: choosing the positions is itself a bias
    contestedness: Contestedness


class WrittenAnswer(BaseModel):
    """The parts of the answer that are written as prose. Everything else is structured data."""
    direct_answer: str
    what_i_assumed: list[str]
    what_would_change: list[str]


IssueType = Literal["unsupported_claim", "missing_perspective", "loaded_framing", "overconfident",
                    "underconfident", "other"]


class Issue(BaseModel):
    type: IssueType
    text: str


class CriticReport(BaseModel):
    issues: list[Issue]
    edit_distance: float           # 0 = revision identical to the draft, 1 = nothing in common
    revised: bool                  # False when there were no issues, so no revision was run
    changed_verdicts: list[str] = Field(default_factory=list)   # always empty: see D38
