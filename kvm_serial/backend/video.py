#!/usr/bin/env python
"""Qt-based video capture for KVM Serial.

Replaces the previous OpenCV implementation. Enumeration and capture both go
through QtMultimedia (QCamera / QCameraInfo), which wraps AVFoundation on
macOS, DirectShow on Windows, and V4L2 on Linux. Because the same Qt object
both enumerates and opens a device, the platform-specific introspection layer
that previously lived in utils/resolution_probe.py is no longer needed.
"""

from dataclasses import dataclass
from typing import List, Optional, Tuple
import errno
import fcntl
import logging
import os
import struct
import sys

logger = logging.getLogger(__name__)

try:
    from PyQt5.QtCore import QEventLoop, QTimer
    from PyQt5.QtMultimedia import QCamera, QCameraInfo
except ImportError as e:  # pragma: no cover - environment-specific
    raise ImportError(
        "PyQt5 QtMultimedia is required for video capture. "
        "On Debian/Ubuntu, install with: "
        "apt install python3-pyqt5.qtmultimedia libqt5multimedia5-plugins"
    ) from e


# Maximum time to wait for QCamera.load() to populate supported settings.
# load() is documented as asynchronous; in practice AVFoundation/DirectShow
# return synchronously, but the GStreamer camerabin backend Qt5 uses on Linux
# returns while still in LoadingStatus, with supportedViewfinderSettings()
# empty until LoadedStatus arrives a few milliseconds later (see #47).
PROBE_TIMEOUT_MS = 2000

V4L2_BUF_TYPE_VIDEO_CAPTURE = 1
V4L2_FRMSIZE_TYPE_DISCRETE = 1
V4L2_FRMSIZE_TYPE_CONTINUOUS = 2
V4L2_FRMSIZE_TYPE_STEPWISE = 3

_V4L2_FMtdesc = struct.Struct("=III32sII3I")
_V4L2_FRMSIZEENUM = struct.Struct("=11I")

_IOC_READ = 2
_IOC_WRITE = 1


def _ioc(direction: int, ioctl_type: int, number: int, size: int) -> int:
    """Build a Linux ioctl request without depending on v4l2-ctl."""
    return (direction << 30) | (size << 16) | (ioctl_type << 8) | number


VIDIOC_ENUM_FMT = _ioc(_IOC_READ | _IOC_WRITE, ord("V"), 2, _V4L2_FMtdesc.size)
VIDIOC_ENUM_FRAMESIZES = _ioc(_IOC_READ | _IOC_WRITE, ord("V"), 74, _V4L2_FRMSIZEENUM.size)

COMMON_CAPTURE_RESOLUTIONS = (
    (640, 480),
    (800, 600),
    (1024, 768),
    (1280, 720),
    (1280, 800),
    (1366, 768),
    (1440, 900),
    (1600, 900),
    (1600, 1200),
    (1920, 1080),
    (1920, 1200),
    (2048, 1152),
    (2560, 1440),
    (2560, 1600),
    (3840, 2160),
)


class CaptureDeviceException(Exception):
    pass


def _v4l2_fallback_resolutions(device_path: str) -> List[Tuple[int, int]]:
    """Return practical resolutions for Linux V4L2 continuous frame-size ranges.

    Some capture cards expose continuous or stepwise sizes. Qt/GStreamer can use
    those sizes but does not include individual entries in
    supportedViewfinderSettings(), leaving the GUI with no resolution choices.
    """
    if sys.platform != "linux" or not device_path.startswith("/dev/video"):
        return []

    try:
        fd = os.open(device_path, os.O_RDONLY | os.O_NONBLOCK)
    except OSError as e:
        logger.debug("Could not open %s for V4L2 frame-size probing: %s", device_path, e)
        return []

    resolutions: set[Tuple[int, int]] = set()
    try:
        format_index = 0
        while True:
            descriptor = bytearray(
                _V4L2_FMtdesc.pack(
                    format_index,
                    V4L2_BUF_TYPE_VIDEO_CAPTURE,
                    0,
                    b"",
                    0,
                    0,
                    0,
                    0,
                    0,
                )
            )
            try:
                fcntl.ioctl(fd, VIDIOC_ENUM_FMT, descriptor, True)
            except OSError as e:
                if e.errno in (errno.EINVAL, errno.ENOTTY):
                    break
                raise

            _, buffer_type, _, _, pixel_format, _, _, _, _ = _V4L2_FMtdesc.unpack(descriptor)
            format_index += 1
            if buffer_type != V4L2_BUF_TYPE_VIDEO_CAPTURE:
                continue

            frame_index = 0
            while True:
                frame_size = bytearray(
                    _V4L2_FRMSIZEENUM.pack(frame_index, pixel_format, 0, 0, 0, 0, 0, 0, 0, 0, 0)
                )
                try:
                    fcntl.ioctl(fd, VIDIOC_ENUM_FRAMESIZES, frame_size, True)
                except OSError as e:
                    if e.errno in (errno.EINVAL, errno.ENOTTY):
                        break
                    raise

                values = _V4L2_FRMSIZEENUM.unpack(frame_size)
                frame_type = values[2]
                dimensions = values[3:9]
                frame_index += 1

                if frame_type == V4L2_FRMSIZE_TYPE_DISCRETE:
                    resolutions.add((dimensions[0], dimensions[1]))
                    continue
                if frame_type not in (
                    V4L2_FRMSIZE_TYPE_CONTINUOUS,
                    V4L2_FRMSIZE_TYPE_STEPWISE,
                ):
                    continue

                (
                    min_width,
                    max_width,
                    step_width,
                    min_height,
                    max_height,
                    step_height,
                ) = dimensions
                step_width = max(step_width, 1)
                step_height = max(step_height, 1)

                candidates = COMMON_CAPTURE_RESOLUTIONS + (
                    (min_width, min_height),
                    (max_width, max_height),
                )
                for width, height in candidates:
                    if (
                        min_width <= width <= max_width
                        and min_height <= height <= max_height
                        and (width - min_width) % step_width == 0
                        and (height - min_height) % step_height == 0
                    ):
                        resolutions.add((width, height))
    except OSError as e:
        logger.debug("V4L2 frame-size probing failed for %s: %s", device_path, e)
    finally:
        os.close(fd)

    return sorted(resolutions, key=lambda wh: (wh[0] * wh[1], wh[0]), reverse=True)


@dataclass
class CameraProperties:
    """Capabilities of a camera device.

    Derived from QCameraInfo + QCamera.supportedViewfinderSettings(). The live
    QCameraInfo is retained so the GUI can pass it to QCamera() when opening.

    `index` is the position in the enumerated list; it has no relationship to
    any platform-native device index (that abstraction is a thing of the past
    now that Qt is both enumerator and opener).
    """

    index: int
    name: str
    unique_id: str
    width: int
    height: int
    fps: int
    resolutions: List[Tuple[int, int]]
    default_resolution: Tuple[int, int]
    info: Optional[QCameraInfo] = None

    def __getitem__(self, key):
        return getattr(self, key)

    def __str__(self) -> str:
        return self.name  # f"{self.name} ({self.width}x{self.height}@{self.fps}fps)"


def wait_for_loaded(cam: QCamera, timeout_ms: int = PROBE_TIMEOUT_MS) -> bool:
    """Spin a local event loop until the camera reaches LoadedStatus or times out.

    Call after cam.load(). Returns True once the camera is loaded. Returns False
    straight away if it is already UnavailableStatus (e.g. the backend plugin is
    missing), and stops waiting early on any status change that ends loading
    (Unavailable, or Unloading/Unloaded when the camera is torn down mid-load),
    so the GUI is not blocked for the full timeout when loading cannot succeed.
    """
    if cam.status() == QCamera.LoadedStatus:
        return True
    if cam.status() == QCamera.UnavailableStatus:
        return False

    loop = QEventLoop()
    timer = QTimer()
    timer.setSingleShot(True)
    timer.timeout.connect(loop.quit)

    def _on_status(status):
        if status != QCamera.LoadingStatus:
            loop.quit()

    cam.statusChanged.connect(_on_status)
    timer.start(timeout_ms)
    loop.exec_()
    cam.statusChanged.disconnect(_on_status)
    return cam.status() == QCamera.LoadedStatus


def _probe_camera(info: QCameraInfo, index: int) -> CameraProperties:
    """Load a camera in viewfinder-only mode to read its capabilities."""
    cam = QCamera(info)
    cam.load()
    if not wait_for_loaded(cam):
        logger.warning(
            "Camera %d (%s) did not reach LoadedStatus within %dms; "
            "capabilities may be incomplete",
            index,
            info.description(),
            PROBE_TIMEOUT_MS,
        )

    settings_list = cam.supportedViewfinderSettings()
    seen: set = set()
    resolutions: List[Tuple[int, int]] = []
    max_fps = 0
    for s in settings_list:
        size = s.resolution()
        wh = (size.width(), size.height())
        if wh[0] > 0 and wh[1] > 0 and wh not in seen:
            seen.add(wh)
            resolutions.append(wh)
        fps = int(s.maximumFrameRate())
        if fps > max_fps:
            max_fps = fps

    # Sort by pixel count so the menu shows largest-first below "Use Default".
    resolutions.sort(key=lambda wh: (wh[0] * wh[1], wh[0]), reverse=True)

    current = cam.viewfinderSettings()
    current_size = current.resolution()
    if current_size.isValid() and current_size.width() > 0:
        default_res = (current_size.width(), current_size.height())
    elif resolutions:
        default_res = resolutions[0]
    else:
        default_res = (0, 0)

    cam.unload()

    # Only include default_res as a fallback when it is a valid (non-zero) size.
    # If both supportedViewfinderSettings() and viewfinderSettings() return nothing
    # useful, leave resolutions empty rather than propagating a "0x0" entry into
    # the GUI where it would appear as a selectable option and later be passed to
    # QCameraViewfinderSettings.setResolution(0, 0).
    if not resolutions and default_res[0] > 0:
        resolutions = [default_res]

    if not settings_list:
        fallback = _v4l2_fallback_resolutions(info.deviceName())
        if fallback:
            logger.info(
                "Qt reported no discrete resolutions for %s; using %d V4L2 "
                "continuous/stepwise presets",
                info.description(),
                len(fallback),
            )
            resolutions = sorted(
                set(resolutions) | set(fallback),
                key=lambda wh: (wh[0] * wh[1], wh[0]),
                reverse=True,
            )

    return CameraProperties(
        index=index,
        name=info.description() or info.deviceName() or f"Camera {index}",
        unique_id=info.deviceName() or str(index),
        width=default_res[0],
        height=default_res[1],
        fps=max_fps,
        resolutions=resolutions,
        default_resolution=default_res,
        info=info,
    )


def enumerate_cameras() -> List[CameraProperties]:
    """Return a CameraProperties list for every camera QtMultimedia can see.

    Requires a running QCoreApplication (or QApplication). Safe to call from
    the main GUI thread; QCamera signals will be delivered via the local event
    loop spun by wait_for_loaded.
    """
    infos = QCameraInfo.availableCameras()
    cameras: List[CameraProperties] = []
    for i, info in enumerate(infos):
        try:
            cameras.append(_probe_camera(info, i))
        except Exception as e:  # pragma: no cover - defensive
            logger.warning("Failed to probe camera %d (%s): %s", i, info.description(), e)
    logger.info("Found %d cameras via QtMultimedia.", len(cameras))
    logger.debug(cameras)
    return cameras


class CaptureDevice:
    """Backwards-compatible namespace exposing the enumeration entrypoint.

    The previous class wrapped cv2.VideoCapture and ran a frame-capture loop in
    a worker thread. Under Qt, the camera is a QObject owned by the GUI thread
    that streams directly into a QGraphicsVideoItem, so there is no per-instance
    state to hold here.
    """

    @staticmethod
    def getCameras() -> List[CameraProperties]:
        return enumerate_cameras()
