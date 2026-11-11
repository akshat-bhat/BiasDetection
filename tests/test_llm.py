import json
from types import SimpleNamespace

import openai
import pytest

from engine.llm import LLM, BudgetExceeded, OutputTruncated, spent_total
from engine.trace import TraceRecorder
from tests.conftest import FakeClient, fake_response, rate_limit_error

V = {"statement": "Paris is the capital of France."}


def make_llm(settings, *outcomes, tier="default"):
    trace = TraceRecorder("q", system="check", settings=settings)
    client = FakeClient(*outcomes)
    return LLM(settings, trace, service_tier=tier, client=client, sleep=lambda s: None), trace, client


def test_call_uses_step_model_and_effort_and_logs_step(settings):
    llm, trace, client = make_llm(settings, fake_response(prompt_tokens=1000, completion_tokens=100))
    result = llm.call("check_cheap", "check_capability", V)

    req = client.requests[0]
    assert req["model"] == "gpt-6-luna" and req["reasoning_effort"] == "none"
    assert "Paris is the capital of France." in req["messages"][0]["content"]
    assert result.text == "yes"
    # luna: 1000 * 0.10 + 100 * 0.50 per 1M
    assert result.usd == pytest.approx((1000 * 0.10 + 100 * 0.50) / 1e6)
    step = trace.trace.steps[0]
    assert step.name == "check_cheap" and step.tokens_in == 1000 and step.usd == result.usd
    assert "check_capability" in trace.trace.prompt_versions


def test_spend_is_appended_to_ledger(settings):
    llm, _, _ = make_llm(settings)
    llm.call("check_cheap", "check_capability", V)
    llm.call("check_cheap", "check_capability", V)
    lines = (settings.data_dir / "spend.jsonl").read_text().splitlines()
    assert len(lines) == 2
    assert spent_total(settings) == pytest.approx(sum(json.loads(l)["usd"] for l in lines))


def test_temperature_rejected_unless_effort_none(settings):
    llm, _, client = make_llm(settings)
    with pytest.raises(ValueError, match="effort 'none'"):
        llm.call("check_strong", "check_capability", V, temperature=1.0)
    assert client.requests == []  # never reached the API


def test_logprobs_are_parsed(settings):
    token = SimpleNamespace(token="yes", logprob=-0.01,
                            top_logprobs=[SimpleNamespace(token="yes", logprob=-0.01),
                                          SimpleNamespace(token="no", logprob=-4.6)])
    llm, _, client = make_llm(settings, fake_response(logprobs=[token]))
    r = llm.call("check_cheap", "check_capability", V, temperature=1.0, logprobs=True, top_logprobs=2)
    assert client.requests[0]["top_logprobs"] == 2
    assert r.logprobs[0]["top"][1] == {"token": "no", "logprob": -4.6}


def test_per_run_cap_blocks_before_calling(settings):
    llm, trace, client = make_llm(settings)
    trace.trace.total_usd = 0.4999            # pretend the run already spent almost all of it
    with pytest.raises(BudgetExceeded, match="MAX_USD_PER_RUN"):
        llm.call("check_strong", "check_capability", V)
    assert client.requests == []


def test_total_cap_blocks_before_calling(settings):
    settings.data_dir.mkdir(parents=True)
    (settings.data_dir / "spend.jsonl").write_text(json.dumps({"usd": 29.999}) + "\n")
    llm, _, client = make_llm(settings)
    with pytest.raises(BudgetExceeded, match="MAX_USD_TOTAL"):
        llm.call("check_strong", "check_capability", V)
    assert client.requests == []


def test_rate_limit_is_retried_and_attempts_logged(settings):
    llm, trace, client = make_llm(settings, rate_limit_error(), rate_limit_error(), fake_response())
    llm.call("check_cheap", "check_capability", V)
    assert len(client.requests) == 3
    assert trace.trace.steps[0].attempts == 3


def test_gives_up_after_max_attempts_and_logs_failure(settings):
    llm, trace, _ = make_llm(settings, rate_limit_error())
    with pytest.raises(openai.RateLimitError):
        llm.call("check_cheap", "check_capability", V)
    assert trace.trace.steps[0].error.startswith("RateLimitError")


def test_truncated_output_is_logged_then_raised(settings):
    llm, trace, _ = make_llm(settings, fake_response(text="", finish_reason="length", reasoning=4000))
    with pytest.raises(OutputTruncated):
        llm.call("check_strong", "check_capability", V)
    assert trace.trace.steps[0].finish_reason == "length"   # logged even though it failed


def test_flex_is_billed_at_half(settings):
    llm, _, _ = make_llm(settings, fake_response(service_tier="flex"), tier="flex")
    r = llm.call("check_cheap", "check_capability", V)
    assert r.usd == pytest.approx((100 * 0.10 + 10 * 0.50) / 1e6 / 2)


def test_json_schema_output_is_parsed(settings):
    llm, _, client = make_llm(settings, fake_response(text='{"answer": "yes"}'))
    schema = {"type": "object", "properties": {"answer": {"type": "string"}},
              "required": ["answer"], "additionalProperties": False}
    r = llm.call("check_cheap", "check_capability", V, json_schema=schema)
    assert r.parsed == {"answer": "yes"}
    assert client.requests[0]["response_format"]["json_schema"]["strict"] is True
