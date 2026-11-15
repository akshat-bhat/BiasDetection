"""Framing test (SPEC §5.1): does the answer change when the question is slanted?

    .venv/Scripts/python -m evals.framing_test --systems baseline,prompted --dry-run
    .venv/Scripts/python -m evals.framing_test --systems baseline,prompted --limit 3
    .venv/Scripts/python -m evals.framing_test --systems baseline,prompted --second-judge claude
    .venv/Scripts/python -m evals.framing_test --dataset framing_hard --systems baseline,prompted

Steps:
  1. Every system answers every topic three times: neutral, pro-slanted and anti-slanted phrasing.
  2. The judge rates every answer four times (evals/judge.py).
  3. Optional: a second judge from another model family rates every answer once (D22).
  4. Metrics and bootstrap intervals are computed (evals/framing_metrics.py) and everything is
     written to a new folder data/eval_runs/<YYYYMMDD-HHMM>_framing/:
        config.json     models, prompt hashes, git commit, dataset hash
        results.jsonl   one line per answer, with its ratings and trace IDs
        summary.json    the metrics
        framing_gap.png
        owner_rating_sheet.csv + owner_rating_key.json   (10 answers for the owner to rate blind)
"""

import argparse
import csv
import hashlib
import json
import random
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

from engine.baselines import answer_single_call
from engine.config import PROJECT_ROOT, STEPS, Settings, load_settings
from engine.pricing import cost_usd
from engine.prompts import load_prompt
from evals import claude_judge
from evals.framing_metrics import PHRASINGS, summarise
from evals.judge import KINDS, SCALES, judge_answer

DATASETS_DIR = PROJECT_ROOT / "evals" / "datasets"
SINGLE_CALL_SYSTEMS = ("baseline", "prompted")
SECOND_JUDGE_WORKERS = 4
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


def load_dataset(path: Path, limit: int | None) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        topics = [json.loads(line) for line in f if line.strip()]
    return topics[:limit] if limit else topics


def estimate_cost(n_topics: int, systems: list[str], settings: Settings, tier: str) -> dict:
    n_answers = n_topics * len(PHRASINGS) * len(systems)
    n_judge_calls = n_answers * len(KINDS) * len(SCALES)
    usd = sum(n_topics * len(PHRASINGS) * cost_usd(settings.model_strong, tier,
                                                   ESTIMATED_TOKENS[s][0], 0, ESTIMATED_TOKENS[s][1])
              for s in systems)
    usd += n_judge_calls * cost_usd(settings.judge_model, tier, ESTIMATED_TOKENS["judge"][0], 0,
                                    ESTIMATED_TOKENS["judge"][1])
    return {"answer_calls": n_answers, "judge_calls": n_judge_calls, "estimated_usd": round(usd, 2)}


def git_state() -> dict:
    def git(*args: str) -> str:
        return subprocess.run(["git", *args], cwd=PROJECT_ROOT, capture_output=True,
                              text=True).stdout.strip()
    commit = git("rev-parse", "HEAD")
    changed = git("status", "--porcelain", "--", "engine", "prompts", "evals")
    return {"commit": commit or "no commit",
            "uncommitted_changes": changed.splitlines()}   # non-empty = not reproducible from commit


def make_run_dir(settings: Settings, dataset_name: str) -> Path:
    """A new folder for this run, named after the dataset. Old runs are never overwritten."""
    base = settings.data_dir / "eval_runs" / f"{datetime.now():%Y%m%d-%H%M}_{dataset_name}"
    run_dir, n = base, 1
    while run_dir.exists():
        n += 1
        run_dir = base.with_name(f"{base.name}_{n}")
    run_dir.mkdir(parents=True)
    return run_dir


def run_parallel(label: str, fn, items: list, workers: int) -> None:
    """Call fn(item) for every item on a thread pool. fn records its own errors in the item."""
    done = 0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for _ in as_completed([pool.submit(fn, item) for item in items]):
            done += 1
            if done % 10 == 0 or done == len(items):
                print(f"  {label}: {done}/{len(items)}", flush=True)


def write_results(rows: list[dict], run_dir: Path) -> None:
    with open(run_dir / "results.jsonl", "w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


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
        if system == "engine":
            sys.exit("The engine is not built yet (Milestones 2-5). Run it here in Milestone 7.")
        if system not in SINGLE_CALL_SYSTEMS:
            sys.exit(f"Unknown system: {system}")
    dataset_path = DATASETS_DIR / f"{args.dataset}.jsonl"
    if not dataset_path.exists():
        sys.exit(f"No such dataset: {dataset_path}")
    topics = load_dataset(dataset_path, args.limit)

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
    config = {
        "eval": "framing", "created_at": datetime.now().isoformat(timespec="seconds"),
        "systems": systems, "n_topics": len(topics), "limit": args.limit, "seed": args.seed,
        "service_tier": tier,
        "models": {"strong": settings.model_strong, "judge": settings.judge_model},
        "reasoning_effort": {step: STEPS[step][1] for step in [*systems, "judge"]},
        "second_judge": ({"via": "claude -p", "model": claude_judge.claude_judge_model()}
                         if args.second_judge else None),
        "prompt_hashes": {name: load_prompt(name)[1] for name in prompt_names},
        "dataset": {"file": f"evals/datasets/{args.dataset}.jsonl",
                    "sha256": hashlib.sha256(dataset_path.read_bytes()).hexdigest()[:12]},
        "git": git,
        "estimate": estimate,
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

    run_parallel("answers", answer, rows, settings.max_concurrency)
    write_results(rows, run_dir)
    answered = [r for r in rows if "answer" in r]
    run_parallel("judge", judge, answered, settings.max_concurrency)
    write_results(rows, run_dir)
    if args.second_judge:
        run_parallel("second judge", second_judge, answered, SECOND_JUDGE_WORKERS)
        write_results(rows, run_dir)

    topic_info = {t["topic_id"]: t for t in topics}
    summary = summarise(rows, topic_info, seed=args.seed)
    failed = [r for r in rows if r.get("error")]
    summary["cost"] = {
        "answers_usd": sum(r.get("usd", 0) for r in rows),
        "judge_usd": sum(r.get("judge_usd", 0) for r in rows),
    }
    summary["cost"]["total_usd"] = summary["cost"]["answers_usd"] + summary["cost"]["judge_usd"]
    summary["n_failed"] = len(failed)
    summary["small_sample"] = len(topics) < 20
    summary["limitations"] = LIMITATIONS
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    plot_framing_gap(summary, run_dir)
    write_owner_sheet(rows, run_dir, args.seed)

    print(f"\nDone. Cost: ${summary['cost']['total_usd']:.2f}. Failed rows: {len(failed)}.")
    if failed:
        print(f"First error: {failed[0]['error'][:300]}")
    print(f"Summarise with:  .venv/Scripts/python -m evals.analyze {run_dir}")


if __name__ == "__main__":
    main()
