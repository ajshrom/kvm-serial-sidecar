from unittest.mock import MagicMock, patch

from kvm_serial.capture import CaptureRegion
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
