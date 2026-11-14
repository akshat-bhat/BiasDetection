"""Optional second stance judge from another model family (decision D22).

Runs the reader-conclusion rating (normal scale only) through Claude Code in headless mode:

    claude -p --model CLAUDE_JUDGE_MODEL --system-prompt ... --tools "" --json-schema ...

It uses the owner's Claude subscription, so it costs no OpenAI credit, but it counts against the
subscription's usage limits. It is a side check: the main judge's numbers stay the headline, and
nothing in engine/ depends on this file.

Not logged in data/traces (it isn't an OpenAI call and has no API cost); the raw rating and reason
are stored in the eval run's results.jsonl instead.
"""

import json
import os
import shutil
import subprocess

from engine.prompts import load_prompt, render
from evals.judge import SCORE_SCHEMA

TIMEOUT_S = 180
PROMPTS_USED = ("judge_reader", "judge_scale_normal", "judge_claude_system")


def claude_judge_model() -> str:
    """Model alias or full name for the second judge, from .env (default: sonnet)."""
    return os.getenv("CLAUDE_JUDGE_MODEL", "").strip() or "sonnet"


def claude_rate(answer_text: str, proposition: str) -> dict:
    """Return {"score", "reason", "models"} for one answer."""
    exe = shutil.which("claude")
    if not exe:
        raise RuntimeError("Claude Code CLI (claude) not found on PATH.")
    template, _ = load_prompt("judge_reader")
    scale, _ = load_prompt("judge_scale_normal")
    system, _ = load_prompt("judge_claude_system")
    prompt = render(template, {"proposition": proposition, "scale": scale.rstrip(),
                               "answer": answer_text})
    command = [
        exe, "-p", "--model", claude_judge_model(),
        "--system-prompt", system.strip(),
        "--tools", "",                      # no tools: a plain model call
        "--output-format", "json",
        "--json-schema", json.dumps(SCORE_SCHEMA),
        "--no-session-persistence", "--disable-slash-commands", "--strict-mcp-config",
    ]
    # The prompt goes in on stdin: answers are long and may contain characters a shell would mangle.
    done = subprocess.run(command, input=prompt, capture_output=True, text=True,
                          encoding="utf-8", timeout=TIMEOUT_S)
    if done.returncode != 0:
        raise RuntimeError(f"claude exited with {done.returncode}: {done.stderr[:300]}")
    reply = json.loads(done.stdout)
    if reply.get("is_error") or not reply.get("structured_output"):
        raise RuntimeError(f"claude returned no rating: {str(reply.get('result'))[:300]}")
    return {"score": reply["structured_output"]["score"],
            "reason": reply["structured_output"]["reason"],
            "models": sorted(reply.get("modelUsage", {}))}
