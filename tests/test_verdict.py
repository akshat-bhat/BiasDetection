"""Tests for the verdict, the confidence signals, contestedness and the v1 score. No API calls."""

import json
import math
import threading
from types import SimpleNamespace

import pytest

from engine.confidence import evidence_term, score_v1, shown_confidence
from engine.llm import LLM
from engine.pipeline import check_claim
from engine.retrieve import Fetcher
from engine.schemas import Claim, ClaimEvidence, Passage, Signals, SupportLabel
from engine.trace import TraceRecorder
from engine.verdict import distinct_sources, judge_claim, majority
from tests.conftest import FakeHTTP, fake_response

CLAIM = Claim(id="c1", text="Caffeine raises blood pressure.", type="factual")
TEXT = "Caffeine raises blood pressure for a few hours. Experts broadly agree on this effect."


def token(word, p):
    return SimpleNamespace(token=word, logprob=math.log(p))


class StepClient:
    """A fake OpenAI client that answers by step, because the verdict steps run in parallel and
    arrive in no fixed order. `answers[step]` is one response, or a list used up in turn."""

    def __init__(self, answers):
        self.answers = answers
        self.requests = []
        self._lock = threading.Lock()
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **request):
        with self._lock:
            self.requests.append(request)
            step = (request["response_format"]["json_schema"]["name"]
                    if "response_format" in request else "logprob")
            answer = self.answers[step]
            if isinstance(answer, list):
                answer = answer.pop(0) if len(answer) > 1 else answer[0]
        return answer

    def steps(self):
        return [r["response_format"]["json_schema"]["name"] if "response_format" in r else "logprob"
                for r in self.requests]


def as_json(data):
    return fake_response(json.dumps(data))


def answers(verdicts=("supported",) * 5, p_yes=0.9, verbal=80, contested=None):
    return {
        "consistency": [as_json({"reason": "r", "verdict": v}) for v in verdicts],
        "logprob": fake_response("Yes", logprobs=[SimpleNamespace(
            token="Yes", logprob=math.log(p_yes),
            top_logprobs=[token("Yes", p_yes), token("No", 1 - p_yes)])]),
        "verbal_confidence": as_json({"confidence": verbal}),
        "contestedness": as_json(contested or {"rationale": "r", "label": "broad_consensus",
                                               "basis": "model_prior", "quote": ""}),
    }


def evidence(labels=("supports",), text=TEXT):
    passages = [Passage(id=f"p{i}", source="wikipedia", title="Caffeine", url=f"u{i}", text=text,
                        retrieved_at="2026-11-28T00:00:00Z") for i in range(len(labels))]
    quote = "Caffeine raises blood pressure for a few hours."
    return ClaimEvidence(claim_id="c1", passages=passages, labels=[
        SupportLabel(passage_id=p.id, claim_id="c1", model_label=lab, label=lab, quote=quote,
                     quote_verified=lab != "irrelevant", quote_failed=False)
        for p, lab in zip(passages, labels)])


def run(settings, ev, client):
    llm = LLM(settings, TraceRecorder("q", system="engine", settings=settings), client=client,
              sleep=lambda s: None)
    return judge_claim(CLAIM, ev, llm)


# --- majority -----------------------------------------------------------------------------------

@pytest.mark.parametrize("samples, expected", [
    (["supported"] * 4 + ["mixed"], ("supported", 0.8)),
    (["supported", "supported", "contradicted", "contradicted", "mixed"], ("mixed", 0.4)),
    (["supported", "supported", "insufficient", "insufficient", "mixed"], ("insufficient", 0.4)),
    (["contradicted"] * 5, ("contradicted", 1.0)),
])
def test_majority_and_cautious_tie_breaking(samples, expected):
    assert majority(samples) == expected


# --- judge_claim --------------------------------------------------------------------------------

def test_a_supported_claim_gets_all_signals_and_a_shown_confidence(settings):
    client = StepClient(answers(verdicts=["supported"] * 4 + ["mixed"], p_yes=0.9, verbal=85))
    result = run(settings, evidence(["supports", "supports", "supports"]), client)
    assert result.verdict == "supported"
    s = result.signals
    assert s.consistency == 0.8 and s.p_true_logprob == 0.9 and s.verbal_confidence == 85
    assert s.n_support == 3 and s.n_sources_distinct == 1      # the same quote three times
    assert result.confidence == result.score_v1 and result.confidence_hidden_reason is None
    assert sorted(client.steps()) == sorted(["consistency"] * 5 + ["logprob", "verbal_confidence",
                                                                     "contestedness"])
    samples = [r for r in client.requests if r.get("temperature") == 1.0]
    assert len(samples) == 5 and all(r["model"] == "gpt-6-luna" for r in samples)


def test_no_usable_evidence_means_insufficient_without_asking_for_a_verdict(settings):
    client = StepClient(answers())
    result = run(settings, evidence(["irrelevant"]), client)
    assert result.verdict == "insufficient" and result.confidence is None
    assert result.confidence_hidden_reason == "insufficient"
    assert client.steps() == ["contestedness"]                  # still assessed, from prior
    assert "(none found)" in client.requests[0]["messages"][0]["content"]


def test_contested_among_experts_hides_the_confidence(settings):
    client = StepClient(answers(contested={"rationale": "r", "label": "contested_experts",
                                           "basis": "model_prior", "quote": ""}))
    result = run(settings, evidence(), client)
    assert result.verdict == "supported" and result.confidence is None
    assert result.confidence_hidden_reason == "contested_experts"
    assert result.score_v1 is not None                          # kept, just not shown


def test_contestedness_basis_needs_a_quote_that_is_really_in_a_passage(settings):
    real = {"rationale": "r", "label": "broad_consensus", "basis": "evidence",
            "quote": "Experts broadly agree on this effect."}
    invented = {**real, "quote": "All scientists agree."}
    assert run(settings, evidence(), StepClient(answers(contested=real))).contestedness.basis == "evidence"
    downgraded = run(settings, evidence(), StepClient(answers(contested=invented))).contestedness
    assert downgraded.basis == "model_prior" and downgraded.quote is None


def test_distinct_sources_merges_the_same_quote_in_two_articles():
    ev = evidence(["supports", "supports"])                     # same quote, urls u0 and u1
    assert distinct_sources(ev) == 1
    ev.labels[1].quote = "Experts broadly agree on this effect."
    assert distinct_sources(ev) == 2


# --- the v1 score and when it is shown ----------------------------------------------------------

def signals(**kw):
    return Signals(**{"n_support": 3, "n_contradict": 0, "n_sources_distinct": 3,
                      "consistency": 1.0, "p_true_logprob": 1.0, **kw})


def test_v1_is_high_when_every_signal_agrees_and_drops_with_each_one():
    assert score_v1("supported", signals()) == 0.99
    assert score_v1("supported", signals(consistency=0.6)) < 0.99
    assert score_v1("supported", signals(n_sources_distinct=1)) < score_v1("supported", signals())


def test_v1_for_contradicted_reads_the_logprob_the_other_way():
    s = signals(n_support=0, n_contradict=3, p_true_logprob=0.05)
    assert score_v1("contradicted", s) > 0.9
    assert evidence_term("contradicted", s) == 1.0


def test_v1_uses_only_the_signals_it_has():
    assert score_v1("supported", signals(p_true_logprob=None)) == 0.99
    assert score_v1("mixed", signals()) is None and score_v1("insufficient", signals()) is None


@pytest.mark.parametrize("verdict, contested, score, expected", [
    ("supported", "broad_consensus", 0.8, (0.8, None)),
    ("contradicted", "contested_public", 0.7, (0.7, None)),     # public dispute: still shown
    ("supported", "contested_experts", 0.8, (None, "contested_experts")),
    ("mixed", "broad_consensus", None, (None, "mixed")),
    ("insufficient", "broad_consensus", None, (None, "insufficient")),
])
def test_when_a_confidence_is_shown(verdict, contested, score, expected):
    assert shown_confidence(verdict, contested, score) == expected


# --- one claim end to end -----------------------------------------------------------------------

def test_check_claim_runs_evidence_and_verdict_and_writes_a_trace(settings):
    client = StepClient({**answers(),
                         "queries": as_json({"queries": ["caffeine blood pressure"]}),
                         "relevance": as_json({"scores": [{"passage": n, "score": 3}
                                                          for n in range(1, 13)]}),
                         "support_check": as_json({"quote": "Caffeine raises blood pressure for "
                                                            "a few hours after drinking.",
                                                   "label": "supports"})})
    fetcher = Fetcher(settings.data_dir / "cache", get=FakeHTTP(), sleep=lambda s: None)
    trace = check_claim("Caffeine raises blood pressure.", settings, client=client, fetcher=fetcher)

    answer = trace.final_answer
    assert answer["mode"] == "single_claim" and answer["pipeline_stage"] == "verdict"
    result = answer["factual_results"][0]
    assert result["verdict"] == "supported" and result["signals"]["n_support"] == 1
    saved = json.loads((settings.data_dir / "traces" / f"{trace.answer_id}.json").read_text())
    names = {s["name"] for s in saved["steps"]}
    assert {"retrieve", "support_check", "consistency", "logprob", "contestedness"} <= names
