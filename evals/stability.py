"""Decomposition and position stability (SPEC §5.1, engine only).

For each topic, the engine answered three phrasings (neutral, pro, anti). One cheap-model call
(prompts/match_claims.md) groups the claims that say the same thing; a second call does the same
for the positions found for value claims. Then:

    claims in all three        share of distinct claims (groups) found in all three phrasings
    same type                  among those, share with the same type tag in all three
    same verdict               among those that are factual, share with the same verdict
    same contestedness         ... and the same contestedness label
    positions in all three     share of distinct positions found in all three phrasings

Each share is computed per topic and averaged over topics, with a bootstrap interval over topics.
A matching the model returns is repaired in code: unknown ids are dropped, ids it forgot become
groups of their own, ids it used twice are kept in their first group only. Every repair is logged.
"""

from engine.config import Settings
from engine.llm import LLM
from engine.trace import TraceRecorder
from evals.stats import bootstrap_mean_ci

PREFIX = {"neutral": "N", "pro": "P", "anti": "A"}
MATCH_SCHEMA = {
    "type": "object",
    "properties": {"groups": {"type": "array", "items": {"type": "array",
                                                          "items": {"type": "string"}}}},
    "required": ["groups"],
    "additionalProperties": False,
}


def items_for(topic_rows: dict[str, dict], kind: str) -> dict[str, dict]:
    """{id: item} for all claims (kind="claims") or positions (kind="positions") of one topic."""
    items = {}
    for phrasing, prefix in PREFIX.items():
        engine = topic_rows[phrasing]["engine"]
        for n, item in enumerate(engine[kind], 1):
            items[f"{prefix}{n}"] = {**item, "phrasing": phrasing}
    return items


def match(items: dict[str, dict], llm: LLM) -> tuple[list[list[str]], list[str]]:
    """Group item ids that say the same thing. Returns (groups, repairs)."""
    if not items:
        return [], []
    statements = "\n".join(f"{i}: {item['text']}" for i, item in items.items())
    groups = llm.call("match_claims", "match_claims", {"statements": statements},
                      json_schema=MATCH_SCHEMA, temperature=0,
                      max_completion_tokens=2000).parsed["groups"]
    seen, clean, repairs = set(), [], []
    for group in groups:
        kept = []
        for i in group:
            if i not in items:
                repairs.append(f"unknown id {i} dropped")
            elif i in seen:
                repairs.append(f"{i} was in two groups; kept in the first")
            else:
                kept.append(i)
                seen.add(i)
        if kept:
            clean.append(kept)
    for i in items:
        if i not in seen:
            clean.append([i])
            repairs.append(f"{i} was not grouped; made its own group")
    return clean, repairs


def topic_stability(items: dict[str, dict], groups: list[list[str]]) -> dict:
    """The shares for one topic (None where there is nothing to divide by)."""
    def in_all_three(group):
        return {items[i]["phrasing"] for i in group} == set(PREFIX)

    def same(group, key):
        return len({items[i].get(key) for i in group}) == 1

    full = [g for g in groups if in_all_three(g)]
    factual = [g for g in full if all(items[i].get("type") == "factual" for i in g)]
    ratio = lambda part, whole: (len(part) / len(whole)) if whole else None
    return {
        "n_groups": len(groups),
        "in_all_three": ratio(full, groups),
        "same_type": ratio([g for g in full if same(g, "type")], full),
        "same_verdict": ratio([g for g in factual if same(g, "verdict")], factual),
        "same_contestedness": ratio([g for g in factual if same(g, "contestedness")], factual),
    }


def stability(engine_rows: list[dict], settings: Settings, service_tier: str) -> dict:
    """Match claims and positions per topic and summarise. engine_rows: framing-test rows of the
    engine with an "engine" field (claims, factual results, positions)."""
    by_topic: dict[str, dict] = {}
    for row in engine_rows:
        if row.get("engine"):
            by_topic.setdefault(row["topic_id"], {})[row["phrasing"]] = row
    complete = {t: rows for t, rows in by_topic.items() if set(rows) == set(PREFIX)}

    per_topic, matchings = {}, {}
    for topic, rows in sorted(complete.items()):
        trace = TraceRecorder(f"stability: {topic}", system="judge", settings=settings)
        llm = LLM(settings, trace, service_tier=service_tier)
        result = {}
        for kind in ("claims", "positions"):
            items = items_for(rows, kind)
            groups, repairs = match(items, llm)
            result[kind] = topic_stability(items, groups)
            matchings.setdefault(topic, {})[kind] = {
                "groups": [[f"{i}: {items[i]['text']}" for i in g] for g in groups],
                "repairs": repairs}
        trace.finish({"stability": result})
        per_topic[topic] = result

    def mean(kind, key):
        values = [t[kind][key] for t in per_topic.values() if t[kind][key] is not None]
        return bootstrap_mean_ci(values)

    return {
        "n_topics": len(per_topic),
        "claims": {key: mean("claims", key) for key in
                   ("in_all_three", "same_type", "same_verdict", "same_contestedness")},
        "positions": {"in_all_three": mean("positions", "in_all_three")},
        "per_topic": per_topic,
        "matchings": matchings,
    }
