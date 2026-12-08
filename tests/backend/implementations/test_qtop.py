from unittest.mock import MagicMock

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QKeyEvent

from kvm_serial.backend.implementations.qtop import QtOp


def make_op():
    op = QtOp.__new__(QtOp)
    op.layout = "en_US"
    op.modifier_map = {}
    op.hid_serial_out = MagicMock()
    return op


def test_ctrl_letter_uses_physical_letter_key_when_qt_returns_control_character():
    op = make_op()
    ctrl_press = QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Control, Qt.ControlModifier)
    letter_press = QKeyEvent(
        QKeyEvent.Type.KeyPress,
        Qt.Key.Key_C,
        Qt.ControlModifier,
        "\x03",
    )

    op.parse_key(ctrl_press)
    op.parse_key(letter_press)

    assert op.hid_serial_out.send_scancode.call_args.args[0] == bytes(
        [0x01, 0x00, 0x06, 0, 0, 0, 0, 0]
    )


def test_super_key_maps_to_left_gui_modifier():
    op = make_op()

    op.parse_key(QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Super_L, Qt.MetaModifier))

    assert op.hid_serial_out.send_scancode.call_args.args[0] == bytes([0x08, 0, 0, 0, 0, 0, 0, 0])


def test_ctrl_press_is_sent_immediately():
    op = make_op()

    op.parse_key(QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Control, Qt.ControlModifier))

    assert op.hid_serial_out.send_scancode.call_args.args[0] == bytes([0x01, 0, 0, 0, 0, 0, 0, 0])
    assert Qt.Key.Key_Control in op.modifier_map

    op.parse_key(
        QKeyEvent(
            QKeyEvent.Type.KeyPress,
            Qt.Key.Key_C,
            Qt.ControlModifier,
            "\x03",
        )
    )
    assert op.hid_serial_out.send_scancode.call_args.args[0] == bytes(
        [0x01, 0x00, 0x06, 0, 0, 0, 0, 0]
    )


def test_backtab_maps_to_hid_tab():
    op = make_op()

    op.parse_key(
        QKeyEvent(
            QKeyEvent.Type.KeyPress,
            Qt.Key.Key_Shift,
            Qt.KeyboardModifier.ShiftModifier,
        )
    )
    op.parse_key(
        QKeyEvent(
            QKeyEvent.Type.KeyPress,
            Qt.Key.Key_Backtab,
            Qt.KeyboardModifier.ShiftModifier,
        )
    )

    assert op.hid_serial_out.send_scancode.call_args.args[0] == bytes(
        [0x02, 0, 0x2B, 0, 0, 0, 0, 0]
    )


def test_release_all_clears_modifiers_and_sends_empty_report():
    op = make_op()
    op.modifier_map[Qt.Key.Key_Control] = bytes([0x01, 0, 0, 0, 0, 0, 0, 0])

    op.release_all()

    assert op.modifier_map == {}
    op.hid_serial_out.send_scancode.assert_called_once_with(bytes(8))


def test_release_all_does_not_write_after_serial_port_closes():
    op = make_op()
    op.serial_port = MagicMock()
    op.serial_port.is_open = False
    op.modifier_map[Qt.Key.Key_Control] = bytes([0x01, 0, 0, 0, 0, 0, 0, 0])

    op.release_all()

    assert op.modifier_map == {}
    op.hid_serial_out.send_scancode.assert_not_called()
