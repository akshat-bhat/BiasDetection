"""Data schemas (SPEC §3).

Milestone 0 only needs the trace. The other schemas (Claim, Passage, ...) are added in the
milestone that first uses them, so nothing here is untested.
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
