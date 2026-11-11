"""The only place the project calls the OpenAI API.

Every call goes through LLM.call(), which:
  1. looks up the model and reasoning effort for the step (engine/config.py STEPS),
  2. loads the prompt from prompts/ and records its hash in the trace,
  3. checks the spend caps *before* calling, using the worst-case cost of the call,
  4. limits how many calls run at once (MAX_CONCURRENCY),
  5. retries rate limits and server errors with exponential backoff,
  6. computes the real cost from the token counts the API returns,
  7. logs the step (inputs, outputs, tokens, cost, time) to the trace and to data/spend.jsonl.

We use the Chat Completions API (decision D21). The OpenAI client's own automatic retries are
switched off so that every retry is visible here and counted in the trace.
"""

import json
import random
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import openai
from openai import OpenAI

from engine.config import STEPS, Settings
from engine.pricing import TIER_MULTIPLIER, cost_usd, max_cost_usd
from engine.prompts import load_prompt, render
from engine.schemas import TraceStep
from engine.trace import TraceRecorder

MAX_ATTEMPTS = 5
RETRYABLE = (openai.RateLimitError, openai.APITimeoutError, openai.APIConnectionError,
             openai.InternalServerError)


class BudgetExceeded(RuntimeError):
    """A call would push spend past MAX_USD_PER_RUN or MAX_USD_TOTAL. Nothing was sent."""


class OutputTruncated(RuntimeError):
    """The model hit max_completion_tokens (reasoning tokens count too). The step is logged."""


@dataclass
class LLMResult:
    text: str
    parsed: Any = None                       # the decoded JSON, if json_schema was given
    logprobs: list[dict] | None = None       # [{token, logprob, top: [{token, logprob}, ...]}]
    usd: float = 0.0


# --- Project-wide spend ledger ----------------------------------------------------------------
# One line per call in data/spend.jsonl. The total is the sum of the file, so it survives
# restarts and covers app, evals and dev scripts alike.
# _reserved holds the worst-case cost of calls currently in flight, so that 8 threads checking
# the cap at the same moment can't all pass and overshoot it together.

_ledger_lock = threading.Lock()
_reserved_total = 0.0


def spent_total(settings: Settings) -> float:
    path = settings.data_dir / "spend.jsonl"
    if not path.exists():
        return 0.0
    with open(path, encoding="utf-8") as f:
        return sum(json.loads(line)["usd"] for line in f if line.strip())


def _append_spend(settings: Settings, entry: dict) -> None:
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    with open(settings.data_dir / "spend.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")


class LLM:
    def __init__(self, settings: Settings, trace: TraceRecorder, service_tier: str = "default",
                 client: Any = None, sleep=time.sleep):
        if service_tier not in TIER_MULTIPLIER:
            raise ValueError(f"Unknown service tier '{service_tier}'")
        self.settings = settings
        self.trace = trace
        self.service_tier = service_tier
        # Flex requests can queue for a while, so they get a longer timeout.
        self.client = client or OpenAI(api_key=settings.openai_api_key, max_retries=0,
                                       timeout=900 if service_tier == "flex" else 120)
        self._sleep = sleep
        self._slots = threading.BoundedSemaphore(settings.max_concurrency)
        self._reserved_run = 0.0      # in-flight worst-case cost for this run (protected by ledger lock)

    # ------------------------------------------------------------------------------------------
    def call(self, step: str, prompt: str, variables: dict[str, str] | None = None, *,
             system_prompt: str | None = None, json_schema: dict | None = None,
             temperature: float | None = None, logprobs: bool = False,
             top_logprobs: int | None = None, max_completion_tokens: int = 4000) -> LLMResult:
        """Run one model call for `step`.

        prompt / system_prompt: names of files in prompts/ (without .md). The prompt is sent as the
        user message, the optional system_prompt as the system message.
        json_schema: a JSON schema; the model is forced to return matching JSON (strict mode).
        temperature / logprobs: only allowed for steps with reasoning effort "none" (SPEC §2.8).
        """
        role, effort = STEPS[step]
        model = self.settings.model_for(role)
        if (temperature is not None or logprobs) and effort != "none":
            raise ValueError(f"Step '{step}' uses reasoning effort '{effort}'; temperature and "
                             "logprobs are only accepted at effort 'none'.")

        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": self._prompt(system_prompt, {})})
        messages.append({"role": "user", "content": self._prompt(prompt, variables or {})})

        request: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "reasoning_effort": effort,
            "service_tier": self.service_tier,
            "max_completion_tokens": max_completion_tokens,
        }
        if temperature is not None:
            request["temperature"] = temperature
        if logprobs:
            request["logprobs"] = True
            if top_logprobs:
                request["top_logprobs"] = top_logprobs
        if json_schema:
            request["response_format"] = {"type": "json_schema", "json_schema": {
                "name": step, "schema": json_schema, "strict": True}}

        # Rough token estimate for the budget check: ~3 characters per token is deliberately
        # pessimistic (English averages ~4), so the check errs on the safe side.
        est_prompt_tokens = sum(len(m["content"]) for m in messages) // 3 + 50
        worst = max_cost_usd(model, self.service_tier, est_prompt_tokens, max_completion_tokens)
        self._reserve(worst)
        try:
            with self._slots:
                return self._send(step, request, effort, json_schema is not None)
        finally:
            self._release(worst)

    # ------------------------------------------------------------------------------------------
    def _prompt(self, name: str, variables: dict[str, str]) -> str:
        text, sha = load_prompt(name)
        self.trace.add_prompt_version(name, sha)
        return render(text, variables)

    def _reserve(self, worst: float) -> None:
        global _reserved_total
        with _ledger_lock:
            run_after = self.trace.total_usd + self._reserved_run + worst
            if run_after > self.settings.max_usd_per_run:
                raise BudgetExceeded(
                    f"This call could bring the run to ${run_after:.4f}, over MAX_USD_PER_RUN "
                    f"(${self.settings.max_usd_per_run:.2f}). Answer {self.trace.answer_id}.")
            total_after = spent_total(self.settings) + _reserved_total + worst
            if total_after > self.settings.max_usd_total:
                raise BudgetExceeded(
                    f"This call could bring total project spend to ${total_after:.4f}, over "
                    f"MAX_USD_TOTAL (${self.settings.max_usd_total:.2f}). See data/spend.jsonl.")
            self._reserved_run += worst
            _reserved_total += worst

    def _release(self, worst: float) -> None:
        global _reserved_total
        with _ledger_lock:
            self._reserved_run -= worst
            _reserved_total -= worst

    def _send(self, step: str, request: dict, effort: str, want_json: bool) -> LLMResult:
        logged_input = {k: v for k, v in request.items() if k not in ("model", "reasoning_effort",
                                                                      "service_tier")}
        started = time.monotonic()
        attempt = 0
        while True:
            attempt += 1
            try:
                response = self.client.chat.completions.create(**request)
                break
            except RETRYABLE as e:
                if attempt >= MAX_ATTEMPTS:
                    self._log_failure(step, request, effort, logged_input, started, attempt, e)
                    raise
                # 1, 2, 4, 8 s plus jitter, so parallel calls don't all retry at the same moment.
                self._sleep(2 ** (attempt - 1) + random.random())
            except openai.APIError as e:
                self._log_failure(step, request, effort, logged_input, started, attempt, e)
                raise

        choice = response.choices[0]
        usage = response.usage
        cached = getattr(usage.prompt_tokens_details, "cached_tokens", 0) or 0
        reasoning = getattr(usage.completion_tokens_details, "reasoning_tokens", 0) or 0
        # The API reports which tier actually served the request; bill by that if we know it.
        tier = response.service_tier if response.service_tier in TIER_MULTIPLIER else request["service_tier"]
        usd = cost_usd(request["model"], tier, usage.prompt_tokens, cached, usage.completion_tokens)

        text = choice.message.content or ""
        lp = None
        if choice.logprobs and choice.logprobs.content:
            lp = [{"token": t.token, "logprob": t.logprob,
                   "top": [{"token": a.token, "logprob": a.logprob} for a in (t.top_logprobs or [])]}
                  for t in choice.logprobs.content]

        self.trace.add_step(TraceStep(
            name=step, model=request["model"], reasoning_effort=effort, service_tier=tier,
            input=logged_input, output={"text": text, "logprobs": lp},
            finish_reason=choice.finish_reason, tokens_in=usage.prompt_tokens,
            tokens_cached=cached, tokens_out=usage.completion_tokens, tokens_reasoning=reasoning,
            usd=usd, ms=int((time.monotonic() - started) * 1000), attempts=attempt))
        with _ledger_lock:
            _append_spend(self.settings, {
                "ts": datetime.now(timezone.utc).isoformat(), "answer_id": self.trace.answer_id,
                "step": step, "model": request["model"], "tier": tier, "usd": usd})

        if choice.finish_reason == "length":
            raise OutputTruncated(
                f"Step '{step}' hit max_completion_tokens={request['max_completion_tokens']} "
                f"({reasoning} of them reasoning). Raise the limit or lower the effort.")
        parsed = json.loads(text) if want_json else None
        return LLMResult(text=text, parsed=parsed, logprobs=lp, usd=usd)

    def _log_failure(self, step, request, effort, logged_input, started, attempt, error) -> None:
        self.trace.add_step(TraceStep(
            name=step, model=request["model"], reasoning_effort=effort,
            service_tier=request["service_tier"], input=logged_input, output=None,
            ms=int((time.monotonic() - started) * 1000), attempts=attempt,
            error=f"{type(error).__name__}: {error}"))
