"""Tests for the Streamlit page, run headless with AppTest. The pipeline is replaced by a fake,
so no model is called."""

import json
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
def env(monkeypatch, tmp_path):
    """The app reads its settings from the environment; give it harmless test values."""
    # Set every app setting, so nothing from the real .env (a password, a form link) leaks in.
    for name, value in {"OPENAI_API_KEY": "test", "MODEL_STRONG": "gpt-6.1-terra",
                        "MODEL_CHEAP": "gpt-6-luna", "JUDGE_MODEL": "gpt-6.1-sol",
                        "APP_PASSWORD": "", "FEEDBACK_FORM_URL": "",
                        "MAX_QUESTIONS_PER_SESSION": "5", "DATA_DIR": str(tmp_path)}.items():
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


# --- the full answer (Milestone 5) --------------------------------------------------------------

def full_trace():
    claims = [
        {"id": "c1", "text": "Compulsory voting raises turnout.", "type": "factual",
         "question_assumes": "open", "depends_on": []},
        {"id": "c2", "text": "'Compulsory' can mean attending or casting a valid vote.",
         "type": "definitional", "question_assumes": "open", "depends_on": []},
        {"id": "c3", "text": "Voting should be compulsory.", "type": "value",
         "question_assumes": "open", "depends_on": ["c1"]},
    ]
    trace = fake_trace("Should voting be compulsory?", claims)
    written = {"direct_answer": "On the evidence: turnout rises. On the values: people differ.",
               "what_i_assumed": ["Compulsory means attending."],
               "what_would_change": ["Evidence that turnout does not rise."]}
    trace.final_answer.update({
        "pipeline_stage": "answer",
        "definitions": [{"claim_id": "c2", "term": "compulsory", "chosen": "Attending a polling place",
                         "why_chosen": "Most systems allow a blank ballot.",
                         "meanings": [{"meaning": "Attending a polling place",
                                       "how_the_answer_changes": "Blank votes count."},
                                      {"meaning": "Casting a valid vote",
                                       "how_the_answer_changes": "Stronger compulsion."}]}],
        "perspectives": [{"claim_id": "c3", "why_these": "These are the main views.",
                          "contestedness": {"label": "contested_public", "rationale": "r",
                                            "basis": "model_prior", "quote": None},
                          "positions": [{"id": "p1", "name": "Civic duty", "who_holds_it": "Some",
                                         "case": "Voting is a duty like jury service.",
                                         "relies_on": ["Turnout rises."]},
                                        {"id": "p2", "name": "Freedom not to vote",
                                         "who_holds_it": "Others",
                                         "case": "Abstaining is a choice.", "relies_on": []}]}],
        "draft": {**written, "direct_answer": "Turnout rises, so it should be compulsory."},
        "answer": written,
        "critic": {"issues": [{"type": "loaded_framing", "text": "Picks a side on the value."}],
                   "edit_distance": 0.4, "revised": True, "changed_verdicts": []},
    })
    return trace


def test_the_full_answer_shows_every_section_in_order():
    with patch("engine.pipeline.run_pipeline", return_value=full_trace()):
        at = ask(AppTest.from_file(APP).run(), "Should voting be compulsory?")
    assert not at.exception
    headers = [h.value for h in at.subheader]
    assert headers == ["Answer", "What the evidence shows", "Definitions",
                       "Where it comes down to values"]
    text = all_text(at)
    assert "On the evidence: turnout rises. On the values: people differ." in text
    assert "Attending a polling place :blue-badge[Used in this answer]" in text
    assert "Voting is a duty like jury service." in text and "Abstaining is a choice." in text
    assert "Why these positions: These are the main views." in text
    assert "Compulsory means attending." in text and "Evidence that turnout does not rise." in text
    assert "Turnout rises, so it should be compulsory." in text      # the draft, in the critic box
    assert any(e.label.startswith("What a critic found before you saw this (1 issue)")
               for e in at.expander)


def test_a_password_is_asked_for_when_one_is_set(monkeypatch):
    monkeypatch.setenv("APP_PASSWORD", "letmein")
    at = AppTest.from_file(APP).run()
    assert not at.text_area                                     # no question box yet
    at.text_input[0].set_value("wrong")
    at.button[0].click().run()
    assert "not right" in at.error[0].value and not at.text_area
    at.text_input[0].set_value("letmein")
    at.button[0].click().run()
    assert at.text_area(key="question") is not None


def test_the_question_limit_stops_further_questions(monkeypatch):
    monkeypatch.setenv("MAX_QUESTIONS_PER_SESSION", "1")
    with patch("engine.pipeline.run_pipeline", return_value=full_trace()) as run:
        at = ask(AppTest.from_file(APP).run(), "Should voting be compulsory?")
        ask(at, "Another question?")
    assert run.call_count == 1
    assert "Questions left in this session: 0" in all_text(at)


def test_the_feedback_link_carries_the_answer_id(monkeypatch):
    monkeypatch.setenv("FEEDBACK_FORM_URL", "https://forms.example/viewform?entry.1={answer_id}")
    with patch("engine.pipeline.run_pipeline", return_value=full_trace()):
        at = ask(AppTest.from_file(APP).run(), "Should voting be compulsory?")
    links = [b for b in at.get("link_button")]
    assert links and links[0].proto.url == "https://forms.example/viewform?entry.1=abc123def456"


def test_the_placeholder_form_link_is_ignored():
    from engine.config import usable_form_url
    assert usable_form_url("https://docs.google.com/forms/d/e/.../viewform?x={answer_id}") == ""
    assert usable_form_url("https://forms.example/v?x={answer_id}") != ""


def test_feedback_is_saved_with_the_answer_id(tmp_path):
    with patch("engine.pipeline.run_pipeline", return_value=full_trace()):
        at = ask(AppTest.from_file(APP).run(), "Should voting be compulsory?")
    at.text_area(key="wrong_abc123def456").set_value("The second position was too short.")
    send = next(b for b in at.button if b.label == "Send feedback")
    send.click().run()
    saved = [json.loads(line) for line in (tmp_path / "feedback.jsonl").read_text().splitlines()]
    assert saved[0]["answer_id"] == "abc123def456"
    assert saved[0]["wrong_missing_confusing"] == "The second position was too short."
    assert "feedback on this answer was saved" in at.success[0].value
