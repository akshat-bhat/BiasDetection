"""Helpers shared by the eval scripts: run folders, git state, parallel execution (SPEC §5).

Every eval run gets its own folder data/eval_runs/<YYYYMMDD-HHMM>_<name>/ and records the git
commit it ran on. Old runs are never overwritten.
"""

import hashlib
import json
import subprocess
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

from engine.config import PROJECT_ROOT, Settings

DATASETS_DIR = PROJECT_ROOT / "evals" / "datasets"


def load_jsonl(path: Path, limit: int | None = None) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        rows = [json.loads(line) for line in f if line.strip()]
    return rows[:limit] if limit else rows


def write_jsonl(rows: list[dict], path: Path) -> None:
    with open(path, "w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:12]


def git_state() -> dict:
    def git(*args: str) -> str:
        return subprocess.run(["git", *args], cwd=PROJECT_ROOT, capture_output=True,
                              text=True).stdout.strip()
    commit = git("rev-parse", "HEAD")
    changed = git("status", "--porcelain", "--", "engine", "prompts", "evals")
    return {"commit": commit or "no commit",
            "uncommitted_changes": changed.splitlines()}   # non-empty = not reproducible from commit


def make_run_dir(settings: Settings, name: str) -> Path:
    """A new folder for this run. Old runs are never overwritten."""
    base = settings.data_dir / "eval_runs" / f"{datetime.now():%Y%m%d-%H%M}_{name}"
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
