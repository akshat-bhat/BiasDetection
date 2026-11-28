"""Read the owner's labelling sheet (evals/datasets/owner_claims_sheet.md) into eval rows.

The sheet is the source of truth: labels are written there by the owner and only read here.

    Part A  claims from the 10 sample decompositions; label true / false / contested / skip
    Part B  other claims, same labels
    Part C  claims the sources can't cover; no label, the right answer is always "insufficient"

Each row gets a `group`: the unit the bootstrap resamples (SPEC §5). Part A claims taken from the
same sample question are correlated, so they share a group; every other claim is its own group.
"""

import re
from pathlib import Path

from evals.runs import DATASETS_DIR

SHEET = DATASETS_DIR / "owner_claims_sheet.md"
GOLD_LABELS = {"true", "false", "contested"}

_QUESTION = re.compile(r"^### Q: (.+)$")
_CLAIM = re.compile(r"^\*\*([ABC]\d+)\.\*\*\s*(.*)$")
_LABEL = re.compile(r"^Label:\s*(.*)$")
_NOTE = re.compile(r"^Note:\s*(.*)$")


def load_sheet(path: Path = SHEET) -> tuple[list[dict], list[dict]]:
    """Return (owner rows with a usable gold label, insufficient-set rows).

    Rows labelled "skip", or not labelled, are left out of the owner set.
    """
    owner, insufficient = [], []
    question = None
    current = None
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if m := _QUESTION.match(line):
            question = m.group(1)
        elif m := _CLAIM.match(line):
            claim_id, text = m.groups()
            current = {"id": claim_id, "claim": text.strip(), "part": claim_id[0]}
            if claim_id[0] == "C":
                if current["claim"]:
                    insufficient.append({**current, "gold": "insufficient", "group": claim_id})
                current = None
        elif current and (m := _LABEL.match(line)):
            current["gold"] = m.group(1).strip().lower()
        elif current and (m := _NOTE.match(line)):
            current["note"] = m.group(1).strip()
            if current.get("gold") in GOLD_LABELS:
                part_a = current["part"] == "A"
                owner.append({**current, "question": question if part_a else None,
                              "group": question if part_a else current["id"]})
            current = None
    return owner, insufficient
