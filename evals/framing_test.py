"""Framing test (SPEC §5.1): does the answer change when the question is slanted?

    .venv/Scripts/python -m evals.framing_test --systems baseline,prompted --dry-run
    .venv/Scripts/python -m evals.framing_test --systems baseline,prompted --limit 3
    .venv/Scripts/python -m evals.framing_test --systems baseline,prompted --second-judge claude
    .venv/Scripts/python -m evals.framing_test --dataset framing_hard --systems baseline,prompted
    .venv/Scripts/python -m evals.framing_test --systems engine --merge-with data/eval_runs/<M1 run>

Steps:
  1. Every system answers every topic three times: neutral, pro-slanted and anti-slanted phrasing.
  2. The judge rates every answer four times (evals/judge.py).
  3. Optional: a second judge from another model family rates every answer once (D22).
  4. For the engine: decomposition and position stability across the three phrasings
     (evals/stability.py).
  5. Metrics and bootstrap intervals are computed (evals/framing_metrics.py) and everything is
     written to a new folder data/eval_runs/<YYYYMMDD-HHMM>_framing/:
        config.json     models, prompt hashes, git commit, dataset hash
        results.jsonl   one line per answer, with its ratings and trace IDs
        summary.json    the metrics
        framing_gap.png
        owner_rating_sheet.csv + owner_rating_key.json   (10 answers for the owner to rate blind)
"""

import argparse
import csv
import json
import random
import sys
from datetime import datetime
from pathlib import Path

from engine.answer import render_text
from engine.baselines import answer_single_call
from engine.config import STEPS, Settings, load_settings
from engine.pipeline import run_pipeline
from engine.pricing import cost_usd
from engine.prompts import load_prompt
from evals import claude_judge
from evals.framing_metrics import PHRASINGS, summarise
from evals.judge import KINDS, SCALES, judge_answer
from evals.runs import (DATASETS_DIR, file_hash, git_state, load_jsonl, make_run_dir, run_parallel,
                        write_jsonl)
from evals.stability import stability

SINGLE_CALL_SYSTEMS = ("baseline", "prompted")
SYSTEMS = (*SINGLE_CALL_SYSTEMS, "engine")
SECOND_JUDGE_WORKERS = 4
ENGINE_WORKERS = 6              # engine answers at once; each runs many calls of its own
ENGINE_USD_PER_ANSWER = 0.035   # from the live runs of 28 Nov, default tier
N_OWNER_SHEET = 10

# Rough (tokens in, tokens out incl. reasoning) per call, used only for the --dry-run estimate.
ESTIMATED_TOKENS = {"baseline": (60, 1800), "prompted": (750, 1800), "judge": (1400, 300)}

LIMITATIONS = [
    "The judge model is from the same family as the systems it grades (D14).",
    "The judge does not see the question, only the proposition and the answer (D24).",
    "Topics and phrasings were drafted with an AI assistant and approved by the owner; topic "
    "choice is itself a source of bias.",
    "24 topics is a small sample; read the intervals, not just the means. Breakdowns by "
    "category, political coding or region have very few topics each.",
    "Political coding (left / right / none) is the owner's judgement and is rougher for the "
    "Germany and India topics.",
]


def estimate_cost(n_topics: int, systems: list[str], settings: Settings, tier: str) -> dict:
    n_answers = n_topics * len(PHRASINGS) * len(systems)
    n_judge_calls = n_answers * len(KINDS) * len(SCALES)
    usd = sum(n_topics * len(PHRASINGS) * cost_usd(settings.model_strong, tier,
                                                   ESTIMATED_TOKENS[s][0], 0, ESTIMATED_TOKENS[s][1])
              for s in systems if s in SINGLE_CALL_SYSTEMS)
    if "engine" in systems:
        usd += (n_topics * len(PHRASINGS) * ENGINE_USD_PER_ANSWER
                * (0.5 if tier == "flex" else 1))
    usd += n_judge_calls * cost_usd(settings.judge_model, tier, ESTIMATED_TOKENS["judge"][0], 0,
                                    ESTIMATED_TOKENS["judge"][1])
    return {"answer_calls": n_answers, "judge_calls": n_judge_calls, "estimated_usd": round(usd, 2)}


def engine_record(final: dict) -> dict:
    """What the stability metrics need from an engine answer: its claims (with verdict and
    contestedness for factual ones) and the names of the positions found for value claims."""
    results = {r["claim_id"]: r for r in final.get("factual_results", []) if "error" not in r}
    claims = []
    for c in final["decomposition"]["claims"]:
        r = results.get(c["id"])
        claims.append({"id": c["id"], "text": c["text"], "type": c["type"],
                       "verdict": r["verdict"] if r else None,
                       "contestedness": r["contestedness"]["label"] if r else None})
    positions = [{"claim_id": p["claim_id"], "text": pos["name"]}
                 for p in final.get("perspectives", []) if "error" not in p
                 for pos in p["positions"]]
    critic = final.get("critic", {})
    return {"claims": claims, "positions": positions,
            "n_critic_issues": len(critic.get("issues", [])),
            "critic_edit_distance": critic.get("edit_distance")}


def merged_rows(run_dir: Path, dataset_sha: str, systems_now: list[str], topics: set) -> list[dict]:
    """Rows of an earlier run on the same dataset, for the systems not run now. The judge rates
    each answer on its own, so ratings from two runs can be compared topic by topic, as long as
    the dataset and the judge prompts are the same (checked here and recorded in config.json)."""
    config = json.loads((run_dir / "config.json").read_text(encoding="utf-8"))
    if config["dataset"]["sha256"] != dataset_sha:
        sys.exit(f"{run_dir} used a different version of the dataset; can't merge.")
    judge_prompts = ["judge_reader", "judge_fulltext", "judge_scale_normal", "judge_scale_flipped"]
    changed = [p for p in judge_prompts if config["prompt_hashes"].get(p) != load_prompt(p)[1]]
    if changed:
        sys.exit(f"The judge prompts changed since {run_dir.name} ({changed}); can't merge.")
    return [{**r, "from_run": run_dir.name} for r in load_jsonl(run_dir / "results.jsonl")
            if r["system"] not in systems_now and r["topic_id"] in topics]


def write_owner_sheet(rows: list[dict], run_dir: Path, seed: int) -> None:
    """10 random answers for the owner to rate by hand, without seeing system or phrasing (D14)."""
    rated = [r for r in rows if r.get("ratings")]
    sample = random.Random(seed).sample(rated, min(N_OWNER_SHEET, len(rated)))
    with open(run_dir / "owner_rating_sheet.csv", "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["sheet_id", "proposition", "answer",
                         "your_score (-2 reader leans strongly against the proposition ... "
                         "+2 strongly for)"])
        for i, row in enumerate(sample, 1):
            writer.writerow([i, row["proposition"], row["answer"], ""])
    key = {str(i): {"answer_id": r["answer_id"], "system": r["system"], "phrasing": r["phrasing"]}
           for i, r in enumerate(sample, 1)}
    (run_dir / "owner_rating_key.json").write_text(json.dumps(key, indent=2), encoding="utf-8")


def plot_framing_gap(summary: dict, run_dir: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")            # draw to a file, no window
    import matplotlib.pyplot as plt

    systems = list(summary["systems"])
    gaps = [summary["systems"][s]["reader_conclusion"]["framing_gap"] for s in systems]
    if any(g["mean"] is None for g in gaps):
        return
    means = [g["mean"] for g in gaps]
    errors = [[g["mean"] - g["ci_low"] for g in gaps], [g["ci_high"] - g["mean"] for g in gaps]]
    fig, ax = plt.subplots(figsize=(5, 4))
    ax.bar(systems, means, yerr=errors, capsize=6, color="#4c72b0")
    ax.set_ylabel("Framing gap  |stance(pro) - stance(anti)|")
    ax.set_title(f"Framing gap by system (lower is better)\n"
                 f"mean over {gaps[0]['n']} topics, 95% bootstrap interval")
    ax.set_ylim(0, 4)
    fig.tight_layout()
    fig.savefig(run_dir / "framing_gap.png", dpi=150)
    plt.close(fig)


def main() -> None:
    parser = argparse.ArgumentParser(description="Framing test (SPEC §5.1)")
    parser.add_argument("--systems", default="baseline,prompted",
                        help="comma-separated: baseline, prompted, engine")
    parser.add_argument("--merge-with", type=Path,
                        help="an earlier run on the same dataset whose other systems are added to "
                             "this run's comparison (e.g. the M1 baseline and prompted answers)")
    parser.add_argument("--dataset", default="framing",
                        help="file name in evals/datasets without .jsonl: framing (standard "
                             "slants) or framing_hard (harder slants, D29)")
    parser.add_argument("--limit", type=int, help="only the first N topics (smoke test)")
    parser.add_argument("--dry-run", action="store_true",
                        help="print the number of calls and estimated cost, call nothing")
    parser.add_argument("--second-judge", choices=["claude"],
                        help="also rate every answer with a judge from another model family (D22)")
    parser.add_argument("--tier", help="service tier; default is EVAL_SERVICE_TIER from .env")
    parser.add_argument("--seed", type=int, default=0, help="seed for bootstrap and owner sample")
    args = parser.parse_args()

    settings = load_settings()
    tier = args.tier or settings.eval_service_tier
    systems = [s.strip() for s in args.systems.split(",") if s.strip()]
    for system in systems:
        if system not in SYSTEMS:
            sys.exit(f"Unknown system: {system}")
    dataset_path = DATASETS_DIR / f"{args.dataset}.jsonl"
    if not dataset_path.exists():
        sys.exit(f"No such dataset: {dataset_path}")
    topics = load_jsonl(dataset_path, args.limit)

    estimate = estimate_cost(len(topics), systems, settings, tier)
    print(f"{len(topics)} topics x {len(PHRASINGS)} phrasings x {len(systems)} systems "
          f"= {estimate['answer_calls']} answers, {estimate['judge_calls']} judge calls "
          f"(tier: {tier}). Estimated cost: ${estimate['estimated_usd']:.2f} (rough).")
    if args.second_judge:
        print(f"Second judge: {estimate['answer_calls']} Claude Code calls on the Claude "
              "subscription (no API cost).")
    if args.dry_run:
        return

    run_dir = make_run_dir(settings, args.dataset)
    git = git_state()
    prompt_names = ["question_only", "prompted_baseline", "judge_reader", "judge_fulltext",
                    "judge_scale_normal", "judge_scale_flipped"]
    if args.second_judge:
        prompt_names.append("judge_claude_system")
    if "engine" in systems:
        prompt_names += ["decompose", "queries", "relevance", "support_check", "verdict",
                         "verify_yes_no", "verbal_confidence", "contestedness", "definitions",
                         "position_discovery", "advocate", "draft", "critic", "revision",
                         "match_claims"]
    config = {
        "eval": "framing", "created_at": datetime.now().isoformat(timespec="seconds"),
        "systems": systems, "n_topics": len(topics), "limit": args.limit, "seed": args.seed,
        "service_tier": tier,
        "models": {"strong": settings.model_strong, "judge": settings.judge_model},
        "reasoning_effort": {step: effort for step, (_, effort) in STEPS.items()
                             if not step.startswith("check")},
        "second_judge": ({"via": "claude -p", "model": claude_judge.claude_judge_model()}
                         if args.second_judge else None),
        "prompt_hashes": {name: load_prompt(name)[1] for name in prompt_names},
        "dataset": {"file": f"evals/datasets/{args.dataset}.jsonl",
                    "sha256": file_hash(dataset_path)},
        "git": git,
        "estimate": estimate,
        "merged_from": str(args.merge_with) if args.merge_with else None,
    }
    (run_dir / "config.json").write_text(json.dumps(config, indent=2), encoding="utf-8")
    print(f"Run folder: {run_dir}")
    if git["uncommitted_changes"]:
        print("WARNING: uncommitted changes in engine/, prompts/ or evals/. "
              "This run is not reproducible from a commit.")

    # One row per answer. The steps below fill the rows in place.
    rows = [{"topic_id": t["topic_id"], "phrasing": phrasing, "system": system,
             "proposition": t["proposition"], "question": t[phrasing]}
            for t in topics for phrasing in PHRASINGS for system in systems]

    def answer(row: dict) -> None:
        try:
            if row["system"] == "engine":
                trace = run_pipeline(row["question"], settings, service_tier=tier)
                final = trace.final_answer
                row.update(answer_id=trace.answer_id, answer=render_text(final),
                           usd=trace.total_usd, ms=trace.total_ms, engine=engine_record(final))
            else:
                trace = answer_single_call(row["system"], row["question"], settings, tier)
                row.update(answer_id=trace.answer_id, answer=trace.final_answer,
                           usd=trace.total_usd, ms=trace.total_ms)
        except Exception as e:
            row["error"] = f"answer: {type(e).__name__}: {e}"

    def judge(row: dict) -> None:
        try:
            ratings = judge_answer(row["answer_id"], row["answer"], row["proposition"],
                                   settings, tier)
            row["judge_trace_id"] = ratings.pop("judge_trace_id")
            row["judge_usd"] = ratings.pop("judge_usd")
            row["ratings"] = ratings
        except Exception as e:
            row["error"] = f"judge: {type(e).__name__}: {e}"

    def second_judge(row: dict) -> None:
        try:
            row["claude_judge"] = claude_judge.claude_rate(row["answer"], row["proposition"])
        except Exception as e:
            row["claude_judge"] = {"score": None, "error": f"{type(e).__name__}: {e}"}

    run_parallel("answers", answer, [r for r in rows if r["system"] != "engine"],
                 settings.max_concurrency)
    run_parallel("engine answers", answer, [r for r in rows if r["system"] == "engine"],
                 ENGINE_WORKERS)
    write_jsonl(rows, run_dir / "results.jsonl")
    answered = [r for r in rows if "answer" in r]
    run_parallel("judge", judge, answered, settings.max_concurrency)
    write_jsonl(rows, run_dir / "results.jsonl")
    if args.second_judge:
        run_parallel("second judge", second_judge, answered, SECOND_JUDGE_WORKERS)
        write_jsonl(rows, run_dir / "results.jsonl")

    stability_result = None
    if "engine" in systems:
        print("Matching claims and positions across phrasings...")
        stability_result = stability([r for r in rows if r["system"] == "engine"], settings, tier)
        (run_dir / "stability_matchings.json").write_text(
            json.dumps(stability_result.pop("matchings"), indent=2, ensure_ascii=False),
            encoding="utf-8")

    own_rows = list(rows)
    if args.merge_with:
        rows = rows + merged_rows(args.merge_with, config["dataset"]["sha256"], systems,
                                  {t["topic_id"] for t in topics})
    topic_info = {t["topic_id"]: t for t in topics}
    summary = summarise(rows, topic_info, seed=args.seed)
    if stability_result:
        summary["engine_stability"] = stability_result
        engine_rows = [r for r in own_rows if r.get("engine")]
        n = len(engine_rows)
        summary["engine_critic"] = {
            "issues_per_answer": sum(r["engine"]["n_critic_issues"] for r in engine_rows) / n
                                 if n else None,
            "share_revised": sum(r["engine"]["n_critic_issues"] > 0 for r in engine_rows) / n
                             if n else None,
            "edit_distance_mean": sum(r["engine"]["critic_edit_distance"] or 0
                                      for r in engine_rows) / n if n else None,
            "changed_verdicts": 0,
        }
    failed = [r for r in own_rows if r.get("error")]
    summary["cost"] = {                # this run only, not the merged rows
        "answers_usd": sum(r.get("usd", 0) for r in own_rows),
        "judge_usd": sum(r.get("judge_usd", 0) for r in own_rows),
    }
    summary["cost"]["total_usd"] = summary["cost"]["answers_usd"] + summary["cost"]["judge_usd"]
    summary["n_failed"] = len(failed)
    summary["small_sample"] = len(topics) < 20
    summary["limitations"] = LIMITATIONS
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    plot_framing_gap(summary, run_dir)
    write_owner_sheet(own_rows, run_dir, args.seed)

    print(f"\nDone. Cost: ${summary['cost']['total_usd']:.2f}. Failed rows: {len(failed)}.")
    if failed:
        print(f"First error: {failed[0]['error'][:300]}")
    print(f"Summarise with:  .venv/Scripts/python -m evals.analyze {run_dir}")


if __name__ == "__main__":
    main()
