"""Cloud provider and in-memory conversation support for the AI sidecar."""

from dataclasses import dataclass, field
import base64
import json
import os
from pathlib import Path
from typing import Callable, Iterable, Iterator, Optional
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


class AIProviderError(RuntimeError):
    pass


def load_dotenv(path: Path) -> None:
    """Load simple KEY=VALUE entries without overriding process environment."""
    if not path.is_file():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        if key:
            os.environ.setdefault(key, value)


@dataclass(frozen=True)
class AIProviderConfig:
    endpoint: str
    model: str
    api_key: str
    timeout_seconds: float = 120.0

    @classmethod
    def from_environment(cls) -> "AIProviderConfig":
        load_dotenv(Path.cwd() / ".env")
        endpoint = os.environ.get("KVM_AI_ENDPOINT", "").strip()
        if not endpoint:
            base_url = os.environ.get(
                "KVM_AI_BASE_URL",
                "https://api.openai.com/v1",
            ).rstrip("/")
            endpoint = f"{base_url}/chat/completions"

        model = os.environ.get("KVM_AI_MODEL", "").strip()
        api_key = os.environ.get("KVM_AI_API_KEY", "").strip()
        if not model:
            raise AIProviderError("Set KVM_AI_MODEL to an approved vision-capable model.")
        if not api_key:
            raise AIProviderError("Set KVM_AI_API_KEY in the environment before submitting.")

        timeout_text = os.environ.get("KVM_AI_TIMEOUT_SECONDS", "120")
        try:
            timeout = float(timeout_text)
            if timeout <= 0:
                raise ValueError
        except ValueError as e:
            raise AIProviderError("KVM_AI_TIMEOUT_SECONDS must be a positive number.") from e

        return cls(endpoint=endpoint, model=model, api_key=api_key, timeout_seconds=timeout)


@dataclass(frozen=True)
class ConversationMessage:
    role: str
    text: str
    image_png: Optional[bytes] = None


@dataclass
class Conversation:
    """Bounded in-memory chat state retaining multiple captured images."""

    system_prompt: str = ""
    max_messages: int = 60
    max_text_characters: int = 100_000
    max_images: int = 16
    messages: list[ConversationMessage] = field(default_factory=list)

    def add_user(self, text: str, image_png: Optional[bytes] = None):
        self.messages.append(ConversationMessage("user", text.strip(), image_png))
        self._bound()

    def add_assistant(self, text: str):
        self.messages.append(ConversationMessage("assistant", text))
        self._bound()

    def clear(self):
        self.messages.clear()

    def image_indexes(self) -> list[int]:
        return [
            index for index, message in enumerate(self.messages) if message.image_png is not None
        ]

    def delete_image(self, message_index: int):
        if not 0 <= message_index < len(self.messages):
            raise IndexError(message_index)
        if self.messages[message_index].image_png is None:
            raise ValueError("The selected conversation message is not an image capture")
        self.messages.pop(message_index)

    def move_image(self, message_index: int, direction: int):
        indexes = self.image_indexes()
        if message_index not in indexes:
            raise ValueError("The selected conversation message is not an image capture")
        if direction not in (-1, 1):
            raise ValueError("Image movement direction must be -1 or 1")
        position = indexes.index(message_index)
        target_position = position + direction
        if not 0 <= target_position < len(indexes):
            return
        target_index = indexes[target_position]
        self.messages[message_index], self.messages[target_index] = (
            self.messages[target_index],
            self.messages[message_index],
        )

    def _bound(self):
        if len(self.messages) > self.max_messages:
            self.messages = self.messages[-self.max_messages :]
        while (
            len(self.messages) > 1
            and sum(len(message.text) for message in self.messages) > self.max_text_characters
        ):
            self.messages.pop(0)
        while sum(message.image_png is not None for message in self.messages) > self.max_images:
            for index, message in enumerate(self.messages):
                if message.image_png is not None:
                    self.messages.pop(index)
                    break

    def api_messages(self) -> list[dict]:
        result = []
        if self.system_prompt.strip():
            result.append({"role": "system", "content": self.system_prompt.strip()})
        for message in self.messages:
            if message.image_png is None:
                result.append({"role": message.role, "content": message.text})
                continue
            encoded = base64.b64encode(message.image_png).decode("ascii")
            result.append(
                {
                    "role": message.role,
                    "content": [
                        {"type": "text", "text": message.text},
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": f"data:image/png;base64,{encoded}",
                                "detail": "high",
                            },
                        },
                    ],
                }
            )
        return result


class OpenAICompatibleProvider:
    """Minimal streaming client for an OpenAI-compatible chat-completions API."""

    supports_research = False

    def __init__(
        self,
        config: AIProviderConfig,
        opener: Callable = urlopen,
    ):
        self.config = config
        self._opener = opener

    def build_payload(self, messages: Iterable[dict]) -> dict:
        return {
            "model": self.config.model,
            "messages": list(messages),
            "stream": True,
        }

    def stream(
        self,
        messages: Iterable[dict],
        cancelled: Callable[[], bool] = lambda: False,
    ) -> Iterator[str]:
        body = json.dumps(self.build_payload(messages)).encode("utf-8")
        request = Request(
            self.config.endpoint,
            data=body,
            method="POST",
            headers={
                "Authorization": f"Bearer {self.config.api_key}",
                "Content-Type": "application/json",
                "Accept": "text/event-stream",
            },
        )

        try:
            with self._opener(request, timeout=self.config.timeout_seconds) as response:
                for raw_line in response:
                    if cancelled():
                        return
                    if not raw_line:
                        continue
                    line = raw_line.decode("utf-8", errors="replace").strip()
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        return
                    try:
                        event = json.loads(data)
                    except json.JSONDecodeError:
                        continue
                    choices = event.get("choices") or []
                    if not choices:
                        continue
                    delta = choices[0].get("delta") or {}
                    content = delta.get("content")
                    if content:
                        yield content
        except HTTPError as e:
            detail = e.read(2048).decode("utf-8", errors="replace").strip()
            suffix = f": {detail}" if detail else ""
            raise AIProviderError(f"Provider returned HTTP {e.code}{suffix}") from e
        except (OSError, TimeoutError, URLError) as e:
            raise AIProviderError(f"Provider request failed: {e}") from e
