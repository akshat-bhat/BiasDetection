"""Owner spot checks for Milestone 7 (SPEC §10, owner tasks): quotes, contestedness, claim matching.

    make:   .venv/Scripts/python -m evals.spot_checks make <run_dir>
            writes <run_dir>/spot_check_sheet.md (for the owner) and spot_check_key.json (hidden)
    score:  .venv/Scripts/python -m evals.spot_checks score <run_dir>
            reads the filled sheet, writes spot_check_results.json and prints the agreement

The sheet is blind where it can be: for quotes and contestedness the owner gives their own label
without seeing the engine's, and the key is compared afterwards. Claim matching can't be blind
(the owner judges the engine's grouping), so it measures precision only: whether claims put in one
group really say the same thing, not whether claims that should have been grouped were missed.
"""

import json
import random
import re
import sys
from collections import Counter
from pathlib import Path

from engine.config import load_settings

N_QUOTES = 20
N_CONTESTEDNESS = 15
N_MATCHINGS = 5
SHEET = "spot_check_sheet.md"
KEY = "spot_check_key.json"

# What the owner writes -> the engine's label it corresponds to
QUOTE_ANSWERS = {"supports": "supports", "contradicts": "contradicts", "neither": "irrelevant"}
CONTEST_ANSWERS = {"consensus": "broad_consensus", "experts": "contested_experts",
                   "public": "contested_public"}
MATCH_ANSWERS = {"yes": True, "no": False}

_ITEM = re.compile(r"^\*\*([QKM]\d\d)\.\*\*")
_ANSWER = re.compile(r"^Answer:\s*(.*)$")
_NOTE = re.compile(r"^Note:\s*(.*)$")


def engine_rows(run_dir: Path, traces_dir: Path) -> list[dict]:
    """The engine rows of a run, with "answer" replaced by the full answer from the trace (the
    results file only keeps the answer as the text the judge read)."""
    rows = [json.loads(line) for line in (run_dir / "results.jsonl").read_text(
        encoding="utf-8").splitlines() if line.strip()]
    out = []
    for row in rows:
        trace_file = traces_dir / f"{row.get('answer_id')}.json"
        if row["system"] == "engine" and trace_file.exists():
            answer = json.loads(trace_file.read_text(encoding="utf-8"))["final_answer"]
            if isinstance(answer, dict) and "decomposition" in answer:
                out.append({**row, "answer": answer})
    return out


def quote_items(rows: list[dict]) -> list[dict]:
    """Every verified quote the engine labelled supports or contradicts."""
    items = []
    for row in rows:
        answer = row["answer"]
        claims = {c["id"]: c["text"] for c in answer["decomposition"]["claims"]}
        for ev in answer.get("evidence") or []:
            passages = {p["id"]: p for p in ev.get("passages", [])}
            for label in ev.get("labels", []):
                if label["label"] in ("supports", "contradicts") and label["quote_verified"]:
                    p = passages.get(label["passage_id"], {})
                    items.append({"answer_id": row["answer_id"], "claim_id": label["claim_id"],
                                  "claim": claims.get(label["claim_id"], ""),
                                  "quote": label["quote"], "title": p.get("title", ""),
                                  "url": p.get("url", ""), "engine": label["label"]})
    return items


def contestedness_items(rows: list[dict]) -> list[dict]:
    """Every factual claim with a contestedness label, one per distinct claim text."""
    items, seen = [], set()
    for row in rows:
        answer = row["answer"]
        claims = {c["id"]: c["text"] for c in answer["decomposition"]["claims"]}
        for result in answer.get("factual_results") or []:
            text = claims.get(result["claim_id"], "")
            if "contestedness" in result and text and text not in seen:
                seen.add(text)
                items.append({"answer_id": row["answer_id"], "claim_id": result["claim_id"],
                              "claim": text, "engine": result["contestedness"]["label"],
                              "basis": result["contestedness"]["basis"]})
    return items


def matching_items(matchings: dict) -> list[dict]:
    """Claim groups with members from at least two phrasings (one-member groups say nothing)."""
    items = []
    for topic, kinds in sorted(matchings.items()):
        for group in kinds["claims"]["groups"]:
            if len({member[0] for member in group}) >= 2:      # N1, P3, A2 ... first letter
                items.append({"topic": topic, "members": group})
    return items


def stratified(items: list[dict], key: str, n: int, rng: random.Random) -> list[dict]:
    """About n items, spread evenly over the values of `key`, topped up at random."""
    by_value: dict[str, list[dict]] = {}
    for item in items:
        by_value.setdefault(item[key], []).append(item)
    for group in by_value.values():
        rng.shuffle(group)
    picked, per_value = [], max(1, n // max(1, len(by_value)))
    for value in sorted(by_value):
        picked += by_value[value][:per_value]
    rest = [i for i in items if i not in picked]
    rng.shuffle(rest)
    picked += rest[:max(0, n - len(picked))]
    rng.shuffle(picked)
    return picked[:n]


def make(run_dir: Path, traces_dir: Path, seed: int = 0) -> Path:
    rng = random.Random(seed)
    rows = engine_rows(run_dir, traces_dir)
    quotes = stratified(quote_items(rows), "engine", N_QUOTES, rng)
    contest = stratified(contestedness_items(rows), "engine", N_CONTESTEDNESS, rng)
    matchings_file = run_dir / "stability_matchings.json"
    groups = matching_items(json.loads(matchings_file.read_text(encoding="utf-8"))) \
        if matchings_file.exists() else []
    rng.shuffle(groups)
    groups = groups[:N_MATCHINGS]

    key, lines = {}, [
        "# Spot checks: quotes, expert agreement, claim matching (Milestone 7)", "",
        "Three short checks of things the engine decides on its own. After each **Answer:**, write",
        "one of the words given for that part. **Note:** is optional. Skip any item you're unsure",
        "about by leaving the answer empty. Don't ask an AI; the point is a human check.", "",
        "The engine's own answers are hidden in Parts A and B, so you aren't nudged.", "",
        "---", "",
        "## Part A: does the quote support the claim? (20)", "",
        "Write `supports`, `contradicts` or `neither`. Judge only what the quote itself says, not",
        "what you know about the topic. `neither` = on a different point, or too vague to tell.", ""]
    for n, item in enumerate(quotes, 1):
        item_id = f"Q{n:02d}"
        key[item_id] = item
        lines += [f"**{item_id}.** Claim: {item['claim']}", "",
                  f"> \"{item['quote']}\"", f"> — [{item['title']}]({item['url']})", "",
                  "Answer:", "Note:", ""]
    lines += ["---", "", "## Part B: do experts agree? (15)", "",
              "Write `consensus` (researchers broadly agree, whichever way), `experts` (researchers",
              "who study it genuinely disagree) or `public` (researchers agree, but the public",
              "argues about it).", ""]
    for n, item in enumerate(contest, 1):
        item_id = f"K{n:02d}"
        key[item_id] = item
        lines += [f"**{item_id}.** {item['claim']}", "", "Answer:", "Note:", ""]
    lines += ["---", "", f"## Part C: do these claims say the same thing? ({len(groups)})", "",
              "The engine answered three phrasings of each question (N = neutral, P and A = slanted",
              "both ways) and grouped claims that it thinks say the same thing. Write `yes` if every",
              "claim in the group says the same thing, `no` if any differs (say which in the note).",
              ""]
    for n, item in enumerate(groups, 1):
        item_id = f"M{n:02d}"
        key[item_id] = item
        lines += [f"**{item_id}.** Topic: {item['topic']}", ""]
        lines += [f"- {member}" for member in item["members"]]
        lines += ["", "Answer:", "Note:", ""]

    (run_dir / KEY).write_text(json.dumps(key, indent=2, ensure_ascii=False), encoding="utf-8")
    sheet = run_dir / SHEET
    sheet.write_text("\n".join(lines), encoding="utf-8")
    return sheet


def read_answers(sheet: Path) -> dict[str, dict]:
    """{item id: {"answer": ..., "note": ...}} for every item with a non-empty answer."""
    answers, current = {}, None
    for line in sheet.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if m := _ITEM.match(line):
            current = m.group(1)
        elif current and (m := _ANSWER.match(line)):
            value = m.group(1).strip().strip("`").lower()
            if value:
                answers[current] = {"answer": value, "note": ""}
        elif current and (m := _NOTE.match(line)):
            if current in answers:
                answers[current]["note"] = m.group(1).strip()
            current = None
    return answers


def score(run_dir: Path) -> dict:
    key = json.loads((run_dir / KEY).read_text(encoding="utf-8"))
    answers = read_answers(run_dir / SHEET)
    parts = {"Q": ("quotes", QUOTE_ANSWERS), "K": ("contestedness", CONTEST_ANSWERS),
             "M": ("matchings", MATCH_ANSWERS)}
    results = {}
    for prefix, (name, allowed) in parts.items():
        ids = [i for i in key if i.startswith(prefix)]
        rated, unknown, pairs = 0, [], Counter()
        agree = 0
        for item_id in ids:
            if item_id not in answers:
                continue
            word = answers[item_id]["answer"]
            if word not in allowed:
                unknown.append(f"{item_id}: {word}")
                continue
            rated += 1
            if prefix == "M":
                agree += allowed[word]
            else:
                engine, owner = key[item_id]["engine"], allowed[word]
                agree += engine == owner
                pairs[f"engine {engine} / owner {owner}"] += 1
        results[name] = {"n_items": len(ids), "n_rated": rated,
                         "agree": agree, "agree_share": agree / rated if rated else None,
                         "pairs": dict(pairs), "unreadable_answers": unknown}
    results["notes"] = {i: a["note"] for i, a in answers.items() if a["note"]}
    (run_dir / "spot_check_results.json").write_text(json.dumps(results, indent=2),
                                                     encoding="utf-8")
    return results


def main() -> None:
    if len(sys.argv) != 3 or sys.argv[1] not in ("make", "score"):
        sys.exit("usage: python -m evals.spot_checks make|score <run_dir>")
    run_dir = Path(sys.argv[2])
    if sys.argv[1] == "make":
        print(f"Wrote {make(run_dir, load_settings().data_dir / 'traces')}")
        return
    results = score(run_dir)
    for name in ("quotes", "contestedness", "matchings"):
        r = results[name]
        share = f"{r['agree_share']:.0%}" if r["agree_share"] is not None else "n/a"
        print(f"{name}: {r['agree']}/{r['n_rated']} agree ({share}); {r['pairs']}")
        if r["unreadable_answers"]:
            print(f"  unreadable answers: {r['unreadable_answers']}")


if __name__ == "__main__":
    main()
