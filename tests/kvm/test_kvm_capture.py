from unittest.mock import ANY, MagicMock, patch

from kvm_serial.capture import CaptureRegion
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QKeyEvent
from test_kvm_base import KVMTestBase


class TestKVMCapture(KVMTestBase):
    def test_full_frame_capture_previews_native_pixmap(self):
        app = self.create_kvm_app()
        pixmap = MagicMock()
        pixmap.isNull.return_value = False
        app._grab_video_frame = MagicMock(return_value=pixmap)
        app._show_capture_preview = MagicMock()

        app._capture_full_frame()

        app._show_capture_preview.assert_called_once_with(pixmap)

    def test_region_selection_suspends_hid_and_releases_keys(self):
        app = self.create_kvm_app()
        app.keyboard_var = True
        app.keyboard_op = MagicMock()

        with (
            patch.object(app.video_view, "start_selection") as start,
            patch.object(app.video_view, "setFocus"),
        ):
            app._start_capture_selection()

        start.assert_called_once()
        app.keyboard_op.release_all.assert_called_once()
        self.assertFalse(app.keyboard_var)

    def test_selected_region_is_cropped_in_source_pixels(self):
        app = self.create_kvm_app()
        pixmap = MagicMock()
        pixmap.isNull.return_value = False
        pixmap.width.return_value = 1920
        pixmap.height.return_value = 1080
        cropped = MagicMock()
        pixmap.copy.return_value = cropped
        app._grab_video_frame = MagicMock(return_value=pixmap)
        app._show_capture_preview = MagicMock()
        app._end_capture_selection = MagicMock()

        app._capture_selected_region(500.5, 200.1, 100.2, 900.9)

        pixmap.copy.assert_called_once_with(100, 200, 401, 701)
        app._show_capture_preview.assert_called_once_with(
            cropped,
            CaptureRegion(x=100, y=200, width=401, height=701),
        )
        app._end_capture_selection.assert_called_once()

    def test_capture_hotkeys_are_registered(self):
        app = self.create_kvm_app()

        app.capture_action.setShortcut.assert_any_call("Ctrl+Alt+C")
        app.select_region_action.setShortcut.assert_any_call("Ctrl+Alt+R")
        app.release_mouse_action.setShortcuts.assert_called_once_with(["Ctrl+Alt+A", "Ctrl+Alt+M"])

    def test_capture_hotkey_is_not_forwarded_to_target(self):
        app = self.create_kvm_app()
        app.keyboard_var = True
        app.keyboard_op = MagicMock()
        app._capture_full_frame = MagicMock()
        event = MagicMock(spec=QKeyEvent)
        event.key.return_value = Qt.Key.Key_C
        event.modifiers.return_value = (
            Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier
        )

        app.keyPressEvent(event)

        app._capture_full_frame.assert_called_once()
        app.keyboard_op.parse_key.assert_not_called()
        event.accept.assert_called_once()

    def test_mouse_reconnects_only_near_parked_position(self):
        app = self.create_kvm_app()
        app.mouse_op = MagicMock()
        app._camera_resolution = MagicMock(return_value=(1920, 1080))
        app.mouse_var = True
        app.pos_x = 100
        app.pos_y = 200

        app._suspend_mouse_passthrough()

        self.assertTrue(app.mouse_passthrough_suspended)
        app.mouse_op.on_click.assert_any_call(100, 200, ANY, False)
        app.video_view.show_parked_marker.assert_called_with(
            100,
            200,
            app.mouse_reconnect_radius,
        )

        app._on_mouse_move(105, 205)
        self.assertTrue(app.mouse_passthrough_suspended)
        app.mouse_op.on_move.assert_not_called()

        app._on_mouse_move(200, 300)
        self.assertTrue(app.mouse_passthrough_suspended)
        app.mouse_op.on_move.assert_not_called()

        app._on_mouse_move(110, 210)
        self.assertFalse(app.mouse_passthrough_suspended)
        app.mouse_op.on_move.assert_called_once()

    def test_repeated_parking_still_releases_target_modifiers(self):
        app = self.create_kvm_app()
        app.keyboard_op = MagicMock()
        app.mouse_passthrough_suspended = True

        app._suspend_mouse_passthrough()

        app.keyboard_op.release_all.assert_called_once()

    def test_click_and_wheel_are_ignored_while_mouse_is_parked(self):
        app = self.create_kvm_app()
        app.mouse_op = MagicMock()
        app.mouse_passthrough_suspended = True
        event = MagicMock()

        app._on_mouse_click(100, 100, "LEFT", True)
        app.wheelEvent(event)

        app.mouse_op.on_click.assert_not_called()
        app.mouse_op.on_scroll.assert_not_called()
        event.ignore.assert_called_once()

    def test_out_of_bounds_scene_point_does_not_replace_last_target_position(self):
        app = self.create_kvm_app()
        app.mouse_op = MagicMock()
        app._camera_resolution = MagicMock(return_value=(1920, 1080))
        app.pos_x = 900
        app.pos_y = 500
        app.mouse_var = True

        app._on_mouse_move(700, -120)

        self.assertEqual((app.pos_x, app.pos_y), (900, 500))
        app.mouse_op.on_move.assert_not_called()
