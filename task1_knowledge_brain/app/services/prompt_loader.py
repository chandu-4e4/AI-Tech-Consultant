"""Loader for versioned prompt templates with frontmatter metadata."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import yaml

from app.config import TASK_ROOT


@dataclass(frozen=True)
class PromptTemplate:
    """Versioned prompt template loaded from prompts/<prompt_id>/<version>.md."""

    prompt_id: str
    version: str
    model_tier: str
    schema_name: str
    body: str


def load_prompt(
    prompt_id: str,
    version: str = "v1",
    prompts_dir: Path | None = None,
) -> PromptTemplate:
    """Load and parse a versioned markdown prompt file."""
    base = prompts_dir or (TASK_ROOT / "prompts")
    path = base / prompt_id / f"{version}.md"
    if not path.exists():
        raise FileNotFoundError(f"Prompt template not found: {path}")

    raw = path.read_text(encoding="utf-8")
    if not raw.startswith("---"):
        raise ValueError(f"Prompt {path} missing YAML frontmatter")

    parts = raw.split("---", 2)
    if len(parts) < 3:
        raise ValueError(f"Prompt {path} has malformed YAML frontmatter")

    meta = yaml.safe_load(parts[1]) or {}
    body = parts[2].strip()
    return PromptTemplate(
        prompt_id=str(meta.get("prompt_id", prompt_id)),
        version=str(meta.get("version", version)),
        model_tier=str(meta.get("model_tier", "balanced")),
        schema_name=str(meta.get("schema_name", "")),
        body=body,
    )
