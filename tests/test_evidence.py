"""Tests for the evidence step and the pipeline up to it. Fake model, fake HTTP, no network."""

import json

import pytest

from engine.evidence import (QUERIES_SCHEMA, SUPPORT_SCHEMA, check_support, gather_evidence,
                             quote_in_passage, score_relevance)
from engine.llm import LLM, BudgetExceeded
from engine.pipeline import PipelineError, run_pipeline
from engine.retrieve import Fetcher
from engine.schemas import Claim, Passage
from engine.trace import TraceRecorder
from tests.conftest import FakeClient, FakeHTTP, fake_response

CLAIM = Claim(id="c1", text="Caffeine raises blood pressure.", type="factual")
PASSAGE_TEXT = ("Caffeine raises blood pressure for a few hours after drinking. Habitual drinkers "
                "develop a partial tolerance to this effect.")


def make_llm(settings, *outcomes):
    trace = TraceRecorder("q", system="engine", settings=settings)
    return LLM(settings, trace, client=FakeClient(*outcomes), sleep=lambda s: None)


def fake_fetcher(settings):
    return Fetcher(settings.data_dir / "cache", get=FakeHTTP(), sleep=lambda s: None)


def as_json(data):
    return fake_response(json.dumps(data))


def passage(i=1, text=PASSAGE_TEXT):
    return Passage(id=f"p{i}", source="wikipedia", title="Coffee", url="u", text=text,
                   retrieved_at="2026-11-25T00:00:00Z")


# --- quote verification -------------------------------------------------------------------------

@pytest.mark.parametrize("quote", [
    "Caffeine raises blood pressure for a few hours after drinking.",
    "Caffeine raises   blood pressure\nfor a few hours",                # whitespace differs
    '"Habitual drinkers develop a partial tolerance to this effect."',  # wrapped in quote marks
])
def test_real_quotes_are_verified(quote):
    assert quote_in_passage(quote, PASSAGE_TEXT)


@pytest.mark.parametrize("quote", [
    "Caffeine increases blood pressure for a few hours.",               # paraphrased
    "caffeine raises blood pressure for a few hours",                   # case changed
    "Caffeine raises blood pressure ... partial tolerance",             # joined with an ellipsis
    "",
])
def test_invented_or_edited_quotes_are_not(quote):
    assert not quote_in_passage(quote, PASSAGE_TEXT)


def test_curly_and_straight_apostrophes_count_as_the_same():
    assert quote_in_passage("the body's response", "It changes the body’s response a lot.")


# --- support check ------------------------------------------------------------------------------

def test_a_supported_label_with_a_real_quote_is_kept(settings):
    llm = make_llm(settings, as_json({"quote": "Caffeine raises blood pressure for a few hours "
                                               "after drinking.", "label": "supports"}))
    label = check_support(CLAIM, passage(), llm)
    assert label.label == "supports" and label.quote_verified and not label.quote_failed
    request = llm.client.requests[0]
    assert request["model"] == "gpt-6-luna" and request["reasoning_effort"] == "none"
    assert request["temperature"] == 0
    assert request["response_format"]["json_schema"]["schema"] == SUPPORT_SCHEMA


def test_a_label_with_an_invented_quote_becomes_irrelevant_and_is_counted(settings):
    llm = make_llm(settings, as_json({"quote": "Coffee causes hypertension.", "label": "supports"}))
    label = check_support(CLAIM, passage(), llm)
    assert label.model_label == "supports" and label.label == "irrelevant"
    assert label.quote_failed and not label.quote_verified


def test_an_invented_quote_is_not_found_but_joined_real_sentences_are_stitched(settings):
    text = "First sentence here. A middle sentence. Last sentence here."
    invented = make_llm(settings, as_json({"quote": "First sentence here. Made up.",
                                           "label": "supports"}))
    stitched = make_llm(settings, as_json({"quote": "First sentence here. Last sentence here.",
                                           "label": "supports"}))
    a = check_support(CLAIM, passage(text=text), invented)
    b = check_support(CLAIM, passage(text=text), stitched)
    assert a.quote_problem == "not_found" and b.quote_problem == "stitched"
    assert a.label == b.label == "irrelevant"          # both lose their label


def test_irrelevant_without_a_quote_is_not_a_failure(settings):
    llm = make_llm(settings, as_json({"quote": "", "label": "irrelevant"}))
    label = check_support(CLAIM, passage(), llm)
    assert label.label == "irrelevant" and not label.quote_failed


# --- relevance ----------------------------------------------------------------------------------

def test_relevance_fills_in_scores_and_a_skipped_passage_gets_zero(settings):
    passages = [passage(1), passage(2, "Bananas are yellow."), passage(3, "Tea has caffeine.")]
    llm = make_llm(settings, as_json({"scores": [{"passage": 1, "score": 3},
                                                 {"passage": 3, "score": 1}]}))
    score_relevance(CLAIM, passages, llm)
    assert [p.relevance for p in passages] == [3, 0, 1]
    sent = llm.client.requests[0]["messages"][0]["content"]
    assert "[1] (Wikipedia: Coffee)" in sent and "[3] (Wikipedia: Coffee)" in sent


# --- one claim end to end -----------------------------------------------------------------------

def test_gather_evidence_runs_every_step_and_logs_the_code_steps(settings, tmp_path):
    llm = make_llm(settings,
                   as_json({"queries": ["caffeine blood pressure", "caffeine blood pressure"]}),
                   as_json({"scores": [{"passage": n, "score": 2} for n in range(1, 13)]}),
                   as_json({"quote": "Caffeine raises blood pressure for a few hours after "
                                     "drinking.", "label": "supports"}))
    fetcher = Fetcher(tmp_path / "cache", get=FakeHTTP(), sleep=lambda s: None)
    evidence = gather_evidence(CLAIM, llm, fetcher)

    assert evidence.queries == ["caffeine blood pressure"]            # duplicate query removed
    assert len(evidence.passages) == 3                                # 2 from the article, 1 paper
    assert all(p.relevance == 2 and p.bm25_score is not None for p in evidence.passages)
    assert len(evidence.labels) == 3
    # The fake model gives the same quote for every passage; it is only in the article passage.
    assert evidence.n_support == 1 and evidence.n_quote_failed == 2
    steps = [s.name for s in llm.trace.trace.steps]
    assert steps[:4] == ["queries", "retrieve", "bm25", "relevance"]
    assert steps.count("support_check") == 3
    retrieve_step = next(s for s in llm.trace.trace.steps if s.name == "retrieve")
    assert retrieve_step.kind == "code" and retrieve_step.output["n_passages"] == 3
    assert llm.client.requests[0]["response_format"]["json_schema"]["schema"] == QUERIES_SCHEMA


def test_passages_scored_zero_are_not_support_checked(settings, tmp_path):
    llm = make_llm(settings, as_json({"queries": ["coffee"]}),
                   as_json({"scores": [{"passage": n, "score": 0} for n in range(1, 13)]}))
    fetcher = Fetcher(tmp_path / "cache", get=FakeHTTP(), sleep=lambda s: None)
    evidence = gather_evidence(CLAIM, llm, fetcher)
    assert evidence.labels == [] and len(evidence.passages) == 3
    assert "support_check" not in [s.name for s in llm.trace.trace.steps]


def test_no_passages_found_means_no_model_calls_after_the_queries(settings, tmp_path):
    llm = make_llm(settings, as_json({"queries": ["xyzzy"]}))
    fetcher = Fetcher(tmp_path / "cache", get=FakeHTTP(articles={}, papers=[]),
                      sleep=lambda s: None)
    evidence = gather_evidence(CLAIM, llm, fetcher)
    assert evidence.passages == [] and evidence.labels == []
    assert len(llm.client.requests) == 1


# --- the pipeline up to the evidence stage ------------------------------------------------------

def decomposition(*claims):
    return as_json({"neutral_question": "Does caffeine raise blood pressure?", "dropped": [],
                    "claims": [{"id": f"c{n}", "text": text, "type": kind,
                                "question_assumes": "open", "depends_on": []}
                               for n, (text, kind) in enumerate(claims, 1)]})


def test_pipeline_gathers_evidence_for_factual_claims_only(settings):
    steps = []
    client = FakeClient(
        decomposition(("Caffeine raises blood pressure.", "factual"),
                      ("People should drink less coffee.", "value")),
        as_json({"queries": ["caffeine blood pressure"]}),
        as_json({"scores": [{"passage": n, "score": 3} for n in range(1, 13)]}),
        as_json({"quote": "", "label": "irrelevant"}))
    trace = run_pipeline("Does coffee raise blood pressure?", settings, on_step=steps.append,
                         until="evidence", client=client, fetcher=fake_fetcher(settings))

    answer = trace.final_answer
    assert answer["pipeline_stage"] == "evidence" and "factual_results" not in answer
    assert [e["claim_id"] for e in answer["evidence"]] == ["c1"]
    assert answer["evidence"][0]["n_support"] == 0 and len(answer["evidence"][0]["labels"]) == 3
    assert steps[1].startswith("Checking 1 factual claim: searching Wikipedia and Semantic Scholar")
    saved = json.loads((settings.data_dir / "traces" / f"{trace.answer_id}.json").read_text())
    assert {"retrieve", "bm25", "relevance", "support_check"} <= {s["name"] for s in saved["steps"]}


def test_a_failing_claim_keeps_its_error_and_the_run_still_finishes(settings):
    client = FakeClient(decomposition(("Caffeine raises blood pressure.", "factual")),
                        RuntimeError("model down"))
    trace = run_pipeline("Does coffee raise blood pressure?", settings, until="verdict",
                         client=client, fetcher=fake_fetcher(settings))
    assert trace.final_answer["evidence"][0]["error"] == "RuntimeError: model down"
    assert trace.final_answer["factual_results"] == []        # no verdict without evidence


def test_hitting_the_spending_limit_during_evidence_stops_the_whole_run(settings):
    # Other errors stay with their claim, but a spending limit must stop everything.
    client = FakeClient(decomposition(("Caffeine raises blood pressure.", "factual")),
                        BudgetExceeded("over the cap"))
    with pytest.raises(PipelineError, match="BudgetExceeded: over the cap"):
        run_pipeline("Does coffee raise blood pressure?", settings, client=client,
                     fetcher=fake_fetcher(settings))
