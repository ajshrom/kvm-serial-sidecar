from kvm_serial.ai import Conversation
from kvm_serial.ai_session import load_session, save_html, save_session


def test_session_round_trip_preserves_partial_response_and_images(tmp_path):
    path = tmp_path / ".kvm-chat-session.json"
    conversation = Conversation(system_prompt="Stay safe.")
    conversation.add_user("capture", b"\x89PNG")
    conversation.add_assistant("complete")

    save_session(path, conversation.system_prompt, conversation.messages, "partial")
    restored = load_session(path)

    assert restored.system_prompt == "Stay safe."
    assert restored.messages[0].image_png == b"\x89PNG"
    assert restored.messages[-2].text == "complete"
    assert restored.messages[-1].text == "partial"
    assert (path.stat().st_mode & 0o777) == 0o600


def test_html_export_embeds_captured_image(tmp_path):
    path = tmp_path / "chat.html"
    conversation = Conversation()
    conversation.add_user("capture", b"image-bytes")

    save_html(path, "system", conversation.messages)
    exported = path.read_text()

    assert "data:image/png;base64,aW1hZ2UtYnl0ZXM=" in exported
    assert "capture" in exported
