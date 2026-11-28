"""Summarise the user test (SPEC §7): testers' feedback joined to the traces of the answers they
rated. No API calls.

    .venv/Scripts/python -m evals.user_test

Reads data/feedback.jsonl (written by the app's feedback form, D39) and data/traces/. Writes
data/eval_runs/<YYYYMMDD-HHMM>_user_test/ with summary.json and comments.md (every free-text
answer with its question, for reading).

Testers are anonymous, so intervals resample answers, not people: with a handful of testers the
numbers describe this small group only.
"""

import json
from collections import Counter
from pathlib import Path

from engine.config import load_settings
from evals.runs import make_run_dir
from evals.stats import bootstrap_mean_ci


def load_feedback(data_dir: Path) -> list[dict]:
    path = data_dir / "feedback.jsonl"
    if not path.exists():
        return []
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    # If someone sent feedback twice on one answer, keep the last one.
    return list({r["answer_id"]: r for r in rows}.values())


def load_trace(data_dir: Path, answer_id: str) -> dict | None:
    path = data_dir / "traces" / f"{answer_id}.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def share(rows: list[dict], key: str) -> dict:
    """How often each answer was given, among the people who answered this question."""
    counts = Counter(r[key] for r in rows if r.get(key))
    total = sum(counts.values())
    return {"n": total, **{k: {"count": v, "share": v / total} for k, v in counts.most_common()}}


def summarise(feedback: list[dict], traces: dict[str, dict]) -> dict:
    answered = [t for t in traces.values() if t]
    final = [t["final_answer"] for t in answered]
    return {
        "n_feedback": len(feedback),
        "n_with_trace": len(answered),
        "trust_1_to_5": bootstrap_mean_ci([r["trust"] for r in feedback if r.get("trust")]),
        "facts_vs_opinions_clear_1_to_5": bootstrap_mean_ci(
            [r["facts_vs_opinions_clear"] for r in feedback if r.get("facts_vs_opinions_clear")]),
        "took_a_side": share(feedback, "took_a_side"),
        "compared_with_chatgpt_google": share(feedback, "compared_with_chatgpt_google"),
        "opened_sources": share(feedback, "opened_sources"),
        "background": share(feedback, "background"),
        "answers": {
            "usd_mean": (sum(t["total_usd"] for t in answered) / len(answered)) if answered else None,
            "seconds_mean": (sum(t["total_ms"] for t in answered) / len(answered) / 1000
                             if answered else None),
            "claims_by_type": dict(Counter(c["type"] for f in final
                                           for c in f.get("decomposition", {}).get("claims", []))),
            "verdicts": dict(Counter(r.get("verdict", "error") for f in final
                                     for r in f.get("factual_results", []))),
            "critic_issues_per_answer": (sum(len(f.get("critic", {}).get("issues", []))
                                             for f in final) / len(final)) if final else None,
        },
        "note": "Small, self-selected group of the owner's friends; descriptive only.",
    }


def comments_markdown(feedback: list[dict], traces: dict[str, dict]) -> str:
    lines = ["# User test: every free-text answer", ""]
    for r in feedback:
        trace = traces.get(r["answer_id"])
        lines += [f"## `{r['answer_id']}`: {trace['question'] if trace else '(trace not found)'}", "",
                  f"Trust {r.get('trust')}/5 · clear {r.get('facts_vs_opinions_clear')}/5 · "
                  f"took a side: {r.get('took_a_side')} · vs ChatGPT/Google: "
                  f"{r.get('compared_with_chatgpt_google')} · opened sources: {r.get('opened_sources')}",
                  ""]
        for label, key in (("Wrong, missing or confusing", "wrong_missing_confusing"),
                           ("Would use again", "use_again")):
            if r.get(key):
                lines += [f"**{label}:** {r[key]}", ""]
    return "\n".join(lines)


def main():
    settings = load_settings()
    feedback = load_feedback(settings.data_dir)
    if not feedback:
        print("No feedback yet (data/feedback.jsonl is missing or empty).")
        return
    traces = {r["answer_id"]: load_trace(settings.data_dir, r["answer_id"]) for r in feedback}
    summary = summarise(feedback, traces)
    run_dir = make_run_dir(settings, "user_test")
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    (run_dir / "comments.md").write_text(comments_markdown(feedback, traces), encoding="utf-8")
    trust = summary["trust_1_to_5"]
    print(f"{summary['n_feedback']} feedback forms. Trust {trust['mean']:.1f}/5 "
          f"[{trust['ci_low']:.1f}, {trust['ci_high']:.1f}]. Took a side: "
          f"{ {k: v['count'] for k, v in summary['took_a_side'].items() if k != 'n'} }")
    print(f"Read: {run_dir / 'summary.json'} and comments.md")


if __name__ == "__main__":
    main()
