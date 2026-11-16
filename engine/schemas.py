"""Data schemas (SPEC §3).

Schemas are added in the milestone that first uses them, so nothing here is untested:
Milestone 0 the trace, Milestone 2 the claims. Passage, SupportLabel etc. follow in Milestone 3.
"""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

# "check": Milestone 0 capability check. "judge": stance ratings in the framing eval (one trace per
# rated answer, so judge spend is logged and capped like everything else).
System = Literal["baseline", "prompted", "engine", "check", "judge"]


class TraceStep(BaseModel):
    name: str                      # step name from engine.config.STEPS
    model: str
    reasoning_effort: str
    service_tier: str
    input: Any                     # the messages sent (and parameters that change output)
    output: Any                    # the raw text returned (and logprobs if requested)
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
