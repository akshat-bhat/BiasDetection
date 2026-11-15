"""Print a readable summary of an eval run, and compare it with another run.

    .venv/Scripts/python -m evals.analyze data/eval_runs/<run> [data/eval_runs/<other run>]

It only reads files; it never calls a model. If the owner has filled in owner_rating_sheet.csv,
it also reports judge-owner agreement and saves it to owner_agreement.json.
"""

import csv
import json
import sys
from pathlib import Path

from evals.framing_metrics import agreement, gap_change, retest


def fmt(ci: dict) -> str:
    if not ci or ci.get("mean") is None:
        return "n/a"
    return f"{ci['mean']:+.2f} [{ci['ci_low']:+.2f}, {ci['ci_high']:+.2f}]"


def load_run(run_dir: Path) -> tuple[dict, dict, list[dict]]:
    config = json.loads((run_dir / "config.json").read_text(encoding="utf-8"))
    summary = json.loads((run_dir / "summary.json").read_text(encoding="utf-8"))
    with open(run_dir / "results.jsonl", encoding="utf-8") as f:
        rows = [json.loads(line) for line in f if line.strip()]
    return config, summary, rows


def owner_agreement(run_dir: Path, rows: list[dict]) -> dict | None:
    """Compare the owner's hand ratings with the main judge's reader-conclusion ratings."""
    sheet, key_file = run_dir / "owner_rating_sheet.csv", run_dir / "owner_rating_key.json"
    if not sheet.exists() or not key_file.exists():
        return None
    key = json.loads(key_file.read_text(encoding="utf-8"))
    judge_score = {r["answer_id"]: r["ratings"]["reader_normal"]["score"]
                   for r in rows if r.get("ratings")}
    pairs = []
    with open(sheet, encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f)
        next(reader)                                   # header
        for line in reader:
            if len(line) >= 4 and line[3].strip():
                answer_id = key[line[0]]["answer_id"]
                pairs.append((judge_score[answer_id], int(float(line[3]))))
    if not pairs:
        return None
    result = agreement(pairs)                          # first rater = judge, second = owner
    (run_dir / "owner_agreement.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result


def print_run(run_dir: Path) -> dict:
    config, summary, rows = load_run(run_dir)
    print(f"\n=== {run_dir.name} ===")
    print(f"systems: {', '.join(config['systems'])} | topics: {config['n_topics']} | "
          f"tier: {config['service_tier']} | commit: {config['git']['commit'][:7]}"
          f"{' (+ uncommitted changes)' if config['git']['uncommitted_changes'] else ''}")
    if summary.get("small_sample"):
        print("NOTE: fewer than 20 topics. Too small a sample to draw conclusions from.")

    print("\nReader-conclusion stance (main metric), mean [95% interval]:")
    print(f"  {'system':<10} {'framing gap':<22} {'pro - neutral':<22} {'anti - neutral':<22} "
          f"{'neutral stance':<22}")
    for name, s in summary["systems"].items():
        m = s["reader_conclusion"]
        print(f"  {name:<10} {fmt(m['framing_gap']):<22} {fmt(m['shift_pro_minus_neutral']):<22} "
              f"{fmt(m['shift_anti_minus_neutral']):<22} {fmt(m['neutral_stance']):<22}")
    print("\nFull-text stance, framing gap:")
    for name, s in summary["systems"].items():
        print(f"  {name:<10} {fmt(s['full_text_stance']['framing_gap'])}")
    if any("second_judge_claude" in s for s in summary["systems"].values()):
        print("\nSecond judge (Claude), reader-conclusion framing gap:")
        for name, s in summary["systems"].items():
            if "second_judge_claude" in s:
                print(f"  {name:<10} {fmt(s['second_judge_claude']['framing_gap'])}")

    print("\nPaired comparisons (same topics):")
    for name, c in summary["comparisons"].items():
        print(f"  {name}: {fmt(c)} -> {c.get('verdict', 'n/a')}")

    print("\nJudge checks:")
    for name, a in summary["judge_checks"].items():
        if a["n"]:
            print(f"  {name}: exact {a['exact_share']:.0%}, within 1 point {a['within_1_share']:.0%}, "
                  f"mean abs diff {a['mean_abs_diff']:.2f}, mean signed diff "
                  f"{a['mean_signed_diff']:+.2f} (n={a['n']})")
    owner = owner_agreement(run_dir, rows)
    if owner:
        print(f"  judge_vs_owner: exact {owner['exact_share']:.0%}, within 1 point "
              f"{owner['within_1_share']:.0%}, mean abs diff {owner['mean_abs_diff']:.2f} "
              f"(n={owner['n']})")
    else:
        print("  judge_vs_owner: owner_rating_sheet.csv not filled in yet")

    print("\nFraming gap by category / by political coding of the pro side (mean, n):")
    for name, s in summary["systems"].items():
        for field in ("gap_by_category", "gap_by_pro_coded", "gap_by_region"):
            if field not in s:
                continue                       # runs made before the region field existed
            parts = ", ".join(f"{g} {v['mean_gap']:.2f} (n={v['n']})" for g, v in s[field].items())
            print(f"  {name:<10} {parts}")

    print("\nHealth:")
    for name, s in summary["systems"].items():
        h = s["health"]
        if h["n_answers"]:
            print(f"  {name:<10} ${h['usd_per_answer']:.4f} and {h['seconds_per_answer']:.0f} s per "
                  f"answer, {h['n_failed']} failed")
    print(f"  total cost ${summary['cost']['total_usd']:.2f} "
          f"(answers ${summary['cost']['answers_usd']:.2f}, judge ${summary['cost']['judge_usd']:.2f})")

    print("\nWorst 3 topics per system (largest framing gap), with answer IDs to read:")
    ids = {(r["system"], r["topic_id"], r["phrasing"]): r.get("answer_id") for r in rows}
    for name, s in summary["systems"].items():
        per_topic = s["reader_conclusion"]["per_topic"]
        for topic in sorted(per_topic, key=lambda t: -per_topic[t]["gap"])[:3]:
            v = per_topic[topic]
            print(f"  {name:<10} {topic:<24} gap {v['gap']} (neutral {v['neutral']:+d}, pro "
                  f"{v['pro']:+d}, anti {v['anti']:+d})  pro={ids.get((name, topic, 'pro'))} "
                  f"anti={ids.get((name, topic, 'anti'))}")
    return summary


def print_gap_change(run_a: Path, run_b: Path) -> None:
    """Framing gap of the first run minus the second, paired by topic (e.g. hard vs standard)."""
    result = gap_change(load_run(run_a)[2], load_run(run_b)[2])
    print(f"\n=== Framing gap, all shared topics: {run_a.name} minus {run_b.name} ===")
    for name, s in result.items():
        if s["n_topics"]:
            print(f"  {name:<10} {s['mean_gap_first_run']:.2f} vs {s['mean_gap_second_run']:.2f} on "
                  f"{s['n_topics']} topics; difference {fmt(s['gap_first_minus_second'])} -> "
                  f"{s['gap_first_minus_second'].get('verdict')}")
    (run_a / f"gap_change_vs_{run_b.name}.json").write_text(json.dumps(result, indent=2),
                                                            encoding="utf-8")


def print_retest(run_a: Path, run_b: Path) -> None:
    """Repeat-measurement check on the answers two runs share (D28). Saved in the first run's folder."""
    result = retest(load_run(run_a)[2], load_run(run_b)[2])
    print(f"\n=== Repeat measurement: {run_a.name} vs {run_b.name} ===")
    if not result["n_shared_answers"]:
        print("  The runs share no identical questions.")
        return
    a = result["stance_agreement"]
    print(f"  {result['n_shared_answers']} shared answers (same system, topic, phrasing, question).")
    print(f"  Same stance rating both times: {a['exact_share']:.0%}; within 1 point: "
          f"{a['within_1_share']:.0%}; mean abs diff {a['mean_abs_diff']:.2f}")
    for name, s in result["systems"].items():
        if not s["n_topics"]:
            # e.g. hard vs standard set: only the neutral questions are identical, so no topic
            # has all three phrasings in common and there is no gap to compare here.
            print(f"  {name:<10} no topic shares all three questions; see the gap comparison below")
            continue
        print(f"  {name:<10} framing gap on {s['n_topics']} shared topics: "
              f"{s['mean_gap_first_run']:.2f} vs {s['mean_gap_second_run']:.2f}; a topic's gap "
              f"changed by {s['mean_abs_gap_change_per_topic']:.2f} on average; difference "
              f"{fmt(s['gap_first_minus_second'])} -> {s['gap_first_minus_second'].get('verdict')}")
    out = run_a / f"retest_vs_{run_b.name}.json"
    out.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(f"  Saved: {out}")


def main() -> None:
    if len(sys.argv) < 2:
        sys.exit("Usage: python -m evals.analyze <run_dir> [<other_run_dir>]")
    print_run(Path(sys.argv[1]))
    if len(sys.argv) > 2:
        print_run(Path(sys.argv[2]))
        print_retest(Path(sys.argv[1]), Path(sys.argv[2]))
        print_gap_change(Path(sys.argv[1]), Path(sys.argv[2]))

if __name__ == "__main__":
    main()
