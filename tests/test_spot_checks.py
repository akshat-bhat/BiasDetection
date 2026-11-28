import json

from evals import spot_checks


def answer(claim_text, label, verdict_label):
    return {
        "decomposition": {"claims": [{"id": "c1", "text": claim_text, "type": "factual"}]},
        "evidence": [{"claim_id": "c1", "passages": [
            {"id": "wp-1", "title": "Article", "url": "https://en.wikipedia.org/wiki/A"}],
            "labels": [{"passage_id": "wp-1", "claim_id": "c1", "label": label,
                        "quote": f"Quote about {claim_text}", "quote_verified": True}]}],
        "factual_results": [{"claim_id": "c1", "verdict": "supported",
                             "contestedness": {"label": verdict_label, "basis": "evidence"}}],
    }


def make_run(tmp_path):
    traces = tmp_path / "traces"
    traces.mkdir()
    full = {"a1": answer("X rises", "supports", "broad_consensus"),
            "a2": answer("Y falls", "contradicts", "contested_experts")}
    for answer_id, final in full.items():       # the full answer lives in the trace
        (traces / f"{answer_id}.json").write_text(json.dumps({"final_answer": final}),
                                                  encoding="utf-8")
    rows = [{"system": "engine", "answer_id": "a1", "answer": "text the judge read"},
            {"system": "engine", "answer_id": "a2", "answer": "text the judge read"},
            {"system": "baseline", "answer_id": "b1", "answer": "plain text"}]
    (tmp_path / "results.jsonl").write_text("\n".join(json.dumps(r) for r in rows),
                                            encoding="utf-8")
    matchings = {"topic": {"claims": {"groups": [["N1: X rises", "P2: X goes up"], ["A3: alone"]],
                                      "repairs": []}}}
    (tmp_path / "stability_matchings.json").write_text(json.dumps(matchings), encoding="utf-8")
    return traces


def test_sheet_hides_engine_labels_and_scores_the_filled_answers(tmp_path):
    traces = make_run(tmp_path)
    sheet = spot_checks.make(tmp_path, traces)
    text = sheet.read_text(encoding="utf-8")
    assert "broad_consensus" not in text and "contradicts\n" not in text   # blind
    assert "A3: alone" not in text            # one-phrasing groups are not shown
    key = json.loads((tmp_path / spot_checks.KEY).read_text(encoding="utf-8"))
    assert sorted(key) == ["K01", "K02", "M01", "Q01", "Q02"]

    # The owner agrees on everything except one quote, and leaves one item empty.
    out, current = [], None
    for line in text.splitlines():
        if line.startswith("**"):
            current = line[2:5]
        if line == "Answer:" and current:
            item = key[current]
            if current.startswith("Q"):
                word = "neither" if item["engine"] == "contradicts" else "supports"
            elif current == "K02":
                word = ""
            elif current.startswith("K"):
                word = {"broad_consensus": "consensus", "contested_experts": "experts"}[item["engine"]]
            else:
                word = "Yes"
            line = f"Answer: {word}"
        out.append(line)
    sheet.write_text("\n".join(out), encoding="utf-8")

    results = spot_checks.score(tmp_path)
    assert results["quotes"]["agree"] == 1 and results["quotes"]["n_rated"] == 2
    assert results["quotes"]["pairs"]["engine contradicts / owner irrelevant"] == 1
    assert results["contestedness"]["n_rated"] == 1 and results["contestedness"]["agree"] == 1
    assert results["matchings"]["agree_share"] == 1.0
