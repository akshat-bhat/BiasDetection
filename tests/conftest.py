"""Shared test fixtures. No test calls the real API: FakeClient stands in for OpenAI()."""

from types import SimpleNamespace

import httpx2 as httpx  # the HTTP library the openai SDK uses
import openai
import pytest

from engine.config import Settings


@pytest.fixture
def settings(tmp_path):
    return Settings(
        openai_api_key="test", model_strong="gpt-6.1-terra", model_cheap="gpt-6-luna",
        judge_model="gpt-6.1-sol", max_usd_per_run=0.50, max_usd_total=30.0,
        eval_service_tier="flex", max_concurrency=4, data_dir=tmp_path / "data")


def fake_response(text="yes", prompt_tokens=100, completion_tokens=10, cached=0, reasoning=0,
                  finish_reason="stop", logprobs=None, service_tier="default"):
    return SimpleNamespace(
        choices=[SimpleNamespace(
            message=SimpleNamespace(content=text), finish_reason=finish_reason,
            logprobs=SimpleNamespace(content=logprobs) if logprobs else None)],
        usage=SimpleNamespace(
            prompt_tokens=prompt_tokens, completion_tokens=completion_tokens,
            prompt_tokens_details=SimpleNamespace(cached_tokens=cached),
            completion_tokens_details=SimpleNamespace(reasoning_tokens=reasoning)),
        service_tier=service_tier)


def rate_limit_error():
    request = httpx.Request("POST", "https://api.openai.com/v1/chat/completions")
    return openai.RateLimitError("rate limited", response=httpx.Response(429, request=request), body=None)


class FakeClient:
    """Returns (or raises) the given items in order, and records every request it receives."""

    def __init__(self, *outcomes):
        self.outcomes = list(outcomes) or [fake_response()]
        self.requests = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **request):
        self.requests.append(request)
        outcome = self.outcomes.pop(0) if len(self.outcomes) > 1 else self.outcomes[0]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome
