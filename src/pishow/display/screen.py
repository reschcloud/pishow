# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""Open the screen with SDL2 directly on DRM/KMS – no X11, no Wayland, no desktop.

On a Pi 4/5 there are two DRM devices (v3d for 3D only, vc4 for the outputs) and their
order is not fixed, so we look in /sys for the card that has a connected output and tell
SDL to use it. Without a desktop session SDL needs to become DRM master; that only works
when nothing else (lightdm, a Wayland compositor) holds the display.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

DRM = Path("/sys/class/drm")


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
            os.environ["SDL_VIDEODRIVER"] = "kmsdrm"
            os.environ["SDL_KMSDRM_DEVICE_INDEX"] = str(self.output.card)
            pygame.display.init()
            info = pygame.display.Info()
            size = (info.current_w, info.current_h)
            if size[0] <= 0 or size[1] <= 0:
                sizes = pygame.display.get_desktop_sizes()
                size = sizes[0] if sizes else (1920, 1080)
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
