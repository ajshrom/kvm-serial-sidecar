"""Local, Git-ignored AI sidecar configuration."""

import json
import os
from pathlib import Path
from typing import Any

DEFAULT_SYSTEM_PROMPT = (
    "You are an advisory assistant viewing a sequence of explicitly captured "
    "screenshots from a computer controlled through a hardware KVM. Use all "
    "provided images as evolving context. Explain visible evidence, troubleshoot, "
    "and suggest safe next steps. Do not claim to observe changes that are not "
    "present in a supplied capture. Do not execute actions or control the computer."
)


def config_path(root: Path | None = None) -> Path:
    return (root or Path.cwd()) / ".kvm-sidecar-config.json"


def load_ai_config(path: Path | None = None) -> dict[str, Any]:
    selected = config_path() if path is None else path
    if not selected.is_file():
        return {"system_prompt": DEFAULT_SYSTEM_PROMPT}
    try:
        data = json.loads(selected.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise ValueError(f"Could not read AI sidecar configuration: {e}") from e
    if not isinstance(data, dict):
        raise ValueError("AI sidecar configuration must contain a JSON object")
    system_prompt = data.get("system_prompt", DEFAULT_SYSTEM_PROMPT)
    if not isinstance(system_prompt, str):
        raise ValueError("AI sidecar system_prompt must be text")
    return {"system_prompt": system_prompt}


def save_ai_config(system_prompt: str, path: Path | None = None) -> None:
    selected = config_path() if path is None else path
    temporary = selected.with_suffix(f"{selected.suffix}.tmp")
    temporary.write_text(
        json.dumps({"system_prompt": system_prompt}, ensure_ascii=True, indent=2) + "\n",
        encoding="utf-8",
    )
    os.chmod(temporary, 0o600)
    temporary.replace(selected)
