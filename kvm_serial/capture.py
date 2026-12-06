"""Native-video capture geometry and preview state."""

from dataclasses import dataclass
from datetime import datetime, timezone
import math
from typing import Optional

from PyQt5.QtCore import QBuffer, QIODevice, Qt
from PyQt5.QtGui import QPixmap
from PyQt5.QtWidgets import QApplication, QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout


@dataclass(frozen=True)
class CaptureRegion:
    x: int
    y: int
    width: int
    height: int


@dataclass(frozen=True)
class CaptureAttachment:
    image: QPixmap
    region: Optional[CaptureRegion]
    captured_at: datetime

    @property
    def is_full_frame(self) -> bool:
        return self.region is None

    def to_png_bytes(self) -> bytes:
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        try:
            if not self.image.save(buffer, "PNG"):
                raise ValueError("Failed to encode capture as PNG")
            return bytes(buffer.data())
        finally:
            buffer.close()


def viewport_to_source_point(
    x: float,
    y: float,
    viewport_width: int,
    viewport_height: int,
    source_width: int,
    source_height: int,
) -> tuple[float, float]:
    """Map a point in a letterboxed viewport to source-frame coordinates."""
    if min(viewport_width, viewport_height, source_width, source_height) <= 0:
        raise ValueError("Viewport and source dimensions must be positive")

    scale = min(viewport_width / source_width, viewport_height / source_height)
    rendered_width = source_width * scale
    rendered_height = source_height * scale
    left = (viewport_width - rendered_width) / 2
    top = (viewport_height - rendered_height) / 2

    source_x = max(0.0, min(source_width, (x - left) / scale))
    source_y = max(0.0, min(source_height, (y - top) / scale))
    return source_x, source_y


def normalize_capture_region(
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    source_width: int,
    source_height: int,
) -> Optional[CaptureRegion]:
    """Clamp and round a scene-space selection into valid source pixels."""
    if source_width <= 0 or source_height <= 0:
        raise ValueError("Source dimensions must be positive")

    left = max(0, min(source_width, math.floor(min(x1, x2))))
    top = max(0, min(source_height, math.floor(min(y1, y2))))
    right = max(0, min(source_width, math.ceil(max(x1, x2))))
    bottom = max(0, min(source_height, math.ceil(max(y1, y2))))
    if right <= left or bottom <= top:
        return None
    return CaptureRegion(left, top, right - left, bottom - top)


def new_capture_attachment(
    image: QPixmap, region: Optional[CaptureRegion] = None
) -> CaptureAttachment:
    if image.isNull():
        raise ValueError("Cannot attach an empty capture")
    return CaptureAttachment(
        image=image.copy(), region=region, captured_at=datetime.now(timezone.utc)
    )


class CapturePreviewDialog(QDialog):
    """Preview the exact pixels that a later cloud request would attach."""

    def __init__(self, attachment: CaptureAttachment, parent=None):
        super().__init__(parent)
        self.attachment = attachment
        self.setWindowTitle("Capture Preview")
        self.setModal(False)

        layout = QVBoxLayout(self)
        image_label = QLabel(self)
        preview = attachment.image.scaled(
            960,
            640,
            aspectRatioMode=Qt.AspectRatioMode.KeepAspectRatio,
            transformMode=Qt.TransformationMode.SmoothTransformation,
        )
        image_label.setPixmap(preview)
        image_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(image_label)

        region = attachment.region
        capture_type = "Full frame" if region is None else "Selected region"
        size = f"{attachment.image.width()}x{attachment.image.height()}"
        detail = QLabel(
            f"{capture_type}: {size} pixels. "
            f"Captured {attachment.captured_at.astimezone().strftime('%Y-%m-%d %H:%M:%S %Z')}",
            self,
        )
        layout.addWidget(detail)

        buttons = QHBoxLayout()
        copy_button = QPushButton("Copy to Clipboard", self)
        copy_button.clicked.connect(self._copy_to_clipboard)
        close_button = QPushButton("Close", self)
        close_button.clicked.connect(self.close)
        buttons.addWidget(copy_button)
        buttons.addWidget(close_button)
        layout.addLayout(buttons)

    def _copy_to_clipboard(self):
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setPixmap(self.attachment.image)
