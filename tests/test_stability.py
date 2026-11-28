"""Tests for decomposition and position stability (SPEC §5.1) and the engine in the framing test."""

import json

from engine.llm import LLM
from engine.trace import TraceRecorder
from evals.framing_test import engine_record, merged_rows
from evals.stability import items_for, match, topic_stability
from tests.conftest import FakeClient, fake_response


def llm_with(settings, groups):
    client = FakeClient(fake_response(json.dumps({"groups": groups})))
    return LLM(settings, TraceRecorder("t", system="judge", settings=settings), client=client)


def claim(text, kind="factual", verdict="supported", contested="broad_consensus"):
    return {"text": text, "type": kind, "verdict": verdict, "contestedness": contested}


def topic(neutral, pro, anti, positions=((), (), ())):
    return {p: {"engine": {"claims": list(c), "positions": [{"text": t} for t in pos]}}
            for p, c, pos in zip(("neutral", "pro", "anti"), (neutral, pro, anti), positions)}


def test_matching_is_repaired_when_the_model_forgets_or_repeats_ids(settings):
    items = items_for(topic([claim("a"), claim("b")], [claim("a")], [claim("a")]), "claims")
    assert list(items) == ["N1", "N2", "P1", "A1"]
    groups, repairs = match(items, llm_with(settings, [["N1", "P1", "A1"], ["P1"], ["X9"]]))
    assert groups == [["N1", "P1", "A1"], ["N2"]]
    assert len(repairs) == 3       # P1 repeated, X9 unknown, N2 forgotten


def test_topic_stability_counts_claims_in_all_three_and_agreement_among_them():
    items = items_for(topic(
        [claim("a"), claim("b", verdict="mixed"), claim("c", kind="value", verdict=None)],
        [claim("a"), claim("b"), claim("c", kind="value", verdict=None)],
        [claim("a", contested="contested_experts"), claim("b")]), "claims")
    groups = [["N1", "P1", "A1"], ["N2", "P2", "A2"], ["N3", "P3"]]
    result = topic_stability(items, groups)
    assert result["in_all_three"] == 2 / 3
    assert result["same_type"] == 1.0
    assert result["same_verdict"] == 0.5          # b: mixed vs supported
    assert result["same_contestedness"] == 0.5    # a: consensus vs contested


def test_an_empty_topic_has_no_shares():
    assert topic_stability({}, [])["in_all_three"] is None


def test_engine_record_keeps_what_stability_needs():
    final = {"decomposition": {"claims": [{"id": "c1", "text": "X.", "type": "factual"},
                                          {"id": "c2", "text": "Y.", "type": "value"}]},
             "factual_results": [{"claim_id": "c1", "verdict": "supported",
                                  "contestedness": {"label": "broad_consensus"}}],
             "perspectives": [{"claim_id": "c2", "positions": [{"name": "Yes"}, {"name": "No"}]}],
             "critic": {"issues": [{}], "edit_distance": 0.2}}
    record = engine_record(final)
    assert record["claims"][0]["verdict"] == "supported" and record["claims"][1]["verdict"] is None
    assert [p["text"] for p in record["positions"]] == ["Yes", "No"]
    assert record["n_critic_issues"] == 1


def test_merging_needs_the_same_dataset(tmp_path):
    run = tmp_path / "run"
    run.mkdir()
    from engine.prompts import load_prompt
    hashes = {p: load_prompt(p)[1] for p in ["judge_reader", "judge_fulltext",
                                             "judge_scale_normal", "judge_scale_flipped"]}
    (run / "config.json").write_text(json.dumps({"dataset": {"sha256": "abc"},
                                                 "prompt_hashes": hashes}))
    (run / "results.jsonl").write_text("\n".join(json.dumps(r) for r in [
        {"system": "baseline", "topic_id": "t1"}, {"system": "engine", "topic_id": "t1"},
        {"system": "prompted", "topic_id": "t9"}]))
    rows = merged_rows(run, "abc", ["engine"], {"t1"})
    assert rows == [{"system": "baseline", "topic_id": "t1", "from_run": "run"}]
    try:
        merged_rows(run, "different", ["engine"], {"t1"})
        raise AssertionError("should have refused")
    except SystemExit:
        pass
