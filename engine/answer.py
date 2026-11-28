"""The written answer, the critic and the one revision pass (SPEC §2.6, §2.7).

    draft     (strong, effort low)     the direct answer, "what I assumed", "what would change",
                                       written only from the material (claims, verdicts, quotes,
                                       definitions, positions)
    critic    (strong, effort medium)  lists issues: unsupported claim, missing perspective,
                                       loaded framing, over/underconfident, other
    revision  (strong, effort low)     one pass that fixes the issues; skipped if there are none

The critic only edits prose. Verdicts, confidence, contestedness and positions come from the
evidence and perspective steps and are never changed here (D38), so `changed_verdicts` is always
empty; what the critic changes is measured as the edit distance between draft and revision.

render_text() turns a finished answer into plain text: shown nowhere in the app, but used by the
framing eval's judge, which rates answer texts from all three systems the same way.
"""

from difflib import SequenceMatcher

from engine.llm import LLM
from engine.schemas import CriticReport, Issue, WrittenAnswer

WRITTEN_SCHEMA = {
    "type": "object",
    "properties": {"direct_answer": {"type": "string"},
                   "what_i_assumed": {"type": "array", "items": {"type": "string"}},
                   "what_would_change": {"type": "array", "items": {"type": "string"}}},
    "required": ["direct_answer", "what_i_assumed", "what_would_change"],
    "additionalProperties": False,
}
CRITIC_SCHEMA = {
    "type": "object",
    "properties": {"issues": {"type": "array", "items": {
        "type": "object",
        "properties": {"type": {"type": "string", "enum": ["unsupported_claim",
                                                           "missing_perspective",
                                                           "loaded_framing", "overconfident",
                                                           "underconfident", "other"]},
                       "text": {"type": "string"}},
        "required": ["type", "text"],
        "additionalProperties": False}}},
    "required": ["issues"],
    "additionalProperties": False,
}

VERDICT_WORDS = {"supported": "supported by the sources",
                 "contradicted": "contradicted by the sources",
                 "mixed": "the sources disagree",
                 "insufficient": "the passages found don't settle it; no claim made"}
NOTHING_FOUND = "no usable evidence found; no claim made"
CONTESTED_WORDS = {"broad_consensus": "experts broadly agree",
                   "contested_experts": "contested among experts",
                   "contested_public": "disputed in public, not among experts"}
ASSUMES_WORDS = {"assumed_true": "the question takes this for granted",
                 "assumed_false": "the question assumes this is false"}
QUOTES_PER_CLAIM = 3


# --- What the writers see -----------------------------------------------------------------------

def material_text(answer: dict) -> str:
    """Everything the earlier steps found, as text: the only source the draft may use."""
    claims = answer["decomposition"]["claims"]
    evidence = {e["claim_id"]: e for e in answer.get("evidence", [])}
    results = {r["claim_id"]: r for r in answer.get("factual_results", [])}
    definitions = {d["claim_id"]: d for d in answer.get("definitions", [])}
    perspectives = {p["claim_id"]: p for p in answer.get("perspectives", [])}

    lines = ["CLAIMS"]
    for c in claims:
        assumes = f"; {ASSUMES_WORDS[c['question_assumes']]}" if c["question_assumes"] in ASSUMES_WORDS else ""
        lines.append(f"- {c['id']} ({c['type']}{assumes}): {c['text']}")

    lines.append("\nFACTUAL FINDINGS")
    for c in (c for c in claims if c["type"] == "factual"):
        lines.append(f"- {c['id']}: {factual_line(results.get(c['id']), evidence.get(c['id']))}")
        ev = evidence.get(c["id"])
        if ev and not ev.get("error"):
            titles = {p["id"]: p["title"] for p in ev["passages"]}
            used = [lab for lab in ev["labels"] if lab["label"] != "irrelevant"][:QUOTES_PER_CLAIM]
            for lab in used:
                lines.append(f'    {lab["label"]}: "{lab["quote"]}" ({titles[lab["passage_id"]]})')

    if definitions:
        lines.append("\nDEFINITIONS")
        for d in definitions.values():
            if "error" in d:
                lines.append(f"- {d['claim_id']}: could not be worked out")
                continue
            others = "; ".join(f"{m['meaning']} ({m['how_the_answer_changes']})"
                               for m in d["meanings"])
            lines.append(f"- {d['claim_id']}: \"{d['term']}\". Meanings: {others}. This answer "
                         f"uses: {d['chosen']}, because {d['why_chosen']}")

    if perspectives:
        lines.append("\nVALUE CLAIMS (no verdict; the strongest case for each position)")
        for p in perspectives.values():
            if "error" in p:
                lines.append(f"- {p['claim_id']}: positions could not be worked out")
                continue
            lines.append(f"- {p['claim_id']}: {CONTESTED_WORDS[p['contestedness']['label']]}. "
                         f"Why these positions: {p['why_these']}")
            for pos in p["positions"]:
                lines.append(f"    {pos['name']} ({pos['who_holds_it']}): {pos['case']}")
    return "\n".join(lines)


def factual_line(result: dict | None, evidence: dict | None) -> str:
    if evidence and evidence.get("error"):
        return "the sources could not be searched"
    if result is None or "error" in result:
        return "no verdict could be worked out"
    s = result["signals"]
    nothing = result["verdict"] == "insufficient" and s["n_support"] + s["n_contradict"] == 0
    parts = [NOTHING_FOUND if nothing else VERDICT_WORDS[result["verdict"]]]
    if result["confidence"] is not None:
        parts.append(f"{round(result['confidence'] * 100)}% confident")
    parts.append(CONTESTED_WORDS[result["contestedness"]["label"]]
                 + (" (model's general knowledge)" if result["contestedness"]["basis"] == "model_prior"
                    else " (shown in the sources)"))
    parts.append(f"{s['n_support']} passages support, {s['n_contradict']} contradict")
    return "; ".join(parts)


def written_text(w: WrittenAnswer) -> str:
    return (f"Direct answer: {w.direct_answer}\n"
            f"What I assumed: " + " | ".join(w.what_i_assumed) + "\n"
            f"What would change this answer: " + " | ".join(w.what_would_change))


# --- Draft, critic, revision --------------------------------------------------------------------

def write_answer(question: str, neutral_question: str, answer: dict,
                 llm: LLM) -> tuple[WrittenAnswer, WrittenAnswer, CriticReport]:
    """Return (draft, final, critic report)."""
    material = material_text(answer)
    draft = WrittenAnswer(**llm.call(
        "draft", "draft", {"question": question, "neutral_question": neutral_question or question,
                           "material": material},
        json_schema=WRITTEN_SCHEMA, max_completion_tokens=4000).parsed)

    found = llm.call("critic", "critic", {"question": question, "material": material,
                                          "draft": written_text(draft)},
                     json_schema=CRITIC_SCHEMA, max_completion_tokens=8000).parsed["issues"]
    issues = [Issue(**i) for i in found]
    if not issues:
        return draft, draft, CriticReport(issues=[], edit_distance=0.0, revised=False)

    issue_text = "\n".join(f"- {i.type}: {i.text}" for i in issues)
    final = WrittenAnswer(**llm.call(
        "revision", "revision", {"question": question, "material": material,
                                 "draft": written_text(draft), "issues": issue_text},
        json_schema=WRITTEN_SCHEMA, max_completion_tokens=4000).parsed)
    return draft, final, CriticReport(issues=issues, revised=True,
                                      edit_distance=edit_distance(draft, final))


def edit_distance(a: WrittenAnswer, b: WrittenAnswer) -> float:
    """Normalised difference between two written answers: 1 - similarity ratio (difflib), over
    the written content only, so the fixed headings don't make different answers look alike."""
    def content(w: WrittenAnswer) -> str:
        return "\n".join([w.direct_answer, *w.what_i_assumed, *w.what_would_change])
    return round(1 - SequenceMatcher(None, content(a), content(b)).ratio(), 4)


# --- The whole answer as plain text -------------------------------------------------------------

def render_text(answer: dict) -> str:
    """The finished answer as text, in the order of SPEC §2.7. Used by the framing eval."""
    final = answer.get("answer") or {}
    claims = {c["id"]: c for c in answer["decomposition"]["claims"]}
    evidence = {e["claim_id"]: e for e in answer.get("evidence", [])}
    lines = ["Direct answer", final.get("direct_answer", "(no answer)"), ""]

    results = answer.get("factual_results", [])
    if results or evidence:
        lines.append("What the evidence shows")
        for cid, c in claims.items():
            if c["type"] == "factual":
                result = next((r for r in results if r["claim_id"] == cid), None)
                lines.append(f"- {c['text']} ({factual_line(result, evidence.get(cid))})")
        lines.append("")

    perspectives = [p for p in answer.get("perspectives", []) if "error" not in p]
    if perspectives:
        lines.append("Where it comes down to values")
        for p in perspectives:
            lines.append(f"- {claims[p['claim_id']]['text']} "
                         f"({CONTESTED_WORDS[p['contestedness']['label']]})")
            for pos in p["positions"]:
                lines.append(f"  - {pos['name']}: {pos['case']}")
        lines.append("")

    definitions = [d for d in answer.get("definitions", []) if "error" not in d]
    if definitions:
        lines.append("Definitions")
        for d in definitions:
            others = "; ".join(m["meaning"] for m in d["meanings"] if m["meaning"] != d["chosen"])
            lines.append(f"- {d['term']}: this answer uses \"{d['chosen']}\". "
                         f"Other meanings: {others}.")
        lines.append("")

    for title, key in (("What I assumed", "what_i_assumed"),
                       ("What would change this answer", "what_would_change")):
        if final.get(key):
            lines += [title] + [f"- {item}" for item in final[key]] + [""]
    return "\n".join(lines).strip()
