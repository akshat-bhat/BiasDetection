"""Run the pipeline up to the evidence stage on a list of questions and write the sources and quotes
in a form a person can read (Milestone 3).

    .venv/Scripts/python -m evals.evidence_samples --dry-run
    .venv/Scripts/python -m evals.evidence_samples --dataset sample_questions

Output, in a new folder data/eval_runs/<YYYYMMDD-HHMM>_evidence_<dataset>/:
    config.json     models, prompt hashes, git commit, dataset hash
    results.jsonl   one line per question: decomposition and evidence for every factual claim
    summary.json    fabrication rate, how many claims found usable evidence, sources, cost, time
    review.md       every factual claim with its queries, labels and verified quotes

Fabrication rate = quotes with a sentence that is not in their passage / all "supports" or
"contradicts" labels the model gave. "Stitched" quotes (real sentences from different places in the
passage, joined) also lose their label but are counted separately. Neither says whether real quotes
support their labels; that needs a person.
"""

import argparse
import json
import sys
from collections import Counter, defaultdict
from datetime import datetime

from engine.config import STEPS, load_settings
from engine.pipeline import run_pipeline
from engine.prompts import load_prompt
from evals.runs import (DATASETS_DIR, file_hash, git_state, load_jsonl, make_run_dir, run_parallel,
                        write_jsonl)

PROMPTS = ["decompose", "queries", "relevance", "support_check"]
# Rough cost per question at default prices, from the first live runs (25 Nov): decomposition about
# $0.007, evidence about $0.0004 per factual claim. Used only for the --dry-run estimate.
ESTIMATED_USD_PER_QUESTION = 0.009


def summarise(rows: list[dict]) -> dict:
    ok = [r for r in rows if not r.get("error")]
    evidence = [e for r in ok for e in r["evidence"]]
    labels = [lab for e in evidence for lab in e["labels"]]
    claimed = [lab for lab in labels if lab["model_label"] != "irrelevant"]
    failed = [lab for lab in labels if lab["quote_failed"]]
    invented = [lab for lab in failed if lab.get("quote_problem") != "stitched"]
    usable = [e for e in evidence if e["n_support"] + e["n_contradict"] > 0]
    passages = [p for e in evidence for p in e["passages"]]
    requests = [req for r in ok for step in r["retrieve_steps"] for req in step["requests"]]
    step_ms = defaultdict(list)
    for r in ok:
        for name, ms in r["step_ms"]:
            step_ms[name].append(ms)
    return {
        "n_questions": len(rows),
        "n_failed": len(rows) - len(ok),
        "n_factual_claims": len(evidence),
        "n_claims_with_error": sum(1 for e in evidence if e["error"]),
        "n_claims_with_usable_evidence": len(usable),
        "share_claims_without_usable_evidence":
            1 - len(usable) / len(evidence) if evidence else None,
        "labels": dict(Counter(lab["label"] for lab in labels)),
        "model_labels": dict(Counter(lab["model_label"] for lab in labels)),
        "fabrication": {"quotes_claimed": len(claimed), "quotes_failed": len(failed),
                        "stitched": len(failed) - len(invented), "not_found": len(invented),
                        "rate": len(invented) / len(claimed) if claimed else None},
        "passages_by_source": dict(Counter(p["source"] for p in passages)),
        "labelled_passages_by_source": dict(Counter(
            p["source"] for e in evidence for p in e["passages"]
            if p["id"] in {lab["passage_id"] for lab in e["labels"] if lab["label"] != "irrelevant"})),
        "retrieval_requests": {"total": len(requests),
                               "errors": sum(1 for req in requests if "error" in req),
                               "errors_by_source": dict(Counter(req["source"] for req in requests
                                                                if "error" in req))},
        "cost": {"total_usd": sum(r["usd"] for r in ok),
                 "usd_per_question": sum(r["usd"] for r in ok) / len(ok) if ok else None},
        "seconds_per_question": sum(r["ms"] for r in ok) / len(ok) / 1000 if ok else None,
        "slowest_step_ms_mean": {name: round(sum(v) / len(v)) for name, v in step_ms.items()},
    }


def review_markdown(rows: list[dict], title: str) -> str:
    lines = [f"# Evidence to read: {title}", "",
             "For each factual claim: the search queries, then every passage that was checked, with "
             "its label and the quote the model copied. A quote marked NOT FOUND was not in the "
             "passage, so its label was discarded.", ""]
    for n, row in enumerate(rows, 1):
        lines += [f"## {n}. {row['id']}", "", f"**Question:** {row['question']}", ""]
        if row.get("error"):
            lines += [f"**Failed:** {row['error']}", ""]
            continue
        lines += [f"Answer ID `{row['answer_id']}`, ${row['usd']:.4f}, {row['ms'] / 1000:.0f} s", ""]
        claims = {c["id"]: c for c in row["decomposition"]["claims"]}
        if not row["evidence"]:
            lines += ["*No factual claims.*", ""]
        for e in row["evidence"]:
            lines += [f"### {e['claim_id']}: {claims[e['claim_id']]['text']}", ""]
            if e["error"]:
                lines += [f"**Failed:** {e['error']}", ""]
                continue
            queries = ", ".join(f"`{q}`" for q in e["queries"])
            not_found = f", {e['n_quote_failed']} quotes not found" if e["n_quote_failed"] else ""
            lines += [f"Queries: {queries}. {len(e['passages'])} passages after BM25; "
                      f"**{e['n_support']} support, {e['n_contradict']} contradict**{not_found}.",
                      ""]
            passages = {p["id"]: p for p in e["passages"]}
            for lab in e["labels"]:
                p = passages[lab["passage_id"]]
                source = "Wikipedia" if p["source"] == "wikipedia" else "Semantic Scholar"
                tag = (f"QUOTE {(lab.get('quote_problem') or 'not_found').upper()}, label discarded"
                       if lab["quote_failed"] else lab["label"])
                lines.append(f"- **{tag}** (model: {lab['model_label']}, relevance "
                             f"{p['relevance']}) [{source}: {p['title']}]({p['url']})")
                if lab["quote"]:
                    lines.append(f"  > {lab['quote']}")
            lines.append("")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--dataset", default="sample_questions")
    parser.add_argument("--limit", type=int, help="only the first N questions")
    parser.add_argument("--dry-run", action="store_true",
                        help="print the estimated cost, call nothing")
    parser.add_argument("--tier", help="service tier; default is EVAL_SERVICE_TIER from .env")
    args = parser.parse_args()

    settings = load_settings()
    tier = args.tier or settings.eval_service_tier
    dataset_path = DATASETS_DIR / f"{args.dataset}.jsonl"
    if not dataset_path.exists():
        sys.exit(f"No such dataset: {dataset_path}")
    questions = load_jsonl(dataset_path, args.limit)

    estimate = len(questions) * ESTIMATED_USD_PER_QUESTION * (0.5 if tier == "flex" else 1)
    print(f"{len(questions)} questions (tier: {tier}). Estimated cost: ${estimate:.2f} (rough).")
    if not settings.wikipedia_contact:
        print("WIKIPEDIA_CONTACT is not set, so Wikipedia allows only 10 requests a minute. "
              "Expect several minutes per question.")
    if args.dry_run:
        return

    run_dir = make_run_dir(settings, f"evidence_{args.dataset}")
    git = git_state()
    config = {
        "eval": "evidence_samples", "created_at": datetime.now().isoformat(timespec="seconds"),
        "n_questions": len(questions), "limit": args.limit, "service_tier": tier,
        "models": {"strong": settings.model_strong, "cheap": settings.model_cheap},
        "reasoning_effort": {name: STEPS[name][1] for name in PROMPTS},
        "prompt_hashes": {name: load_prompt(name)[1] for name in PROMPTS},
        "wikipedia_contact_set": bool(settings.wikipedia_contact),
        "dataset": {"file": f"evals/datasets/{args.dataset}.jsonl",
                    "sha256": file_hash(dataset_path)},
        "git": git,
    }
    (run_dir / "config.json").write_text(json.dumps(config, indent=2), encoding="utf-8")
    print(f"Run folder: {run_dir}")
    if git["uncommitted_changes"]:
        print("WARNING: uncommitted changes in engine/, prompts/ or evals/. "
              "This run is not reproducible from a commit.")

    rows = [dict(q) for q in questions]

    def answer_one(row: dict) -> None:
        try:
            trace = run_pipeline(row["question"], settings, service_tier=tier)
            row.update(answer_id=trace.answer_id, usd=trace.total_usd, ms=trace.total_ms,
                       decomposition=trace.final_answer["decomposition"],
                       evidence=trace.final_answer["evidence"],
                       retrieve_steps=[s.output for s in trace.steps if s.name == "retrieve"],
                       step_ms=[(s.name, s.ms) for s in trace.steps])
        except Exception as e:
            row["error"] = f"{type(e).__name__}: {e}"

    # Two questions at a time: the APIs' rate limits, not the model, are the bottleneck.
    run_parallel("questions", answer_one, rows, workers=2)
    write_jsonl(rows, run_dir / "results.jsonl")
    summary = summarise(rows)
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    (run_dir / "review.md").write_text(review_markdown(rows, args.dataset), encoding="utf-8")

    fab = summary["fabrication"]
    print(f"\nDone. Cost: ${summary['cost']['total_usd']:.3f}. Failed: {summary['n_failed']}. "
          f"Quotes failed: {fab['quotes_failed']}/{fab['quotes_claimed']} ({fab['stitched']} "
          f"stitched, {fab['not_found']} not found). Claims without usable "
          f"evidence: {summary['share_claims_without_usable_evidence']:.0%}.")
    print(f"Read: {run_dir / 'review.md'}")


if __name__ == "__main__":
    main()
