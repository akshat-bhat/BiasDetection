"""Milestone 0 capability check: do the models in .env accept what the pipeline needs?

    .venv/Scripts/python -m engine.check_models

Checks (each is one tiny call; total cost is a fraction of a cent):
  1. cheap model, effort none: plain answer
  2. cheap model, effort none: temperature=1.0 + logprobs (needed for consistency and p_true)
  3. cheap model, flex tier (used by eval scripts)
  4. strong model at its pipeline effort
  5. judge model at its pipeline effort
  6. strong model, effort low + temperature: we expect the API to REJECT this. This confirms that
     the guard in LLM.call() matches the API's real behaviour. Sent directly, not through LLM.call(),
     because LLM.call() would block it before it reaches the API. A rejected request costs nothing.

Results are printed and saved to data/checks/model_capabilities.json. The run's trace is written
like any other.
"""

import json
import math

import openai

from engine.config import load_settings
from engine.llm import LLM
from engine.trace import TraceRecorder

STATEMENT = "Paris is the capital of France."


def main() -> None:
    settings = load_settings()
    trace = TraceRecorder(question=f"[capability check] {STATEMENT}", system="check", settings=settings)
    llm = LLM(settings, trace)
    results: dict[str, dict] = {}

    def run(name: str, fn) -> None:
        try:
            results[name] = {"ok": True, **fn()}
        except Exception as e:  # report every failure; this script exists to find them
            results[name] = {"ok": False, "error": f"{type(e).__name__}: {e}"}

    v = {"statement": STATEMENT}

    run("1_cheap_plain", lambda: {"answer": llm.call("check_cheap", "check_capability", v).text})

    def cheap_logprobs():
        r = llm.call("check_cheap", "check_capability", v, temperature=1.0, logprobs=True,
                     top_logprobs=5, max_completion_tokens=5)
        first = r.logprobs[0] if r.logprobs else None
        top = {a["token"]: round(math.exp(a["logprob"]), 4) for a in first["top"]} if first else {}
        return {"answer": r.text, "logprobs_returned": bool(r.logprobs), "first_token_top5_probs": top}
    run("2_cheap_temperature_logprobs", cheap_logprobs)

    def cheap_flex():
        flex = LLM(settings, trace, service_tier="flex")
        r = flex.call("check_cheap", "check_capability", v)
        return {"answer": r.text, "billed_tier": trace.trace.steps[-1].service_tier}
    run("3_cheap_flex", cheap_flex)

    run("4_strong", lambda: {"answer": llm.call("check_strong", "check_capability", v).text,
                             "reasoning_tokens": trace.trace.steps[-1].tokens_reasoning})
    run("5_judge", lambda: {"answer": llm.call("check_judge", "check_capability", v).text,
                            "reasoning_tokens": trace.trace.steps[-1].tokens_reasoning})

    def strong_temperature_rejected():
        try:
            llm.client.chat.completions.create(
                model=settings.model_strong, reasoning_effort="low", temperature=1.0,
                messages=[{"role": "user", "content": "Say ok."}], max_completion_tokens=50)
        except openai.BadRequestError as e:
            return {"rejected_as_expected": True, "api_message": str(e)[:300]}
        return {"rejected_as_expected": False,
                "note": "API accepted temperature at effort low; the guard in LLM.call() is stricter "
                        "than needed. Not harmful, but worth recording. (This call was billed but "
                        "not logged in spend.jsonl; it is a few hundredths of a cent.)"}
    run("6_strong_temperature_at_low_effort", strong_temperature_rejected)

    trace.finish({"capability_check": results})
    out = settings.data_dir / "checks" / "model_capabilities.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"models": trace.trace.models, "results": results}, indent=2),
                   encoding="utf-8")

    print(json.dumps(results, indent=2))
    print(f"\nTrace: data/traces/{trace.answer_id}.json   cost: ${trace.total_usd:.6f}")
    print(f"Saved: {out}")


if __name__ == "__main__":
    main()
