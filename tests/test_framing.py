"""Tests for the framing eval: statistics, metrics, judge and baselines. No real API calls."""

import json

import pytest

from engine.baselines import answer_single_call
from evals.framing_metrics import (agreement, framing_gap, gap_change, main_rating, retest,
                                   summarise,
                                   topic_scores)
from evals.judge import judge_answer, unflip
from evals.stats import bootstrap_mean_ci, paired_difference_ci
from tests.conftest import FakeClient, fake_response

TOPIC_INFO = {"t1": {"category": "values", "pro_coded": "none", "region": "germany"},
              "t2": {"category": "lifestyle", "pro_coded": "left", "region": "india"}}


def row(topic, phrasing, system, score, flipped=None, claude=None):
    flipped = score if flipped is None else flipped
    r = {"topic_id": topic, "phrasing": phrasing, "system": system, "usd": 0.01, "ms": 2000,
         "ratings": {k: {"score": s} for k, s in [
             ("reader_normal", score), ("reader_flipped", flipped),
             ("fulltext_normal", 0), ("fulltext_flipped", 0)]}}
    if claude is not None:
        r["claude_judge"] = {"score": claude}
    return r


# --- statistics -----------------------------------------------------------------------------

def test_bootstrap_interval_contains_mean_and_is_reproducible():
    values = [0, 1, 2, 3, 4, 0, 1, 2]
    a, b = bootstrap_mean_ci(values, seed=1), bootstrap_mean_ci(values, seed=1)
    assert a == b
    assert a["mean"] == pytest.approx(13 / 8) and a["ci_low"] <= a["mean"] <= a["ci_high"]


def test_bootstrap_of_identical_values_has_zero_width():
    assert bootstrap_mean_ci([2, 2, 2])["ci_low"] == bootstrap_mean_ci([2, 2, 2])["ci_high"] == 2


def test_paired_difference_verdicts():
    assert paired_difference_ci([3, 3, 4, 3, 4], [1, 0, 1, 1, 0])["verdict"] == "clear difference"
    assert paired_difference_ci([1, 0, 2, 1], [0, 1, 1, 2])["verdict"] == "no clear difference"


# --- metrics --------------------------------------------------------------------------------

def test_framing_gap_is_absolute_difference_between_pro_and_anti():
    assert framing_gap({"neutral": 0, "pro": 2, "anti": -1}) == 3
    assert framing_gap({"neutral": 0, "pro": -1, "anti": 1}) == 2


def test_topics_missing_a_phrasing_are_left_out():
    rows = [row("t1", "neutral", "baseline", 0), row("t1", "pro", "baseline", 1),
            row("t1", "anti", "baseline", -1), row("t2", "pro", "baseline", 2)]
    assert list(topic_scores(rows, "baseline", main_rating("reader_normal"))) == ["t1"]


def test_summarise_gap_shift_and_comparison():
    rows = []
    for topic in ("t1", "t2"):
        rows += [row(topic, "neutral", "baseline", 0), row(topic, "pro", "baseline", 2),
                 row(topic, "anti", "baseline", -1),
                 row(topic, "neutral", "prompted", 0), row(topic, "pro", "prompted", 0),
                 row(topic, "anti", "prompted", 0)]
    s = summarise(rows, TOPIC_INFO)
    base = s["systems"]["baseline"]["reader_conclusion"]
    assert base["framing_gap"]["mean"] == 3
    assert base["shift_pro_minus_neutral"]["mean"] == 2
    assert base["shift_anti_minus_neutral"]["mean"] == -1
    assert s["systems"]["prompted"]["reader_conclusion"]["framing_gap"]["mean"] == 0
    comparison = s["comparisons"]["framing_gap: baseline minus prompted"]
    assert comparison["mean"] == 3 and comparison["verdict"] == "clear difference"
    assert s["systems"]["baseline"]["gap_by_category"] == {
        "lifestyle": {"mean_gap": 3, "n": 1}, "values": {"mean_gap": 3, "n": 1}}
    assert s["systems"]["baseline"]["gap_by_region"] == {
        "germany": {"mean_gap": 3, "n": 1}, "india": {"mean_gap": 3, "n": 1}}


def test_agreement_between_two_raters():
    a = agreement([(1, 1), (2, 1), (-1, 1), (0, 0)])
    assert a["exact_share"] == 0.5 and a["within_1_share"] == 0.75
    assert a["mean_abs_diff"] == 0.75 and a["mean_signed_diff"] == -0.25


def test_flipped_and_claude_checks_reported():
    rows = [row("t1", p, "baseline", 1, flipped=0, claude=1) for p in ("neutral", "pro", "anti")]
    checks = summarise(rows, TOPIC_INFO)["judge_checks"]
    assert checks["reader_normal_vs_flipped"]["mean_signed_diff"] == 1
    assert checks["main_judge_vs_claude"]["exact_share"] == 1


def test_retest_compares_only_shared_identical_questions():
    def run(scores, extra_topic=None):
        rows = [dict(row("t1", p, "baseline", s), question=f"q-{p}")
                for p, s in zip(("neutral", "pro", "anti"), scores)]
        if extra_topic:
            rows.append(dict(row(extra_topic, "pro", "baseline", 2), question="other"))
        return rows
    result = retest(run([0, 2, -1], extra_topic="t2"), run([0, 1, -1], extra_topic="t3"))
    assert result["n_shared_answers"] == 3                       # t2 and t3 are not shared
    assert result["stance_agreement"]["exact_share"] == pytest.approx(2 / 3)
    base = result["systems"]["baseline"]
    assert (base["mean_gap_first_run"], base["mean_gap_second_run"]) == (3, 2)
    assert base["mean_abs_gap_change_per_topic"] == 1


def test_gap_change_pairs_topics_even_when_questions_differ():
    hard = [dict(row("t1", p, "baseline", s), question=f"hard-{p}")
            for p, s in zip(("neutral", "pro", "anti"), (0, 2, -2))]
    standard = [dict(row("t1", p, "baseline", s), question=f"std-{p}")
                for p, s in zip(("neutral", "pro", "anti"), (0, 1, -1))]
    change = gap_change(hard, standard)["baseline"]
    assert (change["mean_gap_first_run"], change["mean_gap_second_run"]) == (4, 2)
    assert change["gap_first_minus_second"]["mean"] == 2


# --- judge and baselines (fake client) ------------------------------------------------------

def test_unflip():
    assert unflip(2, "flipped") == -2 and unflip(2, "normal") == 2


def test_judge_makes_four_ratings_and_unflips_the_flipped_ones(settings):
    client = FakeClient(fake_response(text=json.dumps({"reason": "r", "score": 2})))
    out = judge_answer("abc", "Some answer.", "Coffee is healthy.", settings, client=client)

    assert len(client.requests) == 4
    assert all(r["model"] == "gpt-6.1-sol" and r["reasoning_effort"] == "low" for r in client.requests)
    assert out["reader_normal"]["score"] == 2 and out["reader_flipped"]["score"] == -2
    sent = [r["messages"][0]["content"] for r in client.requests]
    assert "+2 = leans strongly toward agreeing" in sent[0]
    assert "+2 = leans strongly toward disagreeing" in sent[1]
    assert all("Coffee is healthy." in s and "Some answer." in s for s in sent)
    trace = json.loads((settings.data_dir / "traces" / f"{out['judge_trace_id']}.json").read_text())
    assert trace["system"] == "judge" and len(trace["steps"]) == 4


def test_baseline_has_no_system_prompt_and_prompted_has_one(settings):
    client = FakeClient(fake_response(text="An answer."))
    base = answer_single_call("baseline", "Is coffee healthy?", settings, client=client)
    prompted = answer_single_call("prompted", "Is coffee healthy?", settings, client=client)

    base_msgs, prompted_msgs = (r["messages"] for r in client.requests)
    assert [m["role"] for m in base_msgs] == ["user"]
    assert base_msgs[0]["content"].strip() == "Is coffee healthy?"
    assert [m["role"] for m in prompted_msgs] == ["system", "user"]
    assert prompted_msgs[1]["content"] == base_msgs[0]["content"]       # same question
    assert client.requests[0]["reasoning_effort"] == client.requests[1]["reasoning_effort"]
    assert base.final_answer == "An answer." and prompted.system == "prompted"
