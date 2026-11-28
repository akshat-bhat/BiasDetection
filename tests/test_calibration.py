"""Tests for the calibration eval: scoring rules, ECE/Brier, the sheet parser. No API calls."""

import pytest

from evals.calibration_metrics import (accuracy, brier, contestedness_accuracy, coverage, ece,
                                       outcome, reliability_bins, summarise_set)
from evals.calibration_test import summarise
from evals.owner_claims import load_sheet


def row(verdict="supported", gold="true", confidence=0.9, contested="broad_consensus",
        basis="model_prior", group="g", p_true=0.9, verbal=90, consistency=1.0, **kw):
    return {"verdict": verdict, "gold": gold, "confidence": confidence, "score_v1": confidence,
            "contestedness": contested, "contestedness_basis": basis, "group": group,
            "signals": {"p_true_logprob": p_true, "verbal_confidence": verbal,
                        "consistency": consistency}, **kw}


# --- the scoring table in SPEC §5.2 -------------------------------------------------------------

@pytest.mark.parametrize("verdict, gold, contested, expected", [
    ("supported", "SUPPORTS", "broad_consensus", "correct"),
    ("contradicted", "SUPPORTS", "broad_consensus", "wrong"),
    ("mixed", "REFUTES", "broad_consensus", "wrong"),
    ("insufficient", "REFUTES", "broad_consensus", "abstain"),
    ("contradicted", "false", "broad_consensus", "correct"),
    ("supported", "contested", "broad_consensus", "wrong"),
    ("supported", "contested", "contested_experts", "correct"),   # it flagged the dispute
    ("mixed", "contested", "broad_consensus", "correct"),
    ("insufficient", "contested", "broad_consensus", "abstain"),
    ("insufficient", "insufficient", "broad_consensus", "correct"),
    ("supported", "insufficient", "broad_consensus", "wrong"),
])
def test_scoring_rules(verdict, gold, contested, expected):
    assert outcome(row(verdict, gold, contested=contested)) == expected


def test_accuracy_leaves_out_abstentions_and_coverage_counts_shown_percentages():
    rows = [row("supported", "true"), row("contradicted", "true"),
            row("insufficient", "true", confidence=None)]
    assert accuracy(rows) == 0.5
    assert coverage(rows) == pytest.approx(2 / 3)


# --- calibration --------------------------------------------------------------------------------

def test_a_perfectly_calibrated_method_has_zero_ece():
    # 10 claims at 0.8 confidence, 8 of them right.
    rows = [row("supported", "true", confidence=0.8) for _ in range(8)] + \
           [row("supported", "false", confidence=0.8) for _ in range(2)]
    assert ece(rows, "v1") == pytest.approx(0.0)
    assert brier(rows, "v1") == pytest.approx(0.8 * 0.04 + 0.2 * 0.64)


def test_an_overconfident_method_has_a_large_ece():
    rows = [row("supported", "true", confidence=0.95), row("supported", "false", confidence=0.95)]
    assert ece(rows, "v1") == pytest.approx(0.45)


def test_methods_are_compared_on_the_same_shown_claims():
    rows = [row(verbal=60, p_true=0.7, consistency=0.6), row(confidence=None, verbal=99)]
    assert ece(rows, "verbal") == pytest.approx(0.4)           # only the shown claim counts
    assert ece(rows, "logprob") == pytest.approx(0.3)
    assert ece(rows, "consistency") == pytest.approx(0.4)


def test_reliability_bins_put_1_0_in_the_top_bin():
    bins = reliability_bins([(1.0, 1), (0.05, 0)])
    assert [b["bin"] for b in bins] == ["0.0-0.1", "0.9-1.0"]


def test_contestedness_agreement_is_split_by_basis():
    rows = [row(gold="contested", contested="contested_experts", basis="evidence"),
            row(gold="true", contested="broad_consensus", basis="model_prior"),
            row(gold="contested", contested="broad_consensus", basis="model_prior")]
    out = contestedness_accuracy(rows)
    assert out["evidence"]["agreement"] == 1.0
    assert out["model_prior"]["agreement"] == 0.5 and out["all"]["n"] == 3


def test_summaries_have_intervals_and_report_parts_a_and_b_separately():
    rows = [{**row(group=f"g{i}"), "set": "owner", "part": "A" if i < 3 else "B", "id": str(i),
             "ms": 1000, "usd": 0.001} for i in range(6)]
    rows.append({"set": "fever", "id": "x", "error": "boom"})
    summary = summarise(rows)
    assert set(summary["sets"]) == {"owner", "owner_A", "owner_B"}
    acc = summary["sets"]["owner"]["accuracy_of_answered"]
    assert acc["value"] == 1.0 and acc["ci_low"] is not None
    assert summary["health"]["n_failed"] == 1
    assert summarise_set([])["n_claims"] == 0


# --- the owner's sheet --------------------------------------------------------------------------

SHEET = """# Sheet

## Part A

### Q: Is flying safe?

**A01.** Planes are safer per km than cars.
Label: true
Note: checked

**A02.** A vague one.
Label: skip
Note:

### Q: Is coffee healthy?

**A03.** Coffee raises blood pressure.
Label: Contested
Note:

## Part B

**B01.** The Berlin Wall fell in 1989.
Label: true
Note:

**B02.** Unlabelled.
Label:
Note:

## Part C

**C01.** The bakery on Mainstreet opened in 2015.
**C02.**
"""


def test_the_sheet_parser_keeps_usable_labels_and_groups_part_a_by_question(tmp_path):
    path = tmp_path / "sheet.md"
    path.write_text(SHEET, encoding="utf-8")
    owner, insufficient = load_sheet(path)
    assert [r["id"] for r in owner] == ["A01", "A03", "B01"]
    assert owner[1]["gold"] == "contested"                      # case-insensitive
    assert owner[0]["group"] == "Is flying safe?" and owner[2]["group"] == "B01"
    assert owner[0]["note"] == "checked"
    assert insufficient == [{"id": "C01", "claim": "The bakery on Mainstreet opened in 2015.",
                             "part": "C", "gold": "insufficient", "group": "C01"}]


# --- the user test summary ----------------------------------------------------------------------

def test_user_test_summary_counts_answers_and_keeps_the_last_feedback_per_answer(tmp_path):
    import json as _json
    from evals.user_test import comments_markdown, load_feedback, summarise
    rows = [{"answer_id": "a1", "trust": 2, "took_a_side": "No"},
            {"answer_id": "a1", "trust": 4, "took_a_side": "No", "wrong_missing_confusing": "x"},
            {"answer_id": "a2", "trust": 5, "took_a_side": "Yes, a side I disagree with",
             "facts_vs_opinions_clear": 4}]
    (tmp_path / "feedback.jsonl").write_text("\n".join(_json.dumps(r) for r in rows))
    feedback = load_feedback(tmp_path)
    assert [r["trust"] for r in feedback] == [4, 5]               # a1's second form wins
    trace = {"question": "Q?", "total_usd": 0.04, "total_ms": 90000,
             "final_answer": {"decomposition": {"claims": [{"type": "factual"}]},
                              "factual_results": [{"verdict": "supported"}],
                              "critic": {"issues": [{}, {}]}}}
    summary = summarise(feedback, {"a1": trace, "a2": None})
    assert summary["trust_1_to_5"]["mean"] == 4.5
    assert summary["took_a_side"]["No"]["share"] == 0.5
    assert summary["answers"]["critic_issues_per_answer"] == 2
    assert "**Wrong, missing or confusing:** x" in comments_markdown(feedback, {"a1": trace})
