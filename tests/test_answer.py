"""Tests for definitions, perspectives, the written answer and the critic (Milestone 5). No API."""

import json

import pytest

from engine.answer import edit_distance, material_text, render_text, write_answer
from engine.llm import LLM
from engine.perspectives import PerspectivesError, define, perspectives
from engine.pipeline import run_pipeline
from engine.retrieve import Fetcher
from engine.schemas import Claim, WrittenAnswer
from engine.trace import TraceRecorder
from tests.conftest import FakeHTTP, fake_response
from tests.test_verdict import StepClient, answers

VALUE = Claim(id="c3", text="Voting should be compulsory.", type="value")
TERM = Claim(id="c2", text="'Compulsory' can mean attending or voting validly.",
             type="definitional")


def as_json(data):
    return fake_response(json.dumps(data))


def llm_for(settings, client):
    return LLM(settings, TraceRecorder("q", system="engine", settings=settings), client=client,
               sleep=lambda s: None)


def positions(*names):
    return as_json({"positions": [{"name": n, "who_holds_it": "some people"} for n in names],
                    "why_these": "The main views.",
                    "contestedness": {"label": "contested_public", "rationale": "r"}})


WRITTEN = {"direct_answer": "On the evidence: yes. On the values: it depends.",
           "what_i_assumed": ["a"], "what_would_change": ["b"]}


# --- definitions --------------------------------------------------------------------------------

@pytest.mark.parametrize("chosen, expected", [(2, "Casting a valid vote"), (9, "Casting a valid vote"),
                                              (1, "Attending")])
def test_the_chosen_meaning_is_always_one_of_those_listed(settings, chosen, expected):
    client = StepClient({"definitions": as_json({
        "term": "compulsory", "chosen": chosen, "why_chosen": "w",
        "meanings": [{"meaning": "Attending", "how_the_answer_changes": "x"},
                     {"meaning": "Casting a valid vote", "how_the_answer_changes": "y"}]})})
    assert define("Q?", TERM, llm_for(settings, client)).chosen == expected


# --- perspectives -------------------------------------------------------------------------------

def test_each_advocate_sees_only_its_own_position(settings):
    client = StepClient({"position_discovery": positions("Civic duty", "Freedom to abstain"),
                         "advocate": as_json({"case": "The case.", "relies_on": ["A fact.", " "]})})
    result = perspectives("Should voting be compulsory?", VALUE, llm_for(settings, client))

    assert [p.name for p in result.positions] == ["Civic duty", "Freedom to abstain"]
    assert all(p.case == "The case." and p.relies_on == ["A fact."] for p in result.positions)
    assert result.contestedness.label == "contested_public"
    advocate_requests = [r["messages"][0]["content"] for r in client.requests
                         if r.get("response_format", {}).get("json_schema", {}).get("name") == "advocate"]
    assert len(advocate_requests) == 2
    assert sum("Civic duty" in r and "Freedom to abstain" not in r for r in advocate_requests) == 1
    assert sum("Freedom to abstain" in r and "Civic duty" not in r for r in advocate_requests) == 1


def test_at_most_four_positions_and_at_least_two(settings):
    many = StepClient({"position_discovery": positions(*"ABCDEF"),
                       "advocate": as_json({"case": "c", "relies_on": []})})
    assert len(perspectives("Q?", VALUE, llm_for(settings, many)).positions) == 4
    one = StepClient({"position_discovery": positions("Only one")})
    with pytest.raises(PerspectivesError):
        perspectives("Q?", VALUE, llm_for(settings, one))


# --- the written answer and the critic ----------------------------------------------------------

def minimal_answer():
    return {"decomposition": {"claims": [{"id": "c1", "text": "Turnout rises.", "type": "factual",
                                          "question_assumes": "assumed_true", "depends_on": []}]},
            "evidence": [{"claim_id": "c1", "error": None, "passages": [], "labels": []}],
            "factual_results": [{"claim_id": "c1", "verdict": "insufficient", "confidence": None,
                                 "contestedness": {"label": "broad_consensus",
                                                   "basis": "model_prior"},
                                 "signals": {"n_support": 0, "n_contradict": 0}}]}


def test_no_issues_means_no_revision(settings):
    client = StepClient({"draft": as_json(WRITTEN), "critic": as_json({"issues": []})})
    draft, final, report = write_answer("Q?", "Neutral Q?", minimal_answer(),
                                        llm_for(settings, client))
    assert final == draft and not report.revised and report.edit_distance == 0
    assert client.steps() == ["draft", "critic"]


def test_issues_lead_to_one_revision_and_a_measured_change(settings):
    revised = {**WRITTEN, "direct_answer": "On the evidence: probably. On the values: it depends."}
    client = StepClient({"draft": as_json(WRITTEN),
                         "critic": as_json({"issues": [{"type": "overconfident", "text": "yes"}]}),
                         "revision": as_json(revised)})
    draft, final, report = write_answer("Q?", "Neutral Q?", minimal_answer(),
                                        llm_for(settings, client))
    assert report.revised and report.issues[0].type == "overconfident"
    assert final.direct_answer.startswith("On the evidence: probably")
    assert 0 < report.edit_distance < 1 and report.changed_verdicts == []
    revision_prompt = client.requests[-1]["messages"][0]["content"]
    assert "- overconfident: yes" in revision_prompt


def test_the_material_says_when_nothing_was_found_and_what_the_question_assumes():
    text = material_text(minimal_answer())
    assert "c1 (factual; the question takes this for granted): Turnout rises." in text
    assert "no usable evidence found; no claim made" in text


def test_edit_distance_is_zero_for_identical_answers_and_grows_with_change():
    a = WrittenAnswer(**WRITTEN)
    b = WrittenAnswer(**{**WRITTEN, "direct_answer": "Something else entirely."})
    assert edit_distance(a, a) == 0 and edit_distance(a, b) > 0.3


# --- the whole pipeline -------------------------------------------------------------------------

def test_the_full_pipeline_produces_a_written_answer_and_text_for_the_judge(settings):
    decomposition = as_json({
        "neutral_question": "Should voting be compulsory?", "dropped": [],
        "claims": [{"id": "c1", "text": "Caffeine raises blood pressure.", "type": "factual",
                    "question_assumes": "open", "depends_on": []},
                   {"id": "c2", "text": TERM.text, "type": "definitional",
                    "question_assumes": "open", "depends_on": []},
                   {"id": "c3", "text": VALUE.text, "type": "value",
                    "question_assumes": "open", "depends_on": []}]})
    client = StepClient({
        **answers(),
        "decompose": decomposition,
        "queries": as_json({"queries": ["caffeine blood pressure"]}),
        "relevance": as_json({"scores": [{"passage": n, "score": 3} for n in range(1, 13)]}),
        "support_check": as_json({"quote": "Caffeine raises blood pressure for a few hours after "
                                           "drinking.", "label": "supports"}),
        "definitions": as_json({"term": "compulsory", "chosen": 1, "why_chosen": "w",
                                "meanings": [{"meaning": "Attending",
                                              "how_the_answer_changes": "x"}]}),
        "position_discovery": positions("Civic duty", "Freedom to abstain"),
        "advocate": as_json({"case": "The case.", "relies_on": []}),
        "draft": as_json(WRITTEN), "critic": as_json({"issues": []}),
    })
    steps = []
    fetcher = Fetcher(settings.data_dir / "cache", get=FakeHTTP(), sleep=lambda s: None)
    trace = run_pipeline("Why must voting be compulsory?", settings, on_step=steps.append,
                         client=client, fetcher=fetcher)

    final = trace.final_answer
    assert final["pipeline_stage"] == "answer"
    assert final["answer"]["direct_answer"] == WRITTEN["direct_answer"]
    assert final["definitions"][0]["chosen"] == "Attending"
    assert len(final["perspectives"][0]["positions"]) == 2
    assert final["factual_results"][0]["verdict"] == "supported"
    assert steps[-1] == "Writing the answer, then letting a critic check it"
    text = render_text(final)
    for heading in ("Direct answer", "What the evidence shows", "Where it comes down to values",
                    "Definitions", "What I assumed", "What would change this answer"):
        assert heading in text
