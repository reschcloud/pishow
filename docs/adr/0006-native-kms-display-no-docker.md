# 0006 – Draw directly on DRM/KMS with pygame; native install with apt + pure-Python pip

- Status: accepted
- Date: 2026-12-15

## Context

The frame must run "out of the box" on every Raspberry Pi with an HDMI display, from a Pi
Zero (512 MB, armv6/armv7) to a Pi 5, and keep running for months. Common approaches are a
desktop with a browser in kiosk mode, or a container.

## Decision

- The display process uses pygame (SDL2) with the `kmsdrm` video driver on Raspberry Pi
  OS Lite: no X11, Wayland, desktop or browser. The output is the mode the display reports
  (EDID); the DRM card is chosen from `/sys/class/drm` (Pi 4/5 have two).
- Images are decoded with Pillow, using JPEG draft mode to decode at reduced size, and
  laid out at screen size before they reach pygame. Text is rendered with Pillow.
- Compiled dependencies come from apt (`python3-pil`, `python3-pygame`, `python3-jinja2`);
  the venv uses `--system-site-packages`. Everything installed with pip is pure Python and
  pinned in `deploy/requirements.txt`. HEIC support (`pillow-heif`) is optional and only
  installed where a binary wheel exists.
- No Docker image (see Alternatives).

## Consequences

- Startup in seconds, ~60–100 MB RAM for the display at 1080p, works on a Pi Zero 2 W.
- Only one program can own the display: the installer switches off a running desktop
  (after asking).
- Transitions are CPU blits (cross-fade only); on 4K screens they are slower.
- We depend on the Debian versions (Pillow 9.4, pygame 2.1, Python 3.11 on bookworm) and
  must not use newer APIs without a fallback.

## Alternatives considered

- **Chromium in kiosk mode under a Wayland compositor** – needs 300+ MB RAM, slow on Pi
  Zero/3, many moving parts (compositor, browser updates, GPU flags).
- **Docker** – the display needs `/dev/dri`, input and CEC devices, DRM master and udev
  hotplug events; Mesa in the image must match the host kernel per Pi model; shutdown
  needs host systemd. Overhead on 512 MB models and no images for armv6. The server part
  alone would work, but splitting the install would make it harder, not easier.
- **mpv / fbi / feh on the framebuffer** – no overlay, transitions or remote control
  without wrapping them in yet another process.
- **FastAPI/pydantic** – pydantic-core needs Rust; no wheels for every Pi.
