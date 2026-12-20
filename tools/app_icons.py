# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""Draw the PNG app icons of the web app from the favicon's geometry (ADR 0066).

    python tools/app_icons.py

The favicon (static/favicon.svg) is a 24 x 24 drawing: a rounded square in the accent
color with a white picture frame whose mountains are cut out. Browsers and phones need
PNG files for the home screen; Pillow draws the same shapes 8 times larger and scales
them down, so no SVG renderer is needed. Writes to src/pishow/server/static/icons/.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

ACCENT = (0x00, 0x42, 0x25)  # British racing green, ADR 0012 (light theme accent)
WHITE = (255, 255, 255)
OUT = Path(__file__).resolve().parent.parent / "src" / "pishow" / "server" / "static" / "icons"
SUPER = 8  # draw this much larger, then scale down: smooth edges

# the favicon's picture frame and the mountains cut out of it, in units of 24
FRAME = (5, 6, 19, 18)
MOUNTAINS = [(7, 16), (17, 16), (13.8, 11.7), (11.3, 14.9), (9.5, 12.8)]


def draw(size: int, rounded: bool, zoom: float = 1.0) -> Image.Image:
    """The icon at ``size`` px. ``rounded``: transparent corners like the favicon (purpose
    "any"); otherwise the accent fills the square (maskable and Apple icons, where the
    system cuts the shape). ``zoom`` < 1 shrinks the frame towards the middle."""
    big = size * SUPER
    unit = big / 24
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0) if rounded else (*ACCENT, 255))
    pen = ImageDraw.Draw(img)
    if rounded:
        pen.rounded_rectangle((0, 0, big - 1, big - 1), radius=round(5 * unit), fill=ACCENT)

    def at(x: float, y: float) -> tuple[float, float]:
        return (12 + (x - 12) * zoom) * unit, (12 + (y - 12) * zoom) * unit

    x0, y0 = at(FRAME[0], FRAME[1])
    x1, y1 = at(FRAME[2], FRAME[3])
    pen.rounded_rectangle((x0, y0, x1, y1), radius=round(unit * zoom), fill=WHITE)
    pen.polygon([at(x, y) for x, y in MOUNTAINS], fill=ACCENT)
    small = img.resize((size, size), Image.Resampling.LANCZOS)
    return small if rounded else small.convert("RGB")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    draw(192, True).save(OUT / "icon-192.png", optimize=True)
    draw(512, True).save(OUT / "icon-512.png", optimize=True)
    # maskable: the system may cut up to a circle of 80 % of the side; the frame fits
    draw(512, False, zoom=0.85).save(OUT / "icon-maskable-512.png", optimize=True)
    draw(180, False).save(OUT / "apple-touch-icon.png", optimize=True)  # iOS rounds it itself
    for f in sorted(OUT.glob("*.png")):
        print(f.relative_to(OUT.parent.parent.parent.parent.parent), f.stat().st_size, "bytes")


if __name__ == "__main__":
    main()
