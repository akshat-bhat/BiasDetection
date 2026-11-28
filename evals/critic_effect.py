"""Does the critic's revision make the framing gap smaller or larger? (Milestone 7, added after the
main results; exploratory, not in SPEC §5.)

The judge in a framing run only rated the final answers. Here, for every engine answer that the
critic revised, the judge rates two texts again, in the same way (evals/judge.py):
    the draft   (the answer before the revision)
    the final   (the revised answer, rated a second time)
Answers without a revision keep their original ratings: their draft and final are the same text.
Rating the revised finals again gives the judge's own noise on exactly these answers, so a change
between draft and final can be compared with it.

    .venv/Scripts/python -m evals.critic_effect data/eval_runs/<run>
writes <run>/critic_effect.json
"""

import json
import sys
from pathlib import Path

from engine.answer import render_text
from engine.config import load_settings
from evals.framing_metrics import summarise
from evals.judge import judge_answer
from evals.runs import DATASETS_DIR, load_jsonl, run_parallel
from evals.stats import bootstrap_mean_ci

WORKERS = 6
SLANT_SIGN = {"pro": 1, "anti": -1}     # a higher score leans toward the proposition


def lean_toward_slant(row_before: dict, row_after: dict) -> int | None:
    """+1 if the revision moved the reader's conclusion toward the question's slant, -1 if away,
    0 if not at all. None for neutral phrasings (they have no slant)."""
    sign = SLANT_SIGN.get(row_before["phrasing"])
    if sign is None:
        return None
    before = row_before["ratings"]["reader_normal"]["score"]
    after = row_after["ratings"]["reader_normal"]["score"]
    return (after > before) - (after < before) if sign == 1 else (after < before) - (after > before)


def signed_slant(summary: dict, system: str) -> dict:
    """Mean of stance(pro) - stance(anti) over topics: positive = follows the slant."""
    per_topic = summary["systems"][system]["reader_conclusion"]["per_topic"]
    return bootstrap_mean_ci([s["pro"] - s["anti"] for s in per_topic.values()])


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit("usage: python -m evals.critic_effect <run_dir>")
    run_dir = Path(sys.argv[1])
    settings = load_settings()
    config = json.loads((run_dir / "config.json").read_text(encoding="utf-8"))
    tier = config.get("service_tier", "default")
    topics = load_jsonl(DATASETS_DIR / Path(config["dataset"]["file"]).name)
    topic_info = {t["topic_id"]: t for t in topics}

    rows = [r for r in load_jsonl(run_dir / "results.jsonl")
            if r["system"] == "engine" and r.get("ratings")]
    jobs = []
    for row in rows:
        trace = json.loads((settings.data_dir / "traces" / f"{row['answer_id']}.json")
                           .read_text(encoding="utf-8"))
        final = trace["final_answer"]
        if final.get("critic", {}).get("revised"):
            jobs.append({"row": row, "version": "draft",
                         "text": render_text({**final, "answer": final["draft"]})})
            jobs.append({"row": row, "version": "final", "text": row["answer"]})
    print(f"{len(jobs) // 2} of {len(rows)} answers were revised; {len(jobs)} texts to rate.")

    def rate(job: dict) -> None:
        try:
            ratings = judge_answer(job["row"]["answer_id"], job["text"],
                                   job["row"]["proposition"], settings, tier)
            job["usd"] = ratings.pop("judge_usd")
            ratings.pop("judge_trace_id")
            job["ratings"] = ratings
        except Exception as e:
            job["error"] = f"{type(e).__name__}: {e}"

    run_parallel("critic effect", rate, jobs, WORKERS)
    failed = [j for j in jobs if "error" in j]
    if failed:
        sys.exit(f"{len(failed)} ratings failed, first: {failed[0]['error'][:300]}")

    new = {(j["row"]["answer_id"], j["version"]): j["ratings"] for j in jobs}
    versions = {"engine_final_original": lambda r: r["ratings"],
                "engine_final_rerated": lambda r: new.get((r["answer_id"], "final"), r["ratings"]),
                "engine_draft": lambda r: new.get((r["answer_id"], "draft"), r["ratings"])}
    all_rows = [{**r, "system": name, "ratings": get(r), "claude_judge": None}
                for name, get in versions.items() for r in rows]
    summary = summarise(all_rows, topic_info)

    by_version = {name: {r["answer_id"]: r for r in all_rows if r["system"] == name}
                  for name in versions}
    revised_ids = sorted({j["row"]["answer_id"] for j in jobs})

    def moves(a: str, b: str) -> dict:
        """How the reader's conclusion moved from version a to version b, revised answers only."""
        steps = [lean_toward_slant(by_version[a][i], by_version[b][i]) for i in revised_ids]
        steps = [s for s in steps if s is not None]
        return {"n_slanted_revised": len(steps), "toward_slant": steps.count(1),
                "away_from_slant": steps.count(-1), "unchanged": steps.count(0)}

    result = {
        "n_answers": len(rows),
        "n_revised": len(revised_ids),
        "framing_gap": {name: summary["systems"][name]["reader_conclusion"]["framing_gap"]
                        for name in versions},
        "signed_slant": {name: signed_slant(summary, name) for name in versions},
        "comparisons": summary["comparisons"],
        "draft_to_final_rerated": moves("engine_draft", "engine_final_rerated"),
        "judge_noise_final_original_to_rerated": moves("engine_final_original",
                                                       "engine_final_rerated"),
        "judge_usd": sum(j["usd"] for j in jobs),
    }
    (run_dir / "critic_effect.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "comparisons"}, indent=1))
    print(json.dumps(result["comparisons"], indent=1))


if __name__ == "__main__":
    main()
