from unittest.mock import MagicMock

from PyQt5.QtCore import QEvent, QPointF, Qt
from PyQt5.QtGui import QMouseEvent, QWheelEvent
from PyQt5.QtWidgets import QApplication, QGraphicsScene, QPushButton

from kvm_serial.ai_ui import AISidebar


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


def test_double_click_emits_second_mouse_press():
    from kvm_serial.kvm import VideoGraphicsView

    app = QApplication.instance() or QApplication([])
    view = VideoGraphicsView(QGraphicsScene())
    presses = []
    view.mousePressed.connect(lambda *args: presses.append(args))
    event = QMouseEvent(
        QEvent.Type.MouseButtonDblClick,
        QPointF(10, 10),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )

    view.mouseDoubleClickEvent(event)

    assert len(presses) == 1
    assert presses[0][2:] == (Qt.MouseButton.LeftButton, True)
