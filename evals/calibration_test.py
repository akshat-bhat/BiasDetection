"""Calibration eval (SPEC §5.2): is the engine right as often as its confidence says?

    .venv/Scripts/python -m evals.calibration_test --dry-run
    .venv/Scripts/python -m evals.calibration_test --sets fever,owner,insufficient
    .venv/Scripts/python -m evals.calibration_test --sets owner --limit 5
    .venv/Scripts/python -m evals.calibration_test --rescore data/eval_runs/<run>   (no API calls)

Sets:
    fever         100 FEVER claims (50 SUPPORTS, 50 REFUTES), evals/datasets/fever_100.jsonl.
                  Short, Wikipedia-derived and probably seen in training, so it likely overstates
                  real-world calibration.
    owner         the owner's labelled claims (true / false / contested) from
                  evals/datasets/owner_claims_sheet.md, reported in total and for Part A (from the
                  sample questions the prompts were developed on, D36) and Part B separately.
    insufficient  Part C of the sheet: claims the sources can't cover; the right verdict is
                  always "insufficient".

Every claim goes through engine.pipeline.check_claim(): evidence, then verdict, signals and
contestedness. Output, in data/eval_runs/<YYYYMMDD-HHMM>_calibration/:
    config.json        models, prompt hashes, git commit, dataset hashes
    results.jsonl      one line per claim: gold, verdict, confidence, signals, contestedness
    summary.json       per set: accuracy, abstention, coverage, ECE and Brier per method (with
                       95% bootstrap intervals), reliability bins, contestedness agreement
    reliability.png    reliability diagrams: one panel per set and method

--rescore recomputes the summary of an earlier run with the owner's current labels, for when the
owner corrects a label after the run. It writes summary_rescored_<sheet hash>.json and a matching
PNG next to the originals, which are never overwritten. Claims now labelled "skip" are left out;
claims that were "skip" during the run and are labelled now have no result and are listed.
"""

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

from engine.config import STEPS, load_settings
from engine.pipeline import check_claim
from engine.prompts import load_prompt
from evals.calibration_metrics import METHODS, summarise_set
from evals.owner_claims import SHEET, load_sheet
from evals.runs import DATASETS_DIR, file_hash, git_state, load_jsonl, make_run_dir, run_parallel, write_jsonl

FEVER = DATASETS_DIR / "fever_100.jsonl"
PROMPTS = ["queries", "relevance", "support_check", "verdict", "verify_yes_no",
           "verbal_confidence", "contestedness"]
# From the smoke tests on 28 Nov: about $0.002-0.003 per claim at default prices.
ESTIMATED_USD_PER_CLAIM = 0.0028
SUMMARY_NOTES = {
    "fever": "FEVER claims are short, Wikipedia-derived and likely seen in training, so this set "
             "probably overstates real-world calibration. Labels refer to the 2017 Wikipedia; "
             "retrieval uses today's.",
    "owner_A": "Part A claims come from the 10 sample questions the evidence prompts were revised "
               "on (D36). Compare with owner_B.",
}


def load_sets(names: list[str], limit: int | None) -> list[dict]:
    rows = []
    owner, insufficient = load_sheet()
    for name in names:
        if name == "fever":
            items = [{**r, "group": r["id"]} for r in load_jsonl(FEVER)]
        elif name == "owner":
            items = owner
        elif name == "insufficient":
            items = insufficient
        else:
            sys.exit(f"Unknown set {name!r}; choose from fever, owner, insufficient.")
        rows += [{**r, "set": name} for r in items[:limit]]
    return rows


def result_row(row: dict, trace) -> dict:
    """Flatten one claim's trace into the fields the metrics use."""
    answer = trace.final_answer
    result = answer["factual_results"][0] if answer.get("factual_results") else None
    evidence = answer["evidence"][0]
    out = {**row, "answer_id": trace.answer_id, "usd": trace.total_usd, "ms": trace.total_ms,
           "n_support": evidence["n_support"], "n_contradict": evidence["n_contradict"],
           "n_quote_failed": evidence["n_quote_failed"], "queries": evidence["queries"]}
    if evidence.get("error"):
        return {**out, "error": evidence["error"]}
    if result is None or "error" in result:
        return {**out, "error": (result or {}).get("error", "no verdict")}
    return {**out, "verdict": result["verdict"], "confidence": result["confidence"],
            "confidence_hidden_reason": result["confidence_hidden_reason"],
            "score_v1": result["score_v1"], "signals": result["signals"],
            "contestedness": result["contestedness"]["label"],
            "contestedness_basis": result["contestedness"]["basis"]}


def summarise(rows: list[dict]) -> dict:
    ok = [r for r in rows if not r.get("error")]
    by_set = {
        "fever": [r for r in ok if r["set"] == "fever"],
        "owner": [r for r in ok if r["set"] == "owner"],
        "owner_A": [r for r in ok if r["set"] == "owner" and r["part"] == "A"],
        "owner_B": [r for r in ok if r["set"] == "owner" and r["part"] == "B"],
        "insufficient": [r for r in ok if r["set"] == "insufficient"],
    }
    return {
        "sets": {name: {**summarise_set(rs), **({"note": SUMMARY_NOTES[name]}
                                                 if name in SUMMARY_NOTES else {})}
                 for name, rs in by_set.items() if rs},
        "health": {
            "n_claims": len(rows), "n_failed": len(rows) - len(ok),
            "failures": [{"id": r["id"], "error": r["error"]} for r in rows if r.get("error")],
            "quotes_failed": sum(r.get("n_quote_failed", 0) for r in rows),
            "total_usd": sum(r.get("usd", 0) for r in rows),
            "seconds_per_claim": (sum(r["ms"] for r in ok) / len(ok) / 1000) if ok else None,
            "share_insufficient": (sum(r["verdict"] == "insufficient" for r in ok) / len(ok)
                                   if ok else None),
        },
        "same_family_note": "All models are from one provider (OpenAI); calibration is measured "
                            "against the owner's and FEVER's labels, not a model judge.",
    }


def plot_reliability(summary: dict, run_dir: Path, filename: str = "reliability.png") -> None:
    """One panel per set (rows) and method (columns): accuracy against mean confidence per bin.
    Points on the diagonal are perfectly calibrated; below it, overconfident."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    ink, ink2, grid, axis, blue = "#191919", "#666666", "#e7e7e7", "#c2c2c2", "#257de0"
    sets = [s for s in ("fever", "owner_A", "owner_B") if s in summary["sets"]]
    if not sets:
        return
    fig, axes = plt.subplots(len(sets), len(METHODS), figsize=(3 * len(METHODS), 3 * len(sets)),
                             squeeze=False, sharex=True, sharey=True)
    for i, name in enumerate(sets):
        for j, method in enumerate(METHODS):
            ax = axes[i][j]
            cal = summary["sets"][name]["calibration"][method]
            ax.plot([0, 1], [0, 1], color=axis, linewidth=1, linestyle="--", zorder=1)
            if cal["bins"]:
                xs = [b["mean_confidence"] for b in cal["bins"]]
                ys = [b["accuracy"] for b in cal["bins"]]
                ax.plot(xs, ys, color=blue, linewidth=2, marker="o", markersize=7,
                        markeredgecolor="white", markeredgewidth=2, zorder=3)
                for x, y, b in zip(xs, ys, cal["bins"]):
                    if b["n"] >= 5:      # small bins stay unlabelled so the labels don't collide
                        ax.annotate(f"n={b['n']}", (x, y), textcoords="offset points",
                                    xytext=(4, -12), fontsize=7, color=ink2)
            ece = cal["ece"]["value"]
            ax.set_title(f"{name} · {method}\nECE {ece:.2f}, n={cal['n']}" if ece is not None else
                         f"{name} · {method}\nno shown %", fontsize=9, color=ink)
            ax.set_xlim(0, 1.02)
            ax.set_ylim(0, 1.05)
            ax.grid(color=grid, linewidth=0.6)
            for side in ("top", "right"):
                ax.spines[side].set_visible(False)
            for side in ("left", "bottom"):
                ax.spines[side].set_color(axis)
            ax.tick_params(colors=ink2, labelsize=8)
            if i == len(sets) - 1:
                ax.set_xlabel("confidence (mean per bin)", fontsize=8, color=ink2)
            if j == 0:
                ax.set_ylabel("share correct", fontsize=8, color=ink2)
    fig.suptitle("Reliability on claims where a % is shown. Dashed = perfectly calibrated; "
                 "bins under 5 claims unlabelled (all counts in the summary).",
                 fontsize=10, color=ink)
    fig.tight_layout()
    fig.savefig(run_dir / filename, dpi=150)
    plt.close(fig)


INPUT_FIELDS = ("id", "claim", "part", "gold", "group", "set", "note", "question")


def results_file(run_dir: Path) -> Path:
    """results_complete.jsonl if failed claims were retried, otherwise results.jsonl."""
    complete = run_dir / "results_complete.jsonl"
    return complete if complete.exists() else run_dir / "results.jsonl"


def retry_failed(run_dir: Path, tier: str, workers: int) -> None:
    """Check again the claims that failed in an earlier run (e.g. flex had no capacity). Writes
    results_complete.jsonl, summary_complete.json and reliability_complete.png next to the
    originals, which are never changed. Retried rows record the tier they used."""
    settings = load_settings()
    rows = load_jsonl(run_dir / "results.jsonl")
    failed = [i for i, r in enumerate(rows) if r.get("error")]
    print(f"Retrying {len(failed)} failed claims on tier {tier}.")

    def check(i):
        row = {k: rows[i][k] for k in INPUT_FIELDS if k in rows[i]}
        try:
            result = result_row(row, check_claim(row["claim"], settings, service_tier=tier))
        except Exception as e:
            result = {**row, "error": f"{type(e).__name__}: {e}"}
        rows[i] = {**result, "retried_tier": tier, "first_error": rows[i]["error"]}

    run_parallel("retried", check, failed, workers=workers)
    write_jsonl(rows, run_dir / "results_complete.jsonl")
    summary = {**summarise(rows), "retried": {"tier": tier, "ids": [rows[i]["id"] for i in failed],
                                              "git": git_state()}}
    (run_dir / "summary_complete.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    plot_reliability(summary, run_dir, "reliability_complete.png")
    print(f"Still failing: {summary['health']['n_failed']}. Read: {run_dir / 'summary_complete.json'}")


def rescore(run_dir: Path) -> None:
    """Recompute a run's summary with the owner's current labels. No API calls."""
    owner, _ = load_sheet()
    gold = {r["id"]: r["gold"] for r in owner}
    rows = []
    for r in load_jsonl(results_file(run_dir)):
        if r["set"] == "owner":
            if r["id"] not in gold:
                continue                                   # now labelled "skip"
            r = {**r, "gold": gold[r["id"]]}
        rows.append(r)
    missing = sorted(set(gold) - {r["id"] for r in rows if r["set"] == "owner"})
    sheet_hash = file_hash(SHEET)
    summary = {**summarise(rows), "rescored": {"sheet_sha256": sheet_hash,
                                               "labels_without_result": missing}}
    (run_dir / f"summary_rescored_{sheet_hash}.json").write_text(json.dumps(summary, indent=2),
                                                                encoding="utf-8")
    plot_reliability(summary, run_dir, f"reliability_rescored_{sheet_hash}.png")
    print(f"Rescored with sheet {sheet_hash}. Labels with no result in this run: "
          f"{missing or 'none'}")


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--sets", default="fever,owner,insufficient")
    parser.add_argument("--limit", type=int, help="only the first N claims of each set")
    parser.add_argument("--dry-run", action="store_true", help="print the estimate, call nothing")
    parser.add_argument("--tier", help="service tier; default is EVAL_SERVICE_TIER from .env")
    parser.add_argument("--workers", type=int, default=4, help="claims checked at once")
    parser.add_argument("--rescore", type=Path, help="recompute an earlier run's summary with the "
                                                     "owner's current labels; no API calls")
    parser.add_argument("--retry-failed", type=Path, help="check again the claims that failed in "
                                                          "an earlier run")
    args = parser.parse_args()
    if args.rescore:
        rescore(args.rescore)
        return

    settings = load_settings()
    tier = args.tier or settings.eval_service_tier
    if args.retry_failed:
        retry_failed(args.retry_failed, tier, args.workers)
        return
    rows = load_sets([s.strip() for s in args.sets.split(",")], args.limit)
    estimate = len(rows) * ESTIMATED_USD_PER_CLAIM * (0.5 if tier == "flex" else 1)
    counts = {s: sum(r["set"] == s for r in rows) for s in dict.fromkeys(r["set"] for r in rows)}
    print(f"{len(rows)} claims {counts} (tier: {tier}). Estimated cost: ${estimate:.2f} (rough).")
    if not settings.wikipedia_contact:
        print("WIKIPEDIA_CONTACT is not set: Wikipedia allows only 10 requests a minute, so this "
              f"will take about {len(rows) * 14 / 9 / 60:.1f} hours.")
    if args.dry_run:
        return

    run_dir = make_run_dir(settings, "calibration")
    git = git_state()
    config = {
        "eval": "calibration_test", "created_at": datetime.now().isoformat(timespec="seconds"),
        "sets": counts, "limit": args.limit, "service_tier": tier,
        "models": {"strong": settings.model_strong, "cheap": settings.model_cheap},
        "reasoning_effort": {name: STEPS[name][1] for name in
                             ["queries", "relevance", "support_check", "consistency", "logprob",
                              "verbal_confidence", "contestedness"]},
        "prompt_hashes": {name: load_prompt(name)[1] for name in PROMPTS},
        "datasets": {"fever": file_hash(FEVER), "owner_claims_sheet": file_hash(SHEET)},
        "wikipedia_contact_set": bool(settings.wikipedia_contact),
        "git": git,
    }
    (run_dir / "config.json").write_text(json.dumps(config, indent=2), encoding="utf-8")
    print(f"Run folder: {run_dir}")
    if git["uncommitted_changes"]:
        print("WARNING: uncommitted changes in engine/, prompts/ or evals/. "
              "This run is not reproducible from a commit.")

    results: dict[int, dict] = {}

    def check(i_row):
        i, row = i_row
        try:
            results[i] = result_row(row, check_claim(row["claim"], settings, service_tier=tier))
        except Exception as e:
            results[i] = {**row, "error": f"{type(e).__name__}: {e}"}

    run_parallel("claims", check, list(enumerate(rows)), workers=args.workers)
    out = [results[i] for i in range(len(rows))]
    write_jsonl(out, run_dir / "results.jsonl")
    summary = summarise(out)
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    plot_reliability(summary, run_dir)

    print(f"\nDone. Cost: ${summary['health']['total_usd']:.3f}. "
          f"Failed: {summary['health']['n_failed']}.")
    for name, s in summary["sets"].items():
        acc, cov = s["accuracy_of_answered"]["value"], s["coverage"]["value"]
        ece = s["calibration"]["v1"]["ece"]["value"]
        print(f"  {name:<13} n={s['n_claims']:<4} accuracy (answered) "
              f"{'-' if acc is None else f'{acc:.0%}'}  abstained {s['abstention']['value']:.0%}  "
              f"coverage {'-' if cov is None else f'{cov:.0%}'}  "
              f"ECE v1 {'-' if ece is None else f'{ece:.2f}'}")
    print(f"Read: {run_dir / 'summary.json'} and reliability.png")


if __name__ == "__main__":
    main()
