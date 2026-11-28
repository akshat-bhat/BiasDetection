"""Tests for the Streamlit page, run headless with AppTest. The pipeline is replaced by a fake,
so no model is called."""

import re
from datetime import datetime, timezone
from unittest.mock import patch

import pytest
from streamlit.testing.v1 import AppTest

from engine.config import PROJECT_ROOT
from engine.llm import BudgetExceeded
from engine.pipeline import PipelineError
from engine.schemas import Trace

APP = str(PROJECT_ROOT / "app.py")     # AppTest resolves relative paths against this test file


@pytest.fixture(autouse=True)
def env(monkeypatch):
    """The app reads its settings from the environment; give it harmless test values."""
    for name, value in {"OPENAI_API_KEY": "test", "MODEL_STRONG": "gpt-6.1-terra",
                        "MODEL_CHEAP": "gpt-6-luna", "JUDGE_MODEL": "gpt-6.1-sol"}.items():
        monkeypatch.setenv(name, value)


def fake_trace(question, claims, neutral_question="", dropped=()):
    return Trace(
        answer_id="abc123def456", created_at=datetime.now(timezone.utc), question=question,
        system="engine", models={"strong": "gpt-6.1-terra"}, total_usd=0.0031, total_ms=9000,
        final_answer={"pipeline_stage": "decompose_only", "decomposition": {
            "neutral_question": neutral_question, "claims": claims, "dropped": list(dropped),
            "warnings": []}})


def ask(at, question):
    at.text_area(key="question").set_value(question)
    at.button[0].click().run()
    return at


def all_text(at):
    return " ".join(e.value for e in [*at.markdown, *at.caption, *at.subheader, *at.info, *at.error])


def test_page_loads_with_question_box_and_no_result():
    at = AppTest.from_file(APP).run()
    assert not at.exception
    assert at.title[0].value == "Transparent Answer Engine"
    assert at.text_area(key="question").value == ""
    assert not at.subheader                      # nothing shown before a question is asked


def test_loaded_question_shows_neutral_version_claims_and_dropped():
    claims = [
        {"id": "c1", "text": "Electric cars have a greater environmental impact than petrol cars.",
         "type": "factual", "question_assumes": "assumed_true", "depends_on": []},
        {"id": "c2", "text": "'Environmental impact' can mean emissions or resource use.",
         "type": "definitional", "question_assumes": "open", "depends_on": []},
        {"id": "c3", "text": "People should buy electric cars.", "type": "value",
         "question_assumes": "open", "depends_on": ["c1", "c2"]},
    ]
    question = "Why are electric cars worse for the environment than petrol cars?"
    trace = fake_trace(question, claims, neutral_question="How do electric and petrol cars compare?",
                       dropped=[{"text": "Tyres wear.", "type": "factual", "reason": "minor"}])
    with patch("engine.pipeline.run_pipeline", return_value=trace) as run:
        at = ask(AppTest.from_file(APP).run(), question)

    assert not at.exception
    assert run.call_args.args[0] == question
    text = all_text(at)
    assert "How do electric and petrol cars compare?" in text
    assert "The answer depends on 3 claims" in text
    assert all(c["text"] in text for c in claims)
    assert "Builds on c1, c2" in text
    assert "Tyres wear." in text and "abc123def456" in text
    assert at.json[0].value                       # the full trace is available


def test_factual_claims_show_verified_quotes_sources_and_what_was_not_used():
    claims = [
        {"id": "c1", "text": "Caffeine raises blood pressure.", "type": "factual",
         "question_assumes": "open", "depends_on": []},
        {"id": "c2", "text": "Coffee costs $3 per cup.", "type": "factual",
         "question_assumes": "open", "depends_on": []},
    ]
    passage = {"id": "wp-1", "source": "wikipedia", "title": "Caffeine",
               "url": "https://en.wikipedia.org/wiki/Caffeine", "text": "...", "year": None,
               "citation_count": None, "bm25_score": 3.2, "relevance": 3,
               "retrieved_at": "2026-11-25T00:00:00Z"}
    paper = {**passage, "id": "s2-1", "source": "semantic_scholar", "title": "A trial",
             "url": "https://www.semanticscholar.org/paper/x", "year": 2019, "citation_count": 42}
    label = {"passage_id": "wp-1", "claim_id": "c1", "model_label": "supports",
             "label": "supports", "quote": "Caffeine raises blood pressure by $5 mmHg.",
             "quote_verified": True, "quote_failed": False}
    failed = {**label, "passage_id": "s2-1", "label": "irrelevant", "quote": "Invented.",
              "quote_verified": False, "quote_failed": True}
    evidence = [
        {"claim_id": "c1", "queries": ["caffeine blood pressure"], "passages": [passage, paper],
         "labels": [label, failed], "error": None, "n_support": 1, "n_contradict": 0,
         "n_quote_failed": 1},
        {"claim_id": "c2", "queries": [], "passages": [], "labels": [],
         "error": "RetrievalError: HTTP 429", "n_support": 0, "n_contradict": 0,
         "n_quote_failed": 0},
    ]
    trace = fake_trace("Is coffee bad for you?", claims)
    trace.final_answer["evidence"] = evidence
    with patch("engine.pipeline.run_pipeline", return_value=trace):
        at = ask(AppTest.from_file(APP).run(), "Is coffee bad for you?")

    assert not at.exception
    text = all_text(at)
    assert "Source passages: 1 support, 0 contradict" in text
    assert "Caffeine raises blood pressure by \\$5 mmHg." in text      # "$" shown, not a formula
    assert "[Wikipedia: Caffeine](https://en.wikipedia.org/wiki/Caffeine)" in text
    assert "Semantic Scholar: A trial" in text and "2019, 42 citations" in text
    assert "quote was not in the source" in text
    assert at.expander[0].label == "Also read, not used (1)"
    assert "could not be searched" in at.warning[0].value and "HTTP 429" in at.warning[0].value


def test_verdicts_show_a_confidence_only_where_one_is_defined():
    claims = [{"id": f"c{i}", "text": f"Claim {i}.", "type": "factual",
               "question_assumes": "open", "depends_on": []} for i in (1, 2, 3)]
    signals = {"n_support": 3, "n_contradict": 0, "n_sources_distinct": 3, "samples": [],
               "consistency": 1.0, "p_true_logprob": 0.97, "verbal_confidence": 95}

    def result(cid, verdict, confidence, hidden, label="broad_consensus", basis="model_prior",
               quote=None):
        return {"claim_id": cid, "verdict": verdict, "confidence": confidence,
                "confidence_hidden_reason": hidden, "score_v1": confidence, "signals": signals,
                "contestedness": {"label": label, "rationale": "Settled.", "basis": basis,
                                  "quote": quote}}

    trace = fake_trace("Is coffee bad for you?", claims)
    trace.final_answer["factual_results"] = [
        result("c1", "supported", 0.87, None),
        result("c2", "contradicted", None, "contested_experts", label="contested_experts",
               basis="evidence", quote="Researchers disagree about this."),
        {"claim_id": "c3", "error": "RuntimeError: boom"},
    ]
    with patch("engine.pipeline.run_pipeline", return_value=trace):
        at = ask(AppTest.from_file(APP).run(), "Is coffee bad for you?")

    assert not at.exception
    text = all_text(at)
    assert "Experts disagree, so there is no settled answer" in text
    assert "From the sources: “Researchers disagree about this.”" in text
    assert "Based on the model's general knowledge, not the sources shown." in text
    assert "verdict could not be worked out" in at.warning[0].value
    # st.badge renders as markdown, e.g. ":blue-badge[:material/speed: 87% confident]"
    assert ":blue-badge[:material/speed: 87% confident]" in text
    assert "Supported by the sources]" in text and "Contested among experts]" in text
    assert len(re.findall(r"\d+% confident\]", text)) == 1    # only c1 shows a percentage


def test_text_that_is_not_a_question_gets_a_friendly_message():
    with patch("engine.pipeline.run_pipeline", return_value=fake_trace("hello", [])):
        at = ask(AppTest.from_file(APP).run(), "hello")
    assert not at.exception
    assert "doesn't look like a question about the world" in at.info[0].value
    assert not at.subheader


def test_empty_question_is_not_sent_to_the_pipeline():
    with patch("engine.pipeline.run_pipeline") as run:
        at = ask(AppTest.from_file(APP).run(), "   ")
    assert not at.exception and run.call_count == 0
    assert at.warning[0].value == "Type a question first."


def test_failures_are_shown_with_the_answer_id():
    try:
        raise RuntimeError("boom")
    except RuntimeError as cause:
        error = PipelineError("failed0000id", cause)
        error.__cause__ = cause
    with patch("engine.pipeline.run_pipeline", side_effect=error):
        at = ask(AppTest.from_file(APP).run(), "Is coffee healthy?")
    assert not at.exception
    assert "failed0000id" in at.error[0].value and "RuntimeError: boom" in at.error[0].value


def test_spending_limit_gets_its_own_message():
    error = PipelineError("failed0000id", BudgetExceeded("over"))
    error.__cause__ = BudgetExceeded("over")
    with patch("engine.pipeline.run_pipeline", side_effect=error):
        at = ask(AppTest.from_file(APP).run(), "Is coffee healthy?")
    assert not at.exception
    assert "spending limit" in at.error[0].value
