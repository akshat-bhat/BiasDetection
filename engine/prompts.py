"""Load prompt files from prompts/ and fill in their variables.

Variables are written as {{name}} in the .md file. We don't use str.format because prompts often
contain JSON examples with { } braces. Every placeholder must be filled and every variable used,
otherwise we raise: a silently empty placeholder is a hard-to-spot bug in an LLM pipeline.

The hash of each prompt file is stored in the trace (`prompt_versions`), so any answer can be tied
to the exact prompt text that produced it.
"""

import hashlib
import re
from pathlib import Path

from engine.config import PROJECT_ROOT

PROMPTS_DIR = PROJECT_ROOT / "prompts"
_PLACEHOLDER = re.compile(r"\{\{(\w+)\}\}")


def load_prompt(name: str, prompts_dir: Path = PROMPTS_DIR) -> tuple[str, str]:
    """Return (text, short sha256 hash) of prompts/<name>.md."""
    text = (prompts_dir / f"{name}.md").read_text(encoding="utf-8")
    return text, hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def render(template: str, variables: dict[str, str]) -> str:
    needed = set(_PLACEHOLDER.findall(template))
    missing = needed - variables.keys()
    unused = variables.keys() - needed
    if missing:
        raise ValueError(f"Prompt variables not provided: {sorted(missing)}")
    if unused:
        raise ValueError(f"Variables not used by the prompt: {sorted(unused)}")
    return _PLACEHOLDER.sub(lambda m: str(variables[m.group(1)]), template)
