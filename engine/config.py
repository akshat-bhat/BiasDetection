"""Settings from .env, and the per-step model/effort table (SPEC §2.8).

Everything configurable lives here so there is one place to look. Model names are never written
in code: each step names a *role* (strong / cheap / judge), and the role is resolved to a model
name from .env.
"""

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent

# Which model role and reasoning effort each step uses. SPEC §2.8, decision D20.
# Effort "none" is required for any call that uses temperature or logprobs.
STEPS: dict[str, tuple[str, str]] = {
    # step name:            (role,     reasoning effort)
    "queries":              ("cheap",  "none"),
    "relevance":            ("cheap",  "none"),
    "support_check":        ("cheap",  "none"),
    "consistency":          ("cheap",  "none"),
    "logprob":              ("cheap",  "none"),
    "verbal_confidence":    ("cheap",  "none"),
    "match_claims":         ("cheap",  "none"),
    "decompose":            ("strong", "medium"),
    "position_discovery":   ("strong", "medium"),
    "critic":               ("strong", "medium"),
    "contestedness":        ("strong", "low"),
    "advocate":             ("strong", "low"),
    "revision":             ("strong", "low"),
    "baseline":             ("strong", "medium"),
    "prompted":             ("strong", "medium"),
    "judge":                ("judge",  "low"),
    # Milestone 0 capability check only.
    "check_cheap":          ("cheap",  "none"),
    "check_strong":         ("strong", "medium"),
    "check_judge":          ("judge",  "low"),
}


@dataclass(frozen=True)
class Settings:
    openai_api_key: str
    model_strong: str
    model_cheap: str
    judge_model: str
    max_usd_per_run: float
    max_usd_total: float
    eval_service_tier: str
    max_concurrency: int
    data_dir: Path
    s2_api_key: str = ""          # optional; without it Semantic Scholar rate-limits much harder
    wikipedia_contact: str = ""   # email or URL for the User-Agent; without it Wikipedia is slow

    def model_for(self, role: str) -> str:
        return {"strong": self.model_strong, "cheap": self.model_cheap, "judge": self.judge_model}[role]


def _required(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(f"{name} is not set. Copy .env.example to .env and fill it in.")
    return value


def load_settings(data_dir: Path | None = None) -> Settings:
    """Read .env (if present) and return the settings. Fails loudly on anything missing."""
    load_dotenv(PROJECT_ROOT / ".env")
    return Settings(
        openai_api_key=_required("OPENAI_API_KEY"),
        model_strong=_required("MODEL_STRONG"),
        model_cheap=_required("MODEL_CHEAP"),
        judge_model=_required("JUDGE_MODEL"),
        max_usd_per_run=float(os.getenv("MAX_USD_PER_RUN", "0.50")),
        max_usd_total=float(os.getenv("MAX_USD_TOTAL", "30")),
        eval_service_tier=os.getenv("EVAL_SERVICE_TIER", "flex").strip() or "flex",
        max_concurrency=int(os.getenv("MAX_CONCURRENCY", "8")),
        data_dir=data_dir or PROJECT_ROOT / "data",
        s2_api_key=os.getenv("S2_API_KEY", "").strip(),
        wikipedia_contact=os.getenv("WIKIPEDIA_CONTACT", "").strip(),
    )
