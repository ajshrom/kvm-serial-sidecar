import base64
import json
import os
from types import SimpleNamespace

import pytest

from kvm_serial.ai import (
    AIProviderConfig,
    AIProviderError,
    Conversation,
    OpenAICompatibleProvider,
    load_dotenv,
)


def test_config_requires_model_and_key(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("KVM_AI_MODEL", raising=False)
    monkeypatch.delenv("KVM_AI_API_KEY", raising=False)

    with pytest.raises(AIProviderError, match="KVM_AI_MODEL"):
        AIProviderConfig.from_environment()


def test_config_reads_endpoint_model_key_and_timeout(monkeypatch):
    monkeypatch.setenv("KVM_AI_ENDPOINT", "https://example.invalid/chat")
    monkeypatch.setenv("KVM_AI_MODEL", "vision-test")
    monkeypatch.setenv("KVM_AI_API_KEY", "secret-test-key")
    monkeypatch.setenv("KVM_AI_TIMEOUT_SECONDS", "45")

    config = AIProviderConfig.from_environment()

    assert config.endpoint == "https://example.invalid/chat"
    assert config.model == "vision-test"
    assert config.api_key == "secret-test-key"
    assert config.timeout_seconds == 45


def test_dotenv_loads_missing_values_without_overriding_environment(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text("KVM_AI_MODEL='from-file'\nKVM_AI_API_KEY=from-file\n")
    monkeypatch.setenv("KVM_AI_MODEL", "from-environment")
    monkeypatch.delenv("KVM_AI_API_KEY", raising=False)

    load_dotenv(env_file)

    assert os.environ["KVM_AI_MODEL"] == "from-environment"
    assert os.environ["KVM_AI_API_KEY"] == "from-file"


def test_conversation_keeps_multiple_images_and_system_prompt():
    conversation = Conversation(system_prompt="Follow the task.")
    conversation.add_user("first", b"old-image")
    conversation.add_user("second", b"new-image")

    messages = conversation.api_messages()

    assert messages[0] == {"role": "system", "content": "Follow the task."}
    first_image = messages[1]["content"][1]["image_url"]["url"]
    second_image = messages[2]["content"][1]["image_url"]["url"]
    assert first_image.endswith(base64.b64encode(b"old-image").decode("ascii"))
    assert second_image.endswith(base64.b64encode(b"new-image").decode("ascii"))


def test_conversation_caps_number_of_images():
    conversation = Conversation(max_images=2)
    for index in range(3):
        conversation.add_user(f"capture-{index}", str(index).encode())

    assert [message.text for message in conversation.messages] == ["capture-1", "capture-2"]


def test_conversation_reorders_and_deletes_capture_messages():
    conversation = Conversation()
    conversation.add_user("capture-a", b"a")
    conversation.add_user("between")
    conversation.add_user("capture-b", b"b")
    conversation.add_user("capture-c", b"c")

    conversation.move_image(3, -1)
    conversation.delete_image(0)

    assert [(message.text, message.image_png) for message in conversation.messages] == [
        ("between", None),
        ("capture-c", b"c"),
        ("capture-b", b"b"),
    ]


def test_conversation_bounds_messages_and_text():
    conversation = Conversation(max_messages=3, max_text_characters=7)
    conversation.add_user("12345")
    conversation.add_assistant("67890")
    conversation.add_user("abc")

    assert [message.text for message in conversation.messages] == ["abc"]


class FakeResponse:
    def __init__(self, lines):
        self.lines = lines

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def __iter__(self):
        return iter(self.lines)


def test_provider_streams_sse_and_builds_multimodal_request():
    captured = SimpleNamespace(request=None, timeout=None)

    def opener(request, timeout):
        captured.request = request
        captured.timeout = timeout
        return FakeResponse(
            [
                b'data: {"choices":[{"delta":{"content":"Hello"}}]}\n',
                b'data: {"choices":[{"delta":{"content":" world"}}]}\n',
                b"data: [DONE]\n",
            ]
        )

    config = AIProviderConfig("https://example.invalid/chat", "model-x", "key", 12)
    provider = OpenAICompatibleProvider(config, opener=opener)
    messages = [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "Describe this"},
                {
                    "type": "image_url",
                    "image_url": {"url": "data:image/png;base64,aW1hZ2U="},
                },
            ],
        }
    ]

    assert list(provider.stream(messages)) == ["Hello", " world"]
    payload = json.loads(captured.request.data)
    assert payload == {"model": "model-x", "messages": messages, "stream": True}
    assert captured.request.full_url == "https://example.invalid/chat"
    assert captured.request.headers["Authorization"] == "Bearer key"
    assert captured.timeout == 12


def test_provider_honours_cancellation_without_parsing_more_chunks():
    cancelled = iter([False, True])
    provider = OpenAICompatibleProvider(
        AIProviderConfig("https://example.invalid/chat", "model-x", "key"),
        opener=lambda *_args, **_kwargs: FakeResponse(
            [
                b'data: {"choices":[{"delta":{"content":"first"}}]}\n',
                b'data: {"choices":[{"delta":{"content":"second"}}]}\n',
            ]
        ),
    )

    chunks = list(provider.stream([], cancelled=lambda: next(cancelled)))

    assert chunks == ["first"]
