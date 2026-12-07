# Video Subsystem

This document describes the video implementation used by the GUI. kvm-serial captures video through Qt's `QtMultimedia` module. Qt wraps the
three native camera stacks (AVFoundation on macOS, DirectShow on Windows, V4L2
on Linux, reached through GStreamer's `camerabin` and `v4l2src`) behind a single API and delivers frames directly into a
`QGraphicsVideoItem` that lives in the GUI's scene.

## Overview

Video capture is implemented with QtMultimedia end-to-end:

- device enumeration: `QCameraInfo.availableCameras()`
- capability probing: `QCamera(...).supportedViewfinderSettings()`
- active capture: `QCamera(...).setViewfinder(QGraphicsVideoItem)` + `start()`

Relevant code:

- backend enumeration and capability model:
  [kvm_serial/backend/video.py](../kvm_serial/backend/video.py)
- GUI camera lifecycle and rendering:
  [kvm_serial/kvm.py](../kvm_serial/kvm.py)

## Architecture

```text
QCameraInfo.availableCameras()  ─┐
    (device list)                │
                                 ├─►  kvm_serial/backend/video.py
QCamera(info).supportedViewfinder│    enumerate_cameras() → List[CameraProperties]
Settings() (resolutions/fps)    ─┘

kvm_serial/kvm.py
  KVMQtGui._set_camera(camera, width, height):
    QCamera(camera.info)
      .setViewfinder(self.video_item)   # QGraphicsVideoItem in video_scene
      .setViewfinderSettings(...)       # resolution
      .start()                          # Qt streams frames into video_item
```

## Data Model

`CameraProperties` in [kvm_serial/backend/video.py](../kvm_serial/backend/video.py)
stores what the GUI needs to drive menus and opening:

| Field | Type | Source / Meaning |
|---|---|---|
| `index` | `int` | Position in Qt's enumerated list (GUI list index, not OS device index) |
| `name` | `str` | `QCameraInfo.description()` fallback chain |
| `unique_id` | `str` | `QCameraInfo.deviceName()` (or index fallback) |
| `width`, `height` | `int` | Default resolution dimensions used by GUI status/mapping fallbacks |
| `fps` | `int` | Max `maximumFrameRate()` observed across supported viewfinder settings |
| `resolutions` | `List[Tuple[int, int]]` | Unique supported resolutions from `supportedViewfinderSettings()` |
| `default_resolution` | `Tuple[int, int]` | Active/default resolution chosen during probe |
| `info` | `Optional[QCameraInfo]` | Live Qt camera descriptor passed to `QCamera(...)` when opening |

## Enumeration Flow

`enumerate_cameras()` probes each `QCameraInfo` by:

1. creating `QCamera(info)`
2. calling `load()`
3. waiting for loaded state via `wait_for_loaded()`
4. reading `supportedViewfinderSettings()`
5. calling `unload()`

`wait_for_loaded()` spins a local `QEventLoop` with a timeout
(`PROBE_TIMEOUT_MS`, currently 2000 ms). This keeps probing robust when a
backend is slower to report loaded status. AVFoundation and DirectShow load
synchronously, but the GStreamer camerabin backend Qt5 uses on Linux returns
from `load()` while still in `LoadingStatus`, with an empty
`supportedViewfinderSettings()` list. The wait returns immediately if the
camera is already loaded or `UnavailableStatus`, and stops early on any status
change that ends loading.

## GUI Lifecycle

In [kvm_serial/kvm.py](../kvm_serial/kvm.py):

- `__init_video()` creates:
  - `QGraphicsScene`
  - `VideoGraphicsView` (custom subclass)
  - `QGraphicsVideoItem` (`self.video_item`)
- `video_item.nativeSizeChanged` is connected to
  `_on_video_native_size_changed()`

In `__init_timers()`, device initialization is deferred with `QTimer.singleShot`
so menu/device setup runs after the event loop starts.

`_populate_video_devices()` calls `enumerate_cameras()`, then:

1. fills the video menu
2. selects the first camera by default (sets `video_var = 0`) without opening the device
3. populates the resolution menu from cached capabilities for device 0

Actual camera opening is deferred to `_load_settings()`, which is the single
source of truth for applying the saved camera choice and saved resolution via
`_set_camera(...)`. `_load_settings()` sets `video_var` to the saved index,
loads `resolution_var` from settings, then calls `_populate_resolution_menu()`
for the active device — which rebuilds the resolution menu and opens the camera
at the correct resolution in a single `_set_camera(...)` call.

## Opening and Switching Cameras

`_set_camera(camera, width=None, height=None)` in
[kvm_serial/kvm.py](../kvm_serial/kvm.py):

1. stops/unloads any previously active `self.qcamera`
2. creates a new `QCamera(camera.info)`
3. attaches sink: `setViewfinder(self.video_item)`
4. calls `load()` and waits for loaded state via `wait_for_loaded()`, so
   `supportedViewfinderSettings()` is populated before a format is picked
5. optionally applies resolution via `QCameraViewfinderSettings`
6. starts capture with `start()`

The wait spins a nested event loop, so a menu action can call `_set_camera(...)`
again before the first call finishes. The outer call then finds that
`self.qcamera` has been replaced and returns without touching or starting the
newer camera.

Errors from Qt camera initialization are routed to
`_on_camera_initialization_error()` via `self.qcamera.error.connect(...)`.

## Resolution Behavior

- The resolution menu is built from `CameraProperties.resolutions`
  (`_populate_resolution_menu`).
- `resolution_var` stores the selected override as `WIDTHxHEIGHT`.
- If saved/selected resolution is unsupported for a newly selected camera,
  code falls back to that camera's default resolution and resets menu state.

On Linux, a V4L2 device may advertise a continuous or stepwise frame-size
range. QtMultimedia/GStreamer can capture a size from that range but does not
always enumerate individual choices in `supportedViewfinderSettings()`.
When this occurs, `kvm_serial/backend/video.py` reads the V4L2 frame-size
capabilities and adds a bounded set of common resolutions within the
advertised range. The selected size is then passed to QCamera without an
unverified pixel-format override, allowing GStreamer to negotiate the
driver-supported format.

## Native Size and Coordinate Mapping

`_on_video_native_size_changed()` updates `video_item` size and scene rect when
the first decoded frame reports its real dimensions.

Mouse coordinate mapping and status reporting rely on `_camera_resolution()`,
which prefers `video_item.nativeSize()` and falls back to camera/default values.

## Screenshot Path

`_grab_video_frame()` captures the current video by rendering the scene into a
`QPixmap` at native video size when available.

If native size is not available yet (for example, very early startup), it
falls back to `video_view.grab()`.

## AI Capture Attachments

The Edit menu also provides:

- **Capture Full Frame for AI** (`Ctrl+Alt+C`): captures the current native
  video frame and appends it inline to the AI conversation.
- **Select Region for AI** (`Ctrl+Alt+R`): suspends target HID input and allows
  a rectangle to be dragged over the KVM image. Escape cancels selection and
  releases capture.

Selection coordinates are based on the native `QGraphicsScene` space, with
clamping for source-frame pixel bounds. The selection overlay is hidden before
the video item is rendered, so overlay pixels and other desktop UI are never
included in the inline capture. Captures remain in bounded in-memory
conversation history until the conversation is cleared or the application
exits; they are not uploaded automatically.

Captured images have inline move and delete controls while they remain pending
in the chat. The current conversation order is the order sent in the next
cloud request.

The AI pane starts at 400 pixels wide. Its chat font can be changed with
`Ctrl++`, `Ctrl+-`, or `Ctrl` plus the mouse wheel. The initial application
window is centered at 95% of the host monitor's available dimensions.

When the host pointer leaves the video view, target mouse forwarding is parked.
`Ctrl+Alt+A` performs the same operation explicitly (`Ctrl+Alt+M` is retained as
an alias). The target cursor remains
at its last position; forwarding resumes only when the host pointer returns
within a small reconnect radius of that source-frame position.

## Linux Runtime Dependencies

QtMultimedia requires system runtime libraries/plugins on Linux.
If they are missing, importing `PyQt5.QtMultimedia` will fail in
[kvm_serial/backend/video.py](../kvm_serial/backend/video.py).

Camera capture also needs GStreamer's `camerabin` element
(`gstreamer1.0-plugins-bad`) and `v4l2src` (`gstreamer1.0-plugins-good`).
Without `camerabin`, enumeration still lists the V4L2 devices, but each camera
stays in `UnavailableStatus` and never opens.

Install guidance is maintained in
[docs/INSTALLATION.md](./INSTALLATION.md).
