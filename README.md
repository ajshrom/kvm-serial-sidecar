# KVM Serial Sidecar

[![PyPI](https://img.shields.io/pypi/v/kvm-serial)](https://pypi.org/project/kvm-serial/)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE.md)
[![Black](https://img.shields.io/badge/code%20style-black-black)](https://github.com/ajshrom/kvm-serial-sidecar/actions/workflows/lint.yml)

A personal fork of
[sjmf/kvm-serial](https://github.com/sjmf/kvm-serial) that adds an integrated
cloud vision sidebar while retaining the native KVM capture, screenshot, and
CH9329/CH9350L input paths.

This fork is public so its implementation is reviewable, but it is tailored to
the maintainer's Precision workstation and Magewell capture hardware. Upstream
remains the authoritative general-purpose KVM project and may not include the
sidecar or its hardware compatibility patches.

## Sidecar Features

- Full-frame and rectangular capture from original video frames
- Inline multi-image chat with reorder and delete controls
- Editable, locally saved system prompt
- Explicit OpenAI-compatible vision requests with streaming responses
- Resizable sidebar, chat font controls, and responsive video refitting
- Target pointer parking and proximity reconnect
- Capture/input hotkeys and CH9329 modifier/focus safeguards
- V4L2 continuous/stepwise resolution fallback for Magewell capture

The cloud provider is advisory only. The sidecar never autonomously sends HID
events, executes model output, or uploads captures without pressing
**Send to Cloud**. API usage is billed separately from consumer subscriptions.

## Upstream Project and Attribution

The original project, protocol documentation, GUI architecture, MIT license,
and ongoing upstream documentation remain from
[sjmf/kvm-serial](https://github.com/sjmf/kvm-serial). This fork preserves that
history and attribution rather than presenting the project as a replacement.

The original README content follows below for upstream installation, supported
hardware, GUI operation, and development guidance.

<a href="https://github.com/sjmf/kvm-serial/releases/latest/"> <img align="left" src="assets/icon.png" alt="App icon" height="100" /></a>

<hr />

__[Download the latest release](https://github.com/sjmf/kvm-serial/releases/latest/)__ for Windows, Mac or Linux.

*See [INSTALLATION.md](docs/INSTALLATION.md) for information on installing serial drivers, if required.*

## GUI Usage

Run the GUI using the [executable for your platform](https://github.com/sjmf/kvm-serial/releases/latest/), or with Python using `python -m kvm_serial`.

![KVM Window](https://wp.finnigan.dev/wp-content/uploads/2025/09/output-4.gif)
*The Serial KVM window running on OSX, controlling a Windows remote machine*

The module can be [installed from PyPI](https://pypi.org/project/kvm-serial/) (`pip install kvm-serial`),
or locally from a cloned git repo (`pip install -e .`).

The GUI app will do a lot of the work for you: it will enumerate video devices and serial ports,
and give you a window to interact with the guest in. Application settings can be changed from the
menus (File, Options, View), for example if the app doesn't select the correct devices by default.

kvm-serial supports both CH9329 and CH9350L bridge hardware. See the user guides for hardware-specific setup:
- [CH9329 User Guide](docs/CH9329_GUIDE.md) — cables, wiring, and usage for CH9329 modules
- [CH9350L User Guide](docs/CH9350L_GUIDE.md) — dipswitch configuration, working states, and usage for CH9350L modules
- [SUPPORTED_DEVICES.md](docs/SUPPORTED_DEVICES.md) — protocol and feature comparison

## Sidecar Setup and Operation

The fork includes an optional cloud vision sidebar. Captures stay in memory and
are never transmitted until you explicitly press **Send to Cloud**. The
sidebar can be resized or hidden from the **View > Show AI Pane** menu.

Copy `.env.example` to `.env`, provide an approved OpenAI-compatible API key and
vision model, and restrict the file to your account:

```bash
cp .env.example .env
chmod 400 .env
```

Configure these variables:

```dotenv
KVM_AI_API_KEY=your-project-key
KVM_AI_BASE_URL=https://api.openai.com/v1
KVM_AI_MODEL=gpt-6.1-terra
KVM_AI_TIMEOUT_SECONDS=120
```

`.env` and `.env.*` are Git-ignored. Do not force-add the file. For OpenAI,
use a dedicated API project with an expiration and hard spend limit.

Launch the sidecar-enabled checkout from its root:

```bash
./scripts/run-sidecar.sh
```

Use **Ctrl+Alt+C** to capture the full frame or **Ctrl+Alt+R** to select a
rectangle. Captures appear inline in the conversation rather than as a
separate retained preview. Each pending capture has **Move up**, **Move down**,
and **Delete** controls so its order and inclusion can be changed before
sending. Edit the locally saved system prompt at the top of the pane, add
follow-up text at the bottom, and press **Send to Cloud**.
Subsequent messages include earlier captured images from the session, subject
to a bounded in-memory history.

Responses stream into a Markdown-aware message card so the video and HID paths
remain interactive. Use **Cancel** to stop a response; any received partial
text is retained as part of the conversation. **↓ Latest** returns to the
bottom after scrolling through older messages.

Use **Ctrl++**, **Ctrl+-**, or **Ctrl+mouse wheel** while in the sidebar to
change the chat font size. The pane starts at 400 pixels wide, and the KVM
window starts at 95% of the host monitor's available size.

When leaving the target video area, mouse forwarding is parked so the target
cursor stays where it was. **Ctrl+Alt+A** parks it explicitly
(`Ctrl+Alt+M` also works). Forwarding
reconnects only when the host pointer returns near the parked target location.
Tab and Shift+Tab are forwarded to the controlled computer without traversing
local Qt controls.

The current conversation, inline images, and partial response are autosaved
locally in `.kvm-chat-session.json` after updates and restored on restart.
Use **Save Chat** to export the complete conversation as a self-contained HTML
archive with embedded images. **New Conversation** clears chat history but
retains the editable system prompt. **Cancel** stops processing further
streamed chunks and does not retry automatically.

Research mode is explicitly unavailable until a provider-supported search tool
is configured. Responses are rendered as untrusted text and are never
executed or used to generate HID events.

### Branches

- `main` is the stable, usable fork.
- `feature/ai-sidebar` retains the completed sidecar feature history.
- `reconcile/upstream-main` retains the initial upstream/hardware reconciliation.
- Future upstream synchronization should fetch `sjmf/kvm-serial` as `upstream`
  and reconcile changes rather than replacing fork-specific work.

See [VIDEO.md](docs/VIDEO.md) for capture and Linux V4L2 details.

For a local migration, keep the upstream/previous launcher separate until the
new checkout passes hardware testing. Roll back by launching the previous
installation; no existing launcher needs to be replaced. For example:

```bash
~/Documents/kvm-serial/.venv/bin/python -m kvm_serial
```

## Kit List

This module requires a little bit of hardware to get going. You will need:

* A UART-to-USB-HID bridge chip (CH9329 or CH9350L) — optionally with an assembled cable or module
* Video capture card (e.g. HDMI)

You can likely get everything you need for under £30, which is incredible when compared to the
price of a KVM crash cart adapter.

### Bridge Module/Cable

_PLEASE NOTE: I am a hobbyist. I have no affiliation with any manufacturer developing or selling bridge hardware._  

[![Home-made serial KVM module](https://wp.finnigan.dev/wp-content/uploads/2023/11/mini-uart.jpg)](https://wp.finnigan.dev/?p=682)
*A home-made serial KVM module: CH9329 module soldered to SILabs CP2102. CH340 works, too.*

Pre-assembled cables and modules are available from eBay and AliExpress:

- **CH9329 cables:** Search for "*CH9329 cable usb*". Just make sure it has "CH9329" in the name;
  a USB-A to USB-A cable won't do and can damage your machine. See the [CH9329 User Guide](docs/CH9329_GUIDE.md)
  for full hardware and wiring details.
- **CH9350L modules:** Less common than CH9329 but available; typically come as breakout boards
  with serial connector and dipswitches. See the [CH9350L User Guide](docs/CH9350L_GUIDE.md) for
  dipswitch configuration and working state selection.

You can build your own by soldering a bridge chip to a UART transceiver chip (e.g. SILabs CP2102 or CH340).

### Video Capture Card

You also need a capture card that takes the display output from your remote machine and presents it
as a USB device to your local system. The "*UGREEN Video Capture Card HDMI to USB C Capture
Device*" was a good balance of price versus value. The more you spend on a capture device, the more
responsive your video feed will likely be (to a point). HDMI and VGA hardware is available.

## Installing Python Dependencies

_Note:_ These instructions are not required if using the executables, but you may need to do some other setup. See [INSTALLATION.md](docs/INSTALLATION.md) for information on installing serial drivers.

**Standard installation** (running the application from `pip`):

```bash
# OPTIONAL: Create and activate a Virtual environment
python -m venv ./.venv
./.venv/scripts/activate

# Install the module from PyPI and run the GUI
pip install kvm-serial
python -m kvm-serial
```

OR using [`uv` package manager](https://docs.astral.sh/uv) (a faster alternative to pip, if available):  
*Note: `uv run` may not work on Windows. See [#15](https://github.com/sjmf/kvm-serial/issues/15).*

```bash
uv run kvm-gui
```

**Install from source** (for development- includes PyInstaller for building executables, pytest for testing, etc.):

```bash
pip install -e ".[dev]"
```

## Script Usage

A script called `control.py` is also provided for use directly from the terminal, so you can also control remotes from a headless environment! (e.g. Pi to Pi!)

Packages must be installed first. Use your preferred python package manager, e.g. `pip`, `uv`

Usage examples for the `control.py` script:

```bash
# Run using module
python -m kvm_serial.control

# Run using `uv`
uv run kvm-control

# Run with mouse and video support; use a Mac OSX serial port:
python -m kvm_serial.control -e /dev/cu.usbserial-A6023LNH

# Run the script using keyboard 'tty' mode (no mouse, no video)
python control.py --mode tty /dev/tty.usbserial0

# Run using `pyusb` keyboard mode (which requires root):
sudo python control.py --mode usb /dev/tty.usbserial0

# Increase logging using --verbose (or -v), and use COM1 serial port (Windows)
python control.py --verbose COM1

# Use CH9350L in state 3 (absolute mouse — recommended for desktop use)
python control.py --ch9350 --ch9350-state 3 /dev/cu.usbserial-XXXX

# Use CH9350L in state 2 (BIOS keyboard + relative mouse — for BIOS/UEFI use)
python control.py --ch9350 --ch9350-state 2 /dev/cu.usbserial-XXXX

# Use CH9350L in state 0 (full descriptor handshake)
python control.py --ch9350 --ch9350-state 0 /dev/cu.usbserial-XXXX
```

Use `python control.py --help` to view all available options. By default, the CH9329 protocol is used; pass `--ch9350` to switch to CH9350L protocol. See the [CH9329 User Guide](docs/CH9329_GUIDE.md) and [CH9350L User Guide](docs/CH9350L_GUIDE.md) for hardware-specific setup and usage.

Mouse capture is provided using the parameter `--mouse` (`-e`). Appropriate system permissions (Privacy and Security) may be required on macOS.

For live video, use the GUI (`kvm-gui`). See [MODES.md](docs/MODES.md) for keyboard capture mode options.

## Troubleshooting

**Permissions errors on Linux**:
if your system user does not have serial write permissions (resulting in a permission error), you can add your user to the `dialout` group: e.g. `sudo usermod -a -G dialout $USER`. You must fully log out of the system to apply the change.

**Difficulty installing requirements**: If you get `command not found: pip` or similar when installing requirements, try: `python -m pip [...]` to run pip instead.

## Acknowledgements
With thanks to [@beijixiaohu](https://github.com/beijixiaohu), the author of the [ch9329Comm PyPi package](https://pypi.org/project/ch9329Comm/) and [GitHub repo](https://github.com/beijixiaohu/CH9329_COMM/) (in Chinese), some code of which is re-used under the MIT License.

Thank you, once again, to everyone who has [contributed](CONTRIBUTING.md) to this project.

## License
(c) 2023-26 Samantha Finnigan and contributors (except where acknowledged) and released under [MIT License](LICENSE.md).
