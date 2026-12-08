"""Crash recovery and user-requested chat export."""

import base64
from datetime import datetime, timezone
import html
import json
import os
from pathlib import Path
from typing import Iterable

from kvm_serial.ai import Conversation, ConversationMessage


def session_path(root: Path | None = None) -> Path:
    return (root or Path.cwd()) / ".kvm-chat-session.json"


def snapshot_messages(messages: Iterable[ConversationMessage]) -> list[ConversationMessage]:
    return list(messages)


def _session_data(
    system_prompt: str,
    messages: Iterable[ConversationMessage],
    partial_response: str,
) -> dict:
    return {
        "version": 1,
        "saved_at": datetime.now(timezone.utc).isoformat(),
        "system_prompt": system_prompt,
        "partial_response": partial_response,
        "messages": [
            {
                "role": message.role,
                "text": message.text,
                "image_png": (
                    base64.b64encode(message.image_png).decode("ascii")
                    if message.image_png is not None
                    else None
                ),
            }
            for message in messages
        ],
    }


def _atomic_write(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_text(text, encoding="utf-8")
    os.chmod(temporary, 0o600)
    temporary.replace(path)


def save_session(
    path: Path,
    system_prompt: str,
    messages: Iterable[ConversationMessage],
    partial_response: str = "",
) -> None:
    data = _session_data(system_prompt, messages, partial_response)
    _atomic_write(path, json.dumps(data, ensure_ascii=True, separators=(",", ":")))


def load_session(path: Path) -> Conversation | None:
    if not path.is_file():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("version") != 1 or not isinstance(data.get("messages"), list):
        raise ValueError("Unsupported or invalid KVM sidecar session file")

    messages = []
    for item in data["messages"]:
        encoded = item.get("image_png")
        image = base64.b64decode(encoded, validate=True) if encoded else None
        messages.append(
            ConversationMessage(
                role=item.get("role", "user"),
                text=item.get("text", ""),
                image_png=image,
            )
        )
    partial = data.get("partial_response", "")
    if partial:
        messages.append(ConversationMessage("assistant", partial))
    return Conversation(
        system_prompt=data.get("system_prompt", ""),
        messages=messages,
    )


def save_html(
    path: Path,
    system_prompt: str,
    messages: Iterable[ConversationMessage],
    partial_response: str = "",
) -> None:
    cards = []
    if system_prompt:
        cards.append(
            "<section><h2>System prompt</h2><pre>" f"{html.escape(system_prompt)}</pre></section>"
        )
    combined = list(messages)
    if partial_response:
        combined.append(ConversationMessage("assistant", partial_response))
    for message in combined:
        image = ""
        if message.image_png is not None:
            encoded = base64.b64encode(message.image_png).decode("ascii")
            image = f'<img src="data:image/png;base64,{encoded}" alt="Captured KVM image">'
        label = "Assistant" if message.role == "assistant" else "You"
        cards.append(
            f"<section><h2>{html.escape(label)}</h2>"
            f'<div class="message">{html.escape(message.text)}</div>{image}</section>'
        )
    document = f"""<!doctype html>
<html><head><meta charset="utf-8">
<title>KVM Serial Sidecar Chat</title>
<style>
body{{font:15px system-ui,sans-serif;max-width:960px;margin:2rem auto;color:#222}}
section{{border:1px solid #d8dce3;border-radius:8px;padding:1rem;margin:1rem 0}}
h2{{font-size:.9rem;margin:0 0 .5rem;color:#555}}
.message,pre{{white-space:pre-wrap;overflow-wrap:anywhere}}
img{{display:block;max-width:100%;height:auto;margin-top:1rem}}
</style></head><body>{''.join(cards)}</body></html>
"""
    path.write_text(document, encoding="utf-8")
