# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""Drawing. Text is rendered with Pillow, not pygame.font: it runs in the worker thread,
and it does not depend on pygame's optional SDL_ttf module, which some builds lack."""

from __future__ import annotations

import bisect
from functools import lru_cache
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from pishow.paths import PACKAGE_DIR

FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/TTF/DejaVuSans.ttf",
    "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans.ttf",
)
BOLD_CANDIDATES = tuple(c.replace("DejaVuSans.ttf", "DejaVuSans-Bold.ttf")
                        for c in FONT_CANDIDATES)
# overlay fonts shipped with pishow (OFL), also served to the browser for the preview
FONT_DIR = PACKAGE_DIR / "server" / "static" / "fonts"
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


@lru_cache(maxsize=16)
def bold_font(px: int) -> Any:
    for candidate in BOLD_CANDIDATES:
        if Path(candidate).exists():
            return ImageFont.truetype(candidate, px)
    return font(px)


@lru_cache(maxsize=8)
def _coverage(name: str) -> tuple[list[int], list[int]]:
    """Code point ranges of a shipped font (coverage.txt, made by tools/fonts.py)."""
    starts: list[int] = []
    ends: list[int] = []
    for line in (FONT_DIR / name / "coverage.txt").read_text().split():
        lo, hi = line.split("-")
        starts.append(int(lo, 16))
        ends.append(int(hi, 16))
    return starts, ends


class Face:
    """A shipped font with the system font for the characters it lacks (★, other
    scripts). Offers what the drawing below needs: getbbox, getmetrics, runs."""

    def __init__(self, name: str, bold: bool, px: int) -> None:
        self.primary = ImageFont.truetype(str(FONT_DIR / name / ("bold.ttf" if bold else
                                                                    "regular.ttf")), px)
        self.fallback = bold_font(px) if bold else font(px)
        self.starts, self.ends = _coverage(name)

    def _has(self, ch: str) -> bool:
        i = bisect.bisect_right(self.starts, ord(ch)) - 1
        return i >= 0 and ord(ch) <= self.ends[i]

    def runs(self, text: str) -> list[tuple[Any, str]]:
        out: list[tuple[Any, str]] = []
        for ch in text:
            f = self.primary if self._has(ch) or ch.isspace() else self.fallback
            if out and out[-1][0] is f:
                out[-1] = (f, out[-1][1] + ch)
            else:
                out.append((f, ch))
        return out

    def getlength(self, text: str) -> float:
        return sum(f.getlength(part) for f, part in self.runs(text))

    def getbbox(self, text: str) -> tuple[int, int, int, int]:
        return 0, 0, round(self.getlength(text)), sum(self.getmetrics())

    def getmetrics(self) -> tuple[int, int]:
        a1, d1 = self.primary.getmetrics()
        a2, d2 = self.fallback.getmetrics()
        return max(a1, a2), max(d1, d2)


@lru_cache(maxsize=32)
def overlay_font(name: str, bold: bool, px: int) -> Any:
    """The font of the picture info: a shipped one, or the system font ("")."""
    if name and (FONT_DIR / name / "regular.ttf").is_file():
        try:
            return Face(name, bold, px)
        except OSError:  # a damaged file: the system font still works
            pass
    return bold_font(px) if bold else font(px)


def _text(draw: Any, xy: tuple[int, int], text: str, f: Any, fill: Any) -> None:
    """Draw ``text``; a Face part by part on one baseline."""
    if not isinstance(f, Face):
        draw.text(xy, text, font=f, fill=fill)
        return
    x, y = xy
    baseline = y + f.getmetrics()[0]
    for part_font, part in f.runs(text):
        if isinstance(part_font, ImageFont.FreeTypeFont):
            draw.text((x, baseline), part, font=part_font, fill=fill, anchor="ls")
        else:  # Pillow's built-in bitmap font knows no anchors
            draw.text((x, y), part, font=part_font, fill=fill)
        x += part_font.getlength(part)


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


QR_LABEL = "Live-Info"  # above the QR code of the web interface; the same in both languages


def qr_tile(qr: Image.Image, label: str = "") -> Image.Image:
    """The QR code on a white tile, with ``label`` above it in the same tile."""
    if not label:
        return qr
    px = max(10, round(qr.width * 0.13))
    f = font(px)
    top = round(px * 0.35)
    height = top + _line_height(f)
    tile = Image.new("RGB", (qr.width, qr.height + height), (255, 255, 255))
    draw = ImageDraw.Draw(tile)
    draw.text(((qr.width - _width(f, label)) // 2, top), label, font=f, fill=(17, 17, 17))
    tile.paste(qr, (0, height))
    return tile


def overlay_box(lines: list[str], size: tuple[int, int], position: str, size_pct: float,
                background_pct: int, margin_pct: tuple[float, float] = (2.0, 3.0),
                reserve_x: int = 0, font_name: str = "", bold: bool = False
                ) -> tuple[Image.Image, tuple[int, int]] | None:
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
    fonts = [overlay_font(font_name, bold, px)] + [
        overlay_font(font_name, bold, max(10, round(px * 0.8)))] * (len(lines) - 1)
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
            _text(draw, (x + 2, y + 2), text, f, (0, 0, 0, 200))
        _text(draw, (x, y), text, f, WHITE if i == 0 else MUTED)
        y += lh
    x = w - margin_x - box_w if right else margin_x
    y = margin_y if position.startswith("top") else h - margin_y - box_h
    return box, (x, y)


def adhoc_badge(img: Image.Image) -> Image.Image:
    """The fixed party-popper badge in the top-left corner of a picture from an ad-hoc
    session (ADR 0049). It has a fixed place and size and ignores the overlay settings."""
    w, h = img.size
    side = max(28, round(min(w, h) * 0.075))
    margin = max(12, round(min(w, h) * 0.03))
    pad = max(4, round(side * 0.18))
    total = side + 2 * pad
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    x0, y0 = margin, margin
    draw.rounded_rectangle((x0, y0, x0 + total - 1, y0 + total - 1),
                           radius=round(total * 0.28), fill=(0, 0, 0, 155))
    x, y = x0 + pad, y0 + pad
    u = side / 24.0

    def pt(px: float, py: float) -> tuple[int, int]:
        return round(x + px * u), round(y + py * u)

    white = (255, 255, 255, 255)
    # cone of the party popper: tip bottom left, open mouth top right
    cone = [pt(3, 21), pt(8, 8.5), pt(16, 16)]
    draw.polygon(cone, fill=white)
    # two dark stripes across the cone
    for a, b in (((6.6, 14.2), (12.2, 19.2)), ((9.3, 9.3), (14.3, 14.3))):
        draw.line([pt(*a), pt(*b)], fill=(30, 30, 30, 170), width=max(1, round(1.4 * u)))
    # streamers and confetti flying out of the mouth
    for a, b in (((16, 16), (21, 11)), ((16.5, 13.5), (21.5, 13.5)),
                 ((14.5, 9), (20, 5))):
        draw.line([pt(*a), pt(*b)], fill=white, width=max(1, round(1.3 * u)))
    for px, py, r in ((18.5, 5.5, 1.25), (21.5, 8, 1.1), (15.5, 4, 1.0),
                      (21, 16, 1.1), (12.5, 3.5, 0.9), (18, 9.8, 0.8)):
        cx, cy = pt(px, py)
        rr = max(1, round(r * u))
        draw.ellipse((cx - rr, cy - rr, cx + rr, cy + rr), fill=white)
    base = img.convert("RGBA")
    base.alpha_composite(layer)
    return base.convert(img.mode)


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
