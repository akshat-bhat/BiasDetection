"""Tests for prompts, pricing and the trace writer."""

import json

import pytest

from engine.pricing import cost_usd
from engine.prompts import load_prompt, render
from engine.schemas import TraceStep
from engine.trace import TraceRecorder


def test_render_fills_placeholders_and_keeps_json_braces():
    out = render('Claim: {{claim}}\nReturn {"label": "..."}', {"claim": "X"})
    assert out == 'Claim: X\nReturn {"label": "..."}'


def test_render_rejects_missing_and_unused_variables():
    with pytest.raises(ValueError, match="not provided"):
        render("{{a}} {{b}}", {"a": "1"})
    with pytest.raises(ValueError, match="not used"):
        render("{{a}}", {"a": "1", "b": "2"})


def test_prompt_hash_changes_when_text_changes(tmp_path):
    (tmp_path / "p.md").write_text("one", encoding="utf-8")
    _, h1 = load_prompt("p", tmp_path)
    (tmp_path / "p.md").write_text("two", encoding="utf-8")
    _, h2 = load_prompt("p", tmp_path)
    assert h1 != h2


def test_cost_with_cache_and_unknown_model():
    # terra: 800 uncached * 1.00 + 200 cached * 0.05 + 500 out * 5.00, per 1M
    assert cost_usd("gpt-6.1-terra", "default", 1000, 200, 500) == pytest.approx(
        (800 * 1.00 + 200 * 0.05 + 500 * 5.00) / 1e6)
    with pytest.raises(KeyError, match="No price"):
        cost_usd("some-new-model", "default", 1, 0, 1)


def test_trace_written_to_file_and_index(settings):
    rec = TraceRecorder("Is coffee healthy?", system="engine", settings=settings)
    rec.add_step(TraceStep(name="decompose", model="m", reasoning_effort="medium",
                           service_tier="default", input="in", output="out", usd=0.01))
    rec.finish({"text": "answer"})

    saved = json.loads((settings.data_dir / "traces" / f"{rec.answer_id}.json").read_text())
    assert saved["question"] == "Is coffee healthy?"
    assert saved["total_usd"] == pytest.approx(0.01)
    assert saved["steps"][0]["name"] == "decompose"
    index = [json.loads(l) for l in (settings.data_dir / "traces" / "index.jsonl").read_text().splitlines()]
    assert index[0]["answer_id"] == rec.answer_id and index[0]["system"] == "engine"
