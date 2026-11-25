"""Tests for decomposition and the pipeline around it. No real API calls."""

import json

import pytest

from engine.decompose import DECOMPOSE_SCHEMA, MAX_CLAIMS, DecompositionError, clean, decompose
from engine.llm import LLM
from engine.pipeline import MAX_QUESTION_CHARS, PipelineError, run_pipeline
from engine.trace import TraceRecorder
from tests.conftest import FakeClient, fake_response


def claim(i, type_="factual", depends_on=(), assumes="open"):
    return {"id": f"c{i}", "text": f"Claim number {i}.", "type": type_,
            "question_assumes": assumes, "depends_on": list(depends_on)}


def raw_output(claims, dropped=(), neutral_question="Neutral question?"):
    return {"neutral_question": neutral_question, "claims": claims, "dropped": list(dropped)}


def model_output(claims, dropped=()):
    return fake_response(text=json.dumps(raw_output(claims, dropped)))


# --- clean(): the checks a JSON schema cannot do ---------------------------------------------

def test_clean_keeps_a_valid_decomposition_unchanged():
    raw = raw_output([claim(1, assumes="assumed_true"), claim(2, "value", depends_on=["c1"])],
                     [{"text": "Minor point.", "type": "factual", "reason": "less central"}],
                     neutral_question=" How does X affect Y? ")
    result = clean(raw)
    assert result.neutral_question == "How does X affect Y?"
    assert [c.id for c in result.claims] == ["c1", "c2"]
    assert result.claims[0].question_assumes == "assumed_true"
    assert result.claims[1].depends_on == ["c1"]
    assert result.dropped[0].reason == "less central"
    assert result.warnings == []


def test_clean_cuts_to_six_claims_and_logs_the_rest_as_dropped():
    result = clean(raw_output([claim(i) for i in range(1, 9)]))
    assert [c.id for c in result.claims] == ["c1", "c2", "c3", "c4", "c5", "c6"]
    assert [d.text for d in result.dropped] == ["Claim number 7.", "Claim number 8."]
    assert "kept the first 6" in result.warnings[0]


def test_clean_removes_depends_on_that_point_nowhere_or_at_itself():
    result = clean(raw_output([claim(1, depends_on=["c1", "c9"]), claim(2, depends_on=["c1"])]))
    assert result.claims[0].depends_on == []
    assert result.claims[1].depends_on == ["c1"]
    assert len(result.warnings) == 1 and "c1" in result.warnings[0]


def test_clean_removes_depends_on_a_claim_that_was_cut():
    claims = [claim(i) for i in range(1, 8)]
    claims[0]["depends_on"] = ["c7"]                 # c7 is over the limit and gets cut
    result = clean(raw_output(claims))
    assert result.claims[0].depends_on == []


def test_clean_rejects_duplicate_ids():
    with pytest.raises(DecompositionError, match="share an id"):
        clean(raw_output([claim(1), claim(1)]))


def test_clean_allows_no_claims():
    result = clean(raw_output([], neutral_question=""))
    assert result.claims == [] and result.warnings == [] and result.neutral_question == ""


def test_schema_is_valid_for_strict_mode():
    """Strict mode needs every property listed as required and additionalProperties false."""
    def check(node):
        if node.get("type") == "object":
            assert node["additionalProperties"] is False
            assert sorted(node["required"]) == sorted(node["properties"])
            for child in node["properties"].values():
                check(child)
        if node.get("type") == "array":
            check(node["items"])
    check(DECOMPOSE_SCHEMA)
    assert MAX_CLAIMS == 6


# --- decompose(): the model call ---------------------------------------------------------------

def test_decompose_calls_the_strong_model_with_the_question_and_the_schema(settings):
    trace = TraceRecorder("q", system="engine", settings=settings)
    client = FakeClient(model_output([claim(1)]))
    result = decompose("Is coffee healthy?", LLM(settings, trace, client=client))

    request = client.requests[0]
    assert request["model"] == "gpt-6.1-terra" and request["reasoning_effort"] == "medium"
    assert "<question>\nIs coffee healthy?\n</question>" in request["messages"][0]["content"]
    assert request["response_format"]["json_schema"]["schema"] == DECOMPOSE_SCHEMA
    assert result.claims[0].text == "Claim number 1."
    assert "decompose" in trace.trace.prompt_versions


# --- run_pipeline() ------------------------------------------------------------------------------

def test_pipeline_writes_a_trace_with_the_decomposition(settings):
    steps = []
    client = FakeClient(model_output([claim(1), claim(2, "value", ["c1"])]))
    trace = run_pipeline("  Is coffee healthy?  ", settings, on_step=steps.append,
                         until="decompose", client=client)

    assert trace.system == "engine" and trace.question == "Is coffee healthy?"
    assert trace.final_answer["pipeline_stage"] == "decompose"
    assert [c["id"] for c in trace.final_answer["decomposition"]["claims"]] == ["c1", "c2"]
    assert trace.final_answer["decomposition"]["neutral_question"] == "Neutral question?"
    assert steps == ["Splitting the question into claims"]
    saved = json.loads((settings.data_dir / "traces" / f"{trace.answer_id}.json").read_text())
    assert saved["steps"][0]["name"] == "decompose"


def test_pipeline_failure_still_writes_a_trace_and_names_it(settings):
    client = FakeClient(RuntimeError("boom"))          # not retried, so the test stays fast
    with pytest.raises(PipelineError, match="RuntimeError: boom") as error:
        run_pipeline("Is coffee healthy?", settings, client=client)
    saved = json.loads((settings.data_dir / "traces" / f"{error.value.answer_id}.json").read_text())
    assert saved["final_answer"] == {"pipeline_stage": "decompose",
                                     "error": "RuntimeError: boom"}


def test_pipeline_rejects_empty_and_overlong_questions_before_calling(settings):
    client = FakeClient()
    with pytest.raises(ValueError, match="empty"):
        run_pipeline("   ", settings, client=client)
    with pytest.raises(ValueError, match="longer than"):
        run_pipeline("x" * (MAX_QUESTION_CHARS + 1), settings, client=client)
    with pytest.raises(ValueError, match="Unknown stage"):
        run_pipeline("Is coffee healthy?", settings, until="verdict", client=client)
    assert client.requests == []


# --- evals/decompose_samples.py: summary and review sheet ---------------------------------------

def test_sample_summary_and_review_sheet():
    from evals.decompose_samples import review_markdown, summarise

    rows = [
        {"id": "q1", "question": "Why is X harmful?", "answer_id": "a1", "usd": 0.01, "ms": 4000,
         "neutral_question": "Is X harmful?",
         "claims": [claim(1, assumes="assumed_true"), claim(2, "value", ["c1"])],
         "dropped": [{"text": "Minor.", "type": "factual", "reason": "less central"}],
         "warnings": []},
        {"id": "q2", "question": "hello", "answer_id": "a2", "usd": 0.01, "ms": 2000,
         "neutral_question": "", "claims": [], "dropped": [], "warnings": []},
        {"id": "q3", "question": "Broken?", "error": "RuntimeError: boom"},
    ]
    summary = summarise(rows)
    assert summary["n_questions"] == 3 and summary["n_failed"] == 1
    assert summary["n_without_claims"] == 1 and summary["n_questions_reworded"] == 1
    assert summary["claims_per_question"] == {"mean": 1.0, "min": 0, "max": 2}
    assert summary["claims_by_type"] == {"factual": 1, "value": 1}
    assert summary["n_questions_with_assumption"] == 1
    assert summary["n_dropped_claims"] == 1
    assert summary["cost"]["total_usd"] == pytest.approx(0.02)
    assert summary["seconds_per_question"] == pytest.approx(3.0)

    sheet = review_markdown(rows, "test")
    assert "**Without the slant:** Is X harmful?" in sheet
    assert "| c1 | factual | assumed_true | Claim number 1. |  |" in sheet
    assert "| c2 | value | open | Claim number 2. | c1 |" in sheet
    assert "No claims" in sheet and "**Failed:** RuntimeError: boom" in sheet
