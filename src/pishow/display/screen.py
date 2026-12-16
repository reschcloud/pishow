# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""Open the screen with SDL2 directly on DRM/KMS – no X11, no Wayland, no desktop.

On a Pi 4/5 there are two DRM devices (v3d for 3D only, vc4 for the outputs) and their
order is not fixed, so we look in /sys for the card that has a connected output and tell
SDL to use it. Without a desktop session SDL needs to become DRM master; that only works
when nothing else (lightdm, a Wayland compositor) holds the display.
"""

from __future__ import annotations

import ctypes.util
import glob
import logging
import os
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

DRM = Path("/sys/class/drm")
LIB_DIRS = ("/usr/lib/*", "/usr/lib64", "/usr/lib")  # Debian multiarch first
# Without these, SDL's kmsdrm driver either fails ("EGL not initialized") or switches the
# screen over and draws nothing: its default renderer loads libGL.so.1.
GL_LIBRARIES = ("EGL", "GL", "GLESv2", "gbm")
GL_PACKAGES = "libgl1-mesa-dri libegl-mesa0 libegl1 libgbm1 libgles2 libgl1 libopengl0"
# Largest texture the GPU takes; SDL draws the whole screen as one texture, so a larger
# mode stays black. VideoCore IV (vc4 alone: Pi 1–3, Zero) 2048, VideoCore VI/VII (v3d:
# Pi 4/5) 4096.
MAX_TEXTURE = {"vc4": 2048, "v3d": 4096}


@dataclass(frozen=True)
class Output:
    card: int
    connector: str  # e.g. HDMI-A-1
    mode: str  # preferred mode, e.g. 1920x1080


def connected_outputs(drm: Path = DRM) -> list[Output]:
    outputs = []
    for status in sorted(drm.glob("card*-*/status")):
        try:
            if status.read_text().strip() != "connected":
                continue
            modes = (status.parent / "modes").read_text().split()
        except OSError:
            continue
        name = status.parent.name  # card1-HDMI-A-1
        card, _, connector = name.partition("-")
        if not card[4:].isdigit():
            continue
        outputs.append(Output(int(card[4:]), connector, modes[0] if modes else ""))
    # HDMI first, then DSI (official touch display), then the rest (composite, …)
    rank = {"HDMI": 0, "DSI": 1}
    outputs.sort(key=lambda o: (rank.get(o.connector.split("-")[0], 2), o.connector))
    return outputs


def drm_drivers(drm: Path = DRM) -> set[str]:
    """Kernel drivers of the DRM cards, e.g. {"vc4", "v3d"} on a Pi 4/5."""
    names = set()
    for driver in drm.glob("card[0-9]*/device/driver"):
        try:
            names.add(Path(os.readlink(driver)).name)
        except OSError:
            continue
    return names


def max_texture(drivers: set[str]) -> int | None:
    """The GPU's texture limit, None if unknown (not a Raspberry Pi)."""
    if "v3d" in drivers:
        return MAX_TEXTURE["v3d"]
    if "vc4" in drivers:
        return MAX_TEXTURE["vc4"]
    return None


def fit_mode(size: tuple[int, int], modes: list[tuple[int, int]],
             limit: int | None) -> tuple[int, int]:
    """``size``, or the largest of ``modes`` within the texture limit if it is too big."""
    if limit is None or (size[0] <= limit and size[1] <= limit):
        return size
    fitting = [m for m in modes if 0 < m[0] <= limit and 0 < m[1] <= limit]
    if not fitting:
        return size
    return max(fitting, key=lambda m: (m[0] * m[1], m[0]))


def gl_problems(drivers: set[str] | None = None) -> list[str]:
    """What SDL's kmsdrm driver will miss: libraries and Mesa's DRI drivers."""
    def found(name: str) -> bool:
        return any(glob.glob(f"{d}/{name}") for d in LIB_DIRS)

    missing = [f"lib{name}" for name in GL_LIBRARIES if not ctypes.util.find_library(name)]
    if not found("libEGL_mesa.so.0"):
        missing.append("libEGL_mesa")
    for driver in sorted(drivers if drivers is not None else drm_drivers()):
        if driver in MAX_TEXTURE and not found(f"dri/{driver}_dri.so"):
            missing.append(f"{driver}_dri.so")
    return missing


def windowed() -> bool:
    """Development: run in a window when a desktop session is present."""
    return bool(
        os.environ.get("PISHOW_WINDOWED")
        or os.environ.get("WAYLAND_DISPLAY")
        or os.environ.get("DISPLAY")
    )


class Screen:
    """The pygame display. ``open`` may fail (no output, DRM busy); the caller retries."""

    def __init__(self) -> None:
        self.surface = None
        self.size = (0, 0)
        self.driver = ""
        self.output: Output | None = None

    def open(self) -> None:
        import pygame

        if windowed():
            size_env = os.environ.get("PISHOW_WINDOW_SIZE", "1280x720")
            w, h = (int(v) for v in size_env.lower().split("x"))
            pygame.display.init()
            self.surface = pygame.display.set_mode((w, h))
            pygame.display.set_caption("pishow")
        else:
            outputs = connected_outputs()
            if not outputs:
                raise RuntimeError("no connected display output")
            self.output = outputs[0]
            drivers = drm_drivers()
            problems = gl_problems(drivers)
            if problems:
                log.error("missing %s: the screen will stay black or on the console; "
                          "sudo apt install %s", ", ".join(problems), GL_PACKAGES)
            os.environ["SDL_VIDEODRIVER"] = "kmsdrm"
            os.environ["SDL_KMSDRM_DEVICE_INDEX"] = str(self.output.card)
            pygame.display.init()
            info = pygame.display.Info()
            size = (info.current_w, info.current_h)
            if size[0] <= 0 or size[1] <= 0:
                sizes = pygame.display.get_desktop_sizes()
                size = sizes[0] if sizes else (1920, 1080)
            limit = max_texture(drivers)
            modes = pygame.display.list_modes()
            fitted = fit_mode(size, modes if isinstance(modes, list) else [], limit)
            if fitted != size:
                log.warning("%dx%d is larger than the GPU can draw (%d); using %dx%d",
                            *size, limit, *fitted)
                size = fitted
            self.surface = pygame.display.set_mode(size, pygame.FULLSCREEN)
        pygame.mouse.set_visible(False)
        self.size = self.surface.get_size()
        self.driver = pygame.display.get_driver()
        log.info("screen: %dx%d via %s (%s)", *self.size, self.driver,
                 self.output.connector if self.output else "window")

    def close(self) -> None:
        import pygame

        if pygame.display.get_init():
            pygame.display.quit()
        self.surface = None

    @property
    def is_open(self) -> bool:
        return self.surface is not None


def output_signature() -> tuple[Output, ...]:
    """Changes when a display is plugged in, removed or reports another mode."""
    return tuple(connected_outputs())
