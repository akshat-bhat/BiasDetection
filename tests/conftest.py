"""Shared test fixtures. No test calls the real API: FakeClient stands in for OpenAI()."""

from types import SimpleNamespace

import httpx2 as httpx  # the HTTP library the openai SDK uses
import openai
import pytest

from engine import retrieve
from engine.config import Settings


@pytest.fixture(autouse=True)
def fresh_rate_limiters(monkeypatch):
    """Each test starts with fresh rate limiters, so a back-off in one test can't leak into the next."""
    monkeypatch.setattr(retrieve, "_s2_pacer", retrieve.Pacer())
    monkeypatch.setattr(retrieve, "_wiki_pacer", retrieve.Pacer())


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


# --- Fake HTTP for retrieval tests --------------------------------------------------------------

ARTICLE = """Coffee is a beverage brewed from roasted coffee beans. It is one of the most popular drinks in the world.

== Health effects ==
Caffeine raises blood pressure for a few hours after drinking. Habitual drinkers develop a partial tolerance to this effect.

== References ==
Smith, J. (2020). A citation that is not content."""


class FakeHTTP:
    """Stands in for requests.get. Answers Wikipedia search, Wikipedia extracts and Semantic
    Scholar search from canned data, and records every request.

    status: one HTTP status for every call, or a list used up one call at a time.
    """

    def __init__(self, articles=None, papers=None, status=200, retry_after=None):
        self.articles = {"Coffee": ARTICLE} if articles is None else articles
        self.papers = papers if papers is not None else [
            {"paperId": "abc", "title": "Caffeine and blood pressure", "year": 2019,
             "citationCount": 42, "url": "https://www.semanticscholar.org/paper/abc",
             "abstract": "In a trial of 100 adults, caffeine raised systolic blood pressure by "
                         "4 mmHg."},
            {"paperId": "def", "title": "A paper without an abstract", "abstract": None}]
        self.status = status
        self.retry_after = retry_after
        self.calls = []

    def __call__(self, url, params, headers, timeout):
        self.calls.append({"url": url, "params": params, "headers": headers})
        status = self.status.pop(0) if isinstance(self.status, list) else self.status
        if url.startswith("https://api.semanticscholar.org"):
            data = {"data": self.papers}
        elif params.get("list") == "search":
            data = {"query": {"search": [{"title": t} for t in self.articles]}}
        elif "titles" in params:
            title = params["titles"]
            data = {"query": {"pages": [{"title": title, "extract": self.articles[title]}]}}
        else:
            data = {}
        headers = {"Retry-After": self.retry_after} if self.retry_after and status != 200 else {}
        return SimpleNamespace(status_code=status, json=lambda: data, headers=headers)
