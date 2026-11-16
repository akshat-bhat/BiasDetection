"""Tests for the Streamlit page, run headless with AppTest. The pipeline is replaced by a fake,
so no model is called."""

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
