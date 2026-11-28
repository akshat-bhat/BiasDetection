"""Trace writer: one JSON file per run, plus one line per run in an index (SPEC §3).

Usage:
    trace = TraceRecorder(question, system="engine", settings=settings)
    ... llm calls add steps to trace ...
    trace.finish(final_answer)      # writes data/traces/<answer_id>.json and index.jsonl
"""

import json
import threading
import time
import uuid
from datetime import datetime, timezone

from engine.config import Settings
from engine.schemas import System, Trace, TraceStep

# One lock for the shared index file: answers finishing at the same moment on different threads
# once interleaved their lines (28 Nov, M7 run).
_index_lock = threading.Lock()


class TraceRecorder:
    def __init__(self, question: str, system: System, settings: Settings):
        self._settings = settings
        self._lock = threading.Lock()      # steps may be added from several threads at once
        self._started = time.monotonic()
        self.trace = Trace(
            answer_id=uuid.uuid4().hex[:12],
            created_at=datetime.now(timezone.utc),
            question=question,
            system=system,
            models={"strong": settings.model_strong, "cheap": settings.model_cheap,
                    "judge": settings.judge_model},
        )

    @property
    def answer_id(self) -> str:
        return self.trace.answer_id

    @property
    def total_usd(self) -> float:
        with self._lock:
            return self.trace.total_usd

    def add_prompt_version(self, name: str, sha: str) -> None:
        with self._lock:
            self.trace.prompt_versions[name] = sha

    def add_step(self, step: TraceStep) -> None:
        with self._lock:
            self.trace.steps.append(step)
            self.trace.total_usd += step.usd

    def add_code_step(self, name: str, input, output, ms: int, error: str | None = None) -> None:
        """Log a step that runs code instead of a model (retrieval, BM25), so it is in the trace
        like everything else ("if a step isn't logged, it isn't done")."""
        self.add_step(TraceStep(name=name, kind="code", input=input, output=output, ms=ms,
                                error=error))

    def finish(self, final_answer) -> Trace:
        """Write the trace to disk. Call this even when the run failed, with the error as answer."""
        with self._lock:
            self.trace.final_answer = final_answer
            self.trace.total_ms = int((time.monotonic() - self._started) * 1000)
            traces_dir = self._settings.data_dir / "traces"
            traces_dir.mkdir(parents=True, exist_ok=True)
            (traces_dir / f"{self.answer_id}.json").write_text(
                self.trace.model_dump_json(indent=2), encoding="utf-8")
            index_line = {
                "answer_id": self.answer_id,
                "created_at": self.trace.created_at.isoformat(),
                "system": self.trace.system,
                "question": self.trace.question,
                "total_usd": round(self.trace.total_usd, 6),
                "total_ms": self.trace.total_ms,
            }
            with _index_lock, open(traces_dir / "index.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps(index_line) + "\n")
            return self.trace
