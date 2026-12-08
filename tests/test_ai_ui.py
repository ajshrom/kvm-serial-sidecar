from unittest.mock import MagicMock

from PyQt5.QtCore import QEvent, Qt
from PyQt5.QtGui import QWheelEvent
from PyQt5.QtWidgets import QApplication, QPushButton, QTextBrowser

from kvm_serial.ai_ui import AISidebar
from kvm_serial.ai_session import save_session, session_path


def make_sidebar(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    app = QApplication.instance() or QApplication([])
    sidebar = AISidebar()
    return app, sidebar


def test_capture_cards_expose_reorder_and_delete_controls(tmp_path, monkeypatch):
    _app, sidebar = make_sidebar(tmp_path, monkeypatch)
    sidebar.conversation.add_user("first", b"first")
    sidebar.conversation.add_user("second", b"second")

    sidebar._render_chat()

    controls = sidebar.chat_container.findChildren(QPushButton)
    assert sum(button.text() == "Move up" for button in controls) == 2
    assert sum(button.text() == "Move down" for button in controls) == 2
    assert sum(button.text() == "Delete" for button in controls) == 2


def test_save_replaces_clear_in_footer(tmp_path, monkeypatch):
    _app, sidebar = make_sidebar(tmp_path, monkeypatch)

    labels = [button.text() for button in sidebar.findChildren(QPushButton)]

    assert "Save Chat" in labels
    assert "Clear" not in labels


def test_sidebar_restores_crash_saved_conversation(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    from kvm_serial.ai import Conversation

    conversation = Conversation(system_prompt="restored prompt")
    conversation.add_user("last message", b"image")
    save_session(session_path(), conversation.system_prompt, conversation.messages, "partial reply")

    _app, sidebar = make_sidebar(tmp_path, monkeypatch)

    assert sidebar.system_prompt.toPlainText() == "restored prompt"
    assert [message.text for message in sidebar.conversation.messages] == [
        "last message",
        "partial reply",
    ]


def test_image_card_delete_and_reorder_update_provider_order(tmp_path, monkeypatch):
    _app, sidebar = make_sidebar(tmp_path, monkeypatch)
    sidebar.conversation.add_user("first", b"first")
    sidebar.conversation.add_user("second", b"second")

    sidebar._move_image(1, -1)
    assert [message.text for message in sidebar.conversation.messages] == ["second", "first"]
    sidebar._delete_image(0)
    assert [message.text for message in sidebar.conversation.messages] == ["first"]


def test_ctrl_wheel_changes_chat_font_without_changing_non_ctrl_wheel(tmp_path, monkeypatch):
    _app, sidebar = make_sidebar(tmp_path, monkeypatch)
    initial = sidebar.chat_font_size
    event = MagicMock(spec=QWheelEvent)
    event.type.return_value = QEvent.Type.Wheel
    event.modifiers.return_value = Qt.KeyboardModifier.ControlModifier
    event.angleDelta.return_value.y.return_value = 120

    handled = sidebar.eventFilter(sidebar.chat_scroll, event)

    assert handled is True
    assert sidebar.chat_font_size == initial + 1
    event.accept.assert_called_once()

    event.reset_mock()
    event.modifiers.return_value = Qt.KeyboardModifier.NoModifier
    assert sidebar.eventFilter(sidebar.chat_scroll, event) is False


def test_streaming_updates_only_pending_card(tmp_path, monkeypatch):
    _app, sidebar = make_sidebar(tmp_path, monkeypatch)
    browser = QTextBrowser(sidebar)
    sidebar.streaming_browser = browser
    sidebar.response_text = "```python\nprint('hi')"
    sidebar.rendered_response_length = 0

    render_chat = MagicMock()
    with monkeypatch.context() as patch_context:
        patch_context.setattr(sidebar, "_render_chat", render_chat)
        sidebar._render_streaming_response()

        render_chat.assert_not_called()
    assert "print('hi')" in browser.toPlainText()
