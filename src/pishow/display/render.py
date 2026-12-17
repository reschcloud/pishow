# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""Drawing. Text is rendered with Pillow, not pygame.font: it runs in the worker thread,
and it does not depend on pygame's optional SDL_ttf module, which some builds lack."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/TTF/DejaVuSans.ttf",
    "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans.ttf",
)
WHITE = (255, 255, 255, 255)
MUTED = (200, 200, 200, 255)


@lru_cache(maxsize=16)
def font(px: int) -> Any:
    for candidate in FONT_CANDIDATES:
        if Path(candidate).exists():
            return ImageFont.truetype(candidate, px)
    try:
        return ImageFont.load_default(size=px)  # Pillow >= 10.1
    except TypeError:
        return ImageFont.load_default()


def _width(f: Any, text: str) -> int:
    left, _top, right, _bottom = f.getbbox(text)
    return right - left


def _line_height(f: Any) -> int:
    ascent, descent = f.getmetrics()
    return round((ascent + descent) * 1.15)


def logical_size(screen_size: tuple[int, int], rotation: int) -> tuple[int, int]:
    w, h = screen_size
    return (h, w) if rotation in (90, 270) else (w, h)


def margins(size: tuple[int, int], margin_pct: tuple[float, float]) -> tuple[int, int]:
    """Distance from the side edges (% of the width) and top/bottom (% of the height)."""
    return round(size[0] * margin_pct[0] / 100), round(size[1] * margin_pct[1] / 100)


def inner_area(size: tuple[int, int], edges: tuple[int, int, int, int]
               ) -> tuple[tuple[int, int], tuple[int, int]]:
    """The visible part of a screen whose edges are covered: (size, top-left offset).
    ``edges``: (top, right, bottom, left) in % of the screen height or width."""
    w, h = size
    top, right, bottom, left = (max(0, min(20, e)) for e in edges)
    x0, y0 = round(w * left / 100), round(h * top / 100)
    inner = (max(16, w - x0 - round(w * right / 100)), max(16, h - y0 - round(h * bottom / 100)))
    return inner, (x0, y0)


def framed(img: Image.Image, size: tuple[int, int], offset: tuple[int, int]) -> Image.Image:
    """``img`` on a black canvas of ``size`` at ``offset`` (the covered edges stay black)."""
    if img.size == size:
        return img
    canvas = Image.new("RGB", size, (0, 0, 0))
    canvas.paste(img, offset)
    return canvas


def edges_image(size: tuple[int, int], edges: tuple[int, int, int, int],
                lines: list[str]) -> Image.Image:
    """Test picture for the covered edges: a white line along the visible area, marks in
    its corners and the text in the middle. Everything inside the line must be visible."""
    inner, (x0, y0) = inner_area(size, edges)
    img = Image.new("RGB", size, (0, 0, 0))
    draw = ImageDraw.Draw(img)
    x1, y1 = x0 + inner[0] - 1, y0 + inner[1] - 1
    line = max(2, min(size) // 200)
    draw.rectangle((x0, y0, x1, y1), outline=WHITE, width=line)
    arm = max(12, min(inner) // 10)
    for cx, cy, dx, dy in ((x0, y0, 1, 1), (x1, y0, -1, 1), (x0, y1, 1, -1), (x1, y1, -1, -1)):
        draw.polygon([(cx, cy), (cx + dx * arm, cy), (cx, cy + dy * arm)], fill=WHITE)
    f = font(max(14, inner[1] // 24))
    y = y0 + (inner[1] - len(lines) * _line_height(f)) // 2
    for text in lines:
        draw.text((x0 + (inner[0] - _width(f, text)) // 2, y), text, font=f, fill=WHITE)
        y += _line_height(f)
    return img


def corner(size: tuple[int, int], item: tuple[int, int], position: str,
           margin_px: tuple[int, int]) -> tuple[int, int]:
    """Top-left point of an item of size ``item`` in a corner of ``size``."""
    x = size[0] - margin_px[0] - item[0] if position.endswith("right") else margin_px[0]
    y = margin_px[1] if position.startswith("top") else size[1] - margin_px[1] - item[1]
    return x, y


def qr_image(text: str, side: int) -> Image.Image | None:
    """A QR code of ``text`` on white, about ``side`` pixels square (None without segno)."""
    try:
        import segno
    except ImportError:
        return None
    matrix = segno.make(text, error="m", micro=False).matrix
    quiet = 2  # modules of white around the code; the white box itself adds no more
    modules = len(matrix) + 2 * quiet
    scale = max(2, side // modules)
    img = Image.new("L", (modules, modules), 255)
    img.putdata([0 if (0 <= r - quiet < len(matrix) and 0 <= c - quiet < len(matrix)
                       and matrix[r - quiet][c - quiet]) else 255
                 for r in range(modules) for c in range(modules)])
    return img.resize((modules * scale, modules * scale), Image.Resampling.NEAREST).convert("RGB")


def overlay_box(lines: list[str], size: tuple[int, int], position: str, size_pct: float,
                background_pct: int, margin_pct: tuple[float, float] = (2.0, 3.0),
                reserve_x: int = 0) -> tuple[Image.Image, tuple[int, int]] | None:
    """The overlay as a small RGBA image and where it goes on the picture.

    ``background_pct``: opacity of the box (0: no box, 100: black).
    ``margin_pct``: distance from the side edges in % of the width, from the top or
    bottom edge in % of the height. ``reserve_x``: room kept free at the side edge (the
    QR code in the same corner).
    """
    if not lines:
        return None
    background = max(0, min(100, background_pct)) / 100
    w, h = size
    px = max(12, round(h * size_pct / 100))
    margin_x, margin_y = margins(size, margin_pct)
    margin_x += reserve_x
    pad_x, pad_y = round(px * 0.8), round(px * 0.5)
    fonts = [font(px)] + [font(max(10, round(px * 0.8)))] * (len(lines) - 1)
    max_text_w = max(px, w - 2 * margin_x - 2 * pad_x)
    texts = []
    for line, f in zip(lines, fonts, strict=True):
        text = line
        while _width(f, text) > max_text_w and len(text) > 2:  # shorten with an ellipsis
            text = text[:-2].rstrip() + "…"
        texts.append(text)
    heights = [_line_height(f) for f in fonts]
    box_w = max(_width(f, t) for t, f in zip(texts, fonts, strict=True)) + 2 * pad_x
    box_h = sum(heights) + 2 * pad_y
    box = Image.new("RGBA", (box_w, box_h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(box)
    if background > 0:
        draw.rounded_rectangle((0, 0, box_w - 1, box_h - 1), radius=round(px * 0.6),
                               fill=(0, 0, 0, round(255 * background)))
    right = position.endswith("right")
    y = pad_y
    for i, (text, f, lh) in enumerate(zip(texts, fonts, heights, strict=True)):
        x = box_w - pad_x - _width(f, text) if right else pad_x
        if background < 0.3:  # no or faint box: a shadow keeps the text readable
            draw.text((x + 2, y + 2), text, font=f, fill=(0, 0, 0, 200))
        draw.text((x, y), text, font=f, fill=WHITE if i == 0 else MUTED)
        y += lh
    x = w - margin_x - box_w if right else margin_x
    y = margin_y if position.startswith("top") else h - margin_y - box_h
    return box, (x, y)


def info_image(size: tuple[int, int], title: str, lines: list[str]) -> Image.Image:
    w, h = size
    img = Image.new("RGB", size, (16, 18, 24))
    draw = ImageDraw.Draw(img)
    big, small = font(max(24, h // 10)), font(max(14, h // 30))
    gap = h // 20
    total = _line_height(big) + gap + len(lines) * _line_height(small)
    y = (h - total) // 2
    draw.text(((w - _width(big, title)) // 2, y), title, font=big, fill=WHITE)
    y += _line_height(big) + gap
    for line in lines:
        draw.text(((w - _width(small, line)) // 2, y), line, font=small, fill=MUTED)
        y += _line_height(small)
    return img


def setup_image(size: tuple[int, int], title: str,
                steps: list[tuple[str, list[str]]], footer: list[str] | None = None
                ) -> Image.Image:
    """The WLAN setup screen: for each step a QR code (its text) with lines below,
    side by side in landscape, one above the other in portrait; ``footer`` at the bottom."""
    w, h = size
    img = Image.new("RGB", size, (16, 18, 24))
    draw = ImageDraw.Draw(img)
    big, small = font(max(24, min(w, h) // 14)), font(max(14, min(w, h) // 36))
    draw.text(((w - _width(big, title)) // 2, h // 20), title, font=big, fill=WHITE)
    top = h // 20 + _line_height(big) + h // 30
    bottom = h
    if footer:
        bottom = h - h // 30 - len(footer) * _line_height(small)
        y = bottom
        for line in footer:
            draw.text(((w - _width(small, line)) // 2, y), line, font=small, fill=MUTED)
            y += _line_height(small)
        bottom -= h // 40
    landscape = w >= h
    n = max(1, len(steps))
    cell_w, cell_h = (w // n, bottom - top) if landscape else (w, (bottom - top) // n)
    for i, (text, lines) in enumerate(steps):
        x0, y0 = (i * cell_w, top) if landscape else (0, top + i * cell_h)
        text_h = len(lines) * _line_height(small)
        side = max(60, min(cell_w * 3 // 5, cell_h - text_h - h // 20))
        qr = qr_image(text, side) if text else None
        y = y0
        if qr is not None:
            if qr.width > side:
                qr = qr.resize((side, side), Image.Resampling.NEAREST)
            img.paste(qr, (x0 + (cell_w - qr.width) // 2, y))
            y += qr.height + h // 50
        for line in lines:
            draw.text((x0 + (cell_w - _width(small, line)) // 2, y), line, font=small,
                      fill=WHITE if line is lines[0] else MUTED)
            y += _line_height(small)
    return img


# ---------------------------------------------------------------------------- pygame
def rotate_rect(rect: tuple[int, int, int, int], outer: tuple[int, int],
                rotation: int) -> tuple[int, int, int, int]:
    """Where a rectangle of a surface of size ``outer`` lands after ``oriented`` turned
    the surface by ``rotation`` degrees clockwise."""
    x, y, w, h = rect
    ow, oh = outer
    if rotation == 90:
        return oh - y - h, x, h, w
    if rotation == 180:
        return ow - x - w, oh - y - h, w, h
    if rotation == 270:
        return y, ow - x - w, h, w
    return x, y, w, h


def to_surface(img: Image.Image) -> Any:
    import pygame

    if img.mode == "RGBA":
        return pygame.image.frombuffer(img.tobytes(), img.size, "RGBA").convert_alpha()
    return pygame.image.frombuffer(img.tobytes(), img.size, "RGB").convert()


def oriented(surface: Any, rotation: int) -> Any:
    """Rotate the logical picture onto the physical screen (rotation is clockwise)."""
    import pygame

    return pygame.transform.rotate(surface, -rotation) if rotation else surface
