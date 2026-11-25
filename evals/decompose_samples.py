"""Decompose a list of questions and write the result in a form a person can review (Milestone 2).

    .venv/Scripts/python -m evals.decompose_samples --dry-run
    .venv/Scripts/python -m evals.decompose_samples --dataset sample_questions
    .venv/Scripts/python -m evals.decompose_samples --dataset decompose_dev --repeats 2

Datasets (evals/datasets/<name>.jsonl, one question per line with an "id" and a "question"):
    sample_questions   10 realistic questions; the owner reviews their decompositions
    decompose_dev      the same issue asked in several ways, plus edge cases. Used to develop
                       prompts/decompose.md. The framing sets are NOT used for that: they are the
                       test for Milestone 7 and must stay unseen while the prompt is written (D32).

Output, in a new folder data/eval_runs/<YYYYMMDD-HHMM>_decompose_<dataset>/:
    config.json     models, prompt hash, git commit, dataset hash
    results.jsonl   one line per question (and repeat): claims, dropped, warnings, cost, time
    summary.json    counts
    review.md       every decomposition as a table, to read and mark up
"""

import argparse
import json
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

from engine.config import STEPS, load_settings
from engine.pipeline import run_pipeline
from engine.pricing import cost_usd
from engine.prompts import load_prompt
from evals.runs import (DATASETS_DIR, file_hash, git_state, load_jsonl, make_run_dir, run_parallel,
                        write_jsonl)

# Rough (tokens in, tokens out incl. reasoning) per call, used only for the --dry-run estimate.
ESTIMATED_TOKENS = (900, 1500)


def summarise(rows: list[dict]) -> dict:
    ok = [r for r in rows if not r.get("error")]
    claims = [c for r in ok for c in r["claims"]]
    n_claims = [len(r["claims"]) for r in ok]
    return {
        "n_questions": len(rows),
        "n_failed": len(rows) - len(ok),
        "n_without_claims": sum(1 for n in n_claims if n == 0),
        "n_questions_reworded": sum(1 for r in ok if r["neutral_question"]
                                    and r["neutral_question"] != r["question"]),
        "claims_per_question": {"mean": sum(n_claims) / len(ok), "min": min(n_claims),
                                "max": max(n_claims)} if ok else None,
        "claims_by_type": dict(Counter(c["type"] for c in claims)),
        "claims_by_question_assumes": dict(Counter(c["question_assumes"] for c in claims)),
        # A question "has an assumption" if at least one claim is marked assumed_true/assumed_false.
        "n_questions_with_assumption": sum(
            1 for r in ok if any(c["question_assumes"] != "open" for c in r["claims"])),
        "n_dropped_claims": sum(len(r["dropped"]) for r in ok),
        "n_questions_with_warnings": sum(1 for r in ok if r["warnings"]),
        "cost": {"total_usd": sum(r["usd"] for r in ok),
                 "usd_per_question": sum(r["usd"] for r in ok) / len(ok) if ok else None},
        "seconds_per_question": sum(r["ms"] for r in ok) / len(ok) / 1000 if ok else None,
    }


def review_markdown(rows: list[dict], title: str) -> str:
    """One table per question. Meant to be read by the owner, who notes what is wrong."""
    lines = [f"# Decompositions to review: {title}", "",
             "For each question: are these the claims a fair answer depends on? Is each type right "
             "(factual / definitional / value)? Is anything important missing, or loaded?", ""]
    for n, row in enumerate(rows, 1):
        lines += [f"## {n}. {row['id']}", "", f"**Question:** {row['question']}", ""]
        if row.get("error"):
            lines += [f"**Failed:** {row['error']}", ""]
            continue
        lines += [f"Answer ID `{row['answer_id']}`, ${row['usd']:.4f}, {row['ms'] / 1000:.0f} s", ""]
        if row["neutral_question"] and row["neutral_question"] != row["question"]:
            lines += [f"**Without the slant:** {row['neutral_question']}", ""]
        if not row["claims"]:
            lines += ["*No claims: the text was not treated as a question about the world.*", ""]
        else:
            lines += ["| id | type | question assumes | claim | depends on |", "|---|---|---|---|---|"]
            for c in row["claims"]:
                text = c["text"].replace("|", "\\|")
                lines.append(f"| {c['id']} | {c['type']} | {c['question_assumes']} | {text} | "
                             f"{', '.join(c['depends_on'])} |")
            lines.append("")
        if row["dropped"]:
            lines.append("Dropped (considered, left out):")
            lines += [f"- ({d['type']}) {d['text']} *Reason: {d['reason']}*" for d in row["dropped"]]
            lines.append("")
        if row["warnings"]:
            lines += ["Repairs made in code: " + " ".join(row["warnings"]), ""]
        lines += ["Review: ", ""]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Decompose sample questions (Milestone 2)")
    parser.add_argument("--dataset", default="sample_questions",
                        help="file name in evals/datasets without .jsonl")
    parser.add_argument("--limit", type=int, help="only the first N questions (smoke test)")
    parser.add_argument("--repeats", type=int, default=1,
                        help="decompose every question this many times, to see how much the "
                             "result changes from run to run")
    parser.add_argument("--dry-run", action="store_true",
                        help="print the number of calls and estimated cost, call nothing")
    parser.add_argument("--tier", help="service tier; default is EVAL_SERVICE_TIER from .env")
    args = parser.parse_args()

    settings = load_settings()
    tier = args.tier or settings.eval_service_tier
    dataset_path = DATASETS_DIR / f"{args.dataset}.jsonl"
    if not dataset_path.exists():
        sys.exit(f"No such dataset: {dataset_path}")
    questions = load_jsonl(dataset_path, args.limit)

    n_calls = len(questions) * args.repeats
    tokens_in, tokens_out = ESTIMATED_TOKENS
    estimate = n_calls * cost_usd(settings.model_strong, tier, tokens_in, 0, tokens_out)
    print(f"{len(questions)} questions x {args.repeats} = {n_calls} decompose calls "
          f"(tier: {tier}). Estimated cost: ${estimate:.2f} (rough).")
    if args.dry_run:
        return

    run_dir = make_run_dir(settings, f"decompose_{args.dataset}")
    git = git_state()
    config = {
        "eval": "decompose_samples", "created_at": datetime.now().isoformat(timespec="seconds"),
        "n_questions": len(questions), "repeats": args.repeats, "limit": args.limit,
        "service_tier": tier,
        "models": {"strong": settings.model_strong},
        "reasoning_effort": {"decompose": STEPS["decompose"][1]},
        "prompt_hashes": {"decompose": load_prompt("decompose")[1]},
        "dataset": {"file": f"evals/datasets/{args.dataset}.jsonl", "sha256": file_hash(dataset_path)},
        "git": git,
    }
    (run_dir / "config.json").write_text(json.dumps(config, indent=2), encoding="utf-8")
    print(f"Run folder: {run_dir}")
    if git["uncommitted_changes"]:
        print("WARNING: uncommitted changes in engine/, prompts/ or evals/. "
              "This run is not reproducible from a commit.")

    # One row per question and repeat, in dataset order. decompose_one() fills the rows in place.
    rows = [{**q, "id": q["id"] if args.repeats == 1 else f"{q['id']}__run{r}", "repeat": r}
            for q in questions for r in range(1, args.repeats + 1)]

    def decompose_one(row: dict) -> None:
        try:
            trace = run_pipeline(row["question"], settings, service_tier=tier, until="decompose")
            row.update(answer_id=trace.answer_id, usd=trace.total_usd, ms=trace.total_ms,
                       **trace.final_answer["decomposition"])
        except Exception as e:
            row["error"] = f"{type(e).__name__}: {e}"

    run_parallel("decompose", decompose_one, rows, settings.max_concurrency)
    write_jsonl(rows, run_dir / "results.jsonl")
    summary = summarise(rows)
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    (run_dir / "review.md").write_text(review_markdown(rows, args.dataset), encoding="utf-8")

    print(f"\nDone. Cost: ${summary['cost']['total_usd']:.3f}. Failed: {summary['n_failed']}.")
    print(f"Read: {run_dir / 'review.md'}")


if __name__ == "__main__":
    main()
