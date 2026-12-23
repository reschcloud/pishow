# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""Drawing. Text is rendered with Pillow, not pygame.font: it runs in the worker thread,
and it does not depend on pygame's optional SDL_ttf module, which some builds lack."""

from __future__ import annotations

import bisect
import logging
from functools import lru_cache
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from pishow.paths import PACKAGE_DIR

log = logging.getLogger(__name__)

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


def _system_font(candidates: tuple[str, ...], px: int) -> Any:
    """The first font file of ``candidates`` that exists, or None."""
    for candidate in candidates:
        if Path(candidate).exists():
            return ImageFont.truetype(candidate, px)
    return None


@lru_cache(maxsize=16)
def font(px: int) -> Any:
    found = _system_font(FONT_CANDIDATES, px)
    if found is not None:
        return found
    try:
        return ImageFont.load_default(size=px)  # Pillow >= 10.1
    except TypeError:
        return ImageFont.load_default()


@lru_cache(maxsize=16)
def bold_font(px: int) -> Any:
    found = _system_font(BOLD_CANDIDATES, px)
    return found if found is not None else font(px)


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


def margins(size: tuple[int, int], margin_pct: float) -> tuple[int, int]:
    """Distance of an element from the two edges of its corner: the same, in % of the
    shorter side of ``size`` (ADR 0075)."""
    px = round(min(size) * margin_pct / 100)
    return px, px


def _layered(box_size: tuple[int, int], radius: int, background_pct: int,
             opacity_pct: int) -> tuple[Image.Image, Image.Image, float]:
    """The dark box (``background_pct`` its opacity, 0: none) and an empty layer for the
    content above it, whose opacity ``_finish`` sets (ADR 0075)."""
    background = max(0, min(100, background_pct)) / 100
    box = Image.new("RGBA", box_size, (0, 0, 0, 0))
    if background > 0:
        ImageDraw.Draw(box).rounded_rectangle(
            (0, 0, box_size[0] - 1, box_size[1] - 1), radius=radius,
            fill=(0, 0, 0, round(255 * background)))
    return box, Image.new("RGBA", box_size, (0, 0, 0, 0)), background


def _finish(box: Image.Image, layer: Image.Image, opacity_pct: int) -> Image.Image:
    opacity = max(0, min(100, opacity_pct)) / 100
    if opacity < 1:
        layer.putalpha(layer.getchannel("A").point(lambda v: round(v * opacity)))
    box.alpha_composite(layer)
    return box


def boxed(tile: Image.Image, background_pct: int, opacity_pct: int = 100) -> Image.Image:
    """``tile`` (the map or the QR code) at ``opacity_pct``, on a dark box of
    ``background_pct`` that is a little larger; without a box the tile as it is."""
    tile = tile.convert("RGBA")
    if background_pct <= 0:
        return _finish(Image.new("RGBA", tile.size, (0, 0, 0, 0)), tile, opacity_pct)
    pad = max(4, round(max(tile.size) * 0.08))
    size = (tile.width + 2 * pad, tile.height + 2 * pad)
    box, layer, _bg = _layered(size, round(pad * 1.2), background_pct, opacity_pct)
    layer.paste(tile, (pad, pad))
    return _finish(box, layer, opacity_pct)


def inner_area(size: tuple[int, int], edges: tuple[float, float, float, float]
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


SHADOW = (0, 0, 0, 200)
SHADOW_BELOW = 0.3  # boxes fainter than this get a shadow behind the text


def shadow_px(px: int) -> int:
    """The offset of the text shadow: it grows with the text (2 px was too little to
    read white text on snow or sky at 4K)."""
    return max(2, round(px / 16))


def _fitting_font(px: int, texts: list[str], width: float, make: Any = None) -> Any:
    """The font of ``px`` pixels, or smaller until the widest text fits ``width``: a
    long title or a portrait screen must not push text off the screen."""
    make = make or font
    f = make(px)
    while px > 10 and texts and max(_width(f, t) for t in texts) > width:
        px = max(10, px * 9 // 10)
        f = make(px)
    return f


def edges_image(size: tuple[int, int], edges: tuple[float, float, float, float],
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
    f = _fitting_font(max(14, inner[1] // 24), lines, inner[0] * 0.9)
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


_QR_FAILED: set[str] = set()  # texts already reported


def qr_image(text: str, side: int) -> Image.Image | None:
    """A QR code of ``text`` on white, about ``side`` pixels square (None without segno)."""
    try:
        import segno
    except ImportError:
        return None
    try:
        matrix = segno.make(text, error="m", micro=False).matrix
    except ValueError:  # DataOverflowError: too long for a QR code
        if text not in _QR_FAILED:
            _QR_FAILED.add(text)
            log.warning("the QR code text is too long (%d characters)", len(text))
        return None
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


def overlay_box(lines: list[str], size: tuple[int, int], size_pct: float,
                background_pct: int, margin_pct: float = 3.0,
                keep_right: int = 0, font_name: str = "", bold: bool = False,
                opacity_pct: int = 100) -> tuple[Image.Image, tuple[int, int]] | None:
    """The overlay as a small RGBA image and where it goes on the picture: always in the
    bottom-left corner (ADR 0056).

    ``size_pct``: text size in % of the height. ``background_pct``: opacity of the
    box (0: no box, 100: black); ``opacity_pct``: that of the text (ADR 0075).
    ``margin_pct``: distance from the left and the bottom edge (``margins``).
    ``keep_right``: room kept free at the right edge (the map or the QR code in the
    bottom-right corner); longer lines are shortened with "…", each line stays one line.
    """
    if not lines:
        return None
    w, h = size
    px = max(12, round(h * size_pct / 100))
    margin_x, margin_y = margins(size, margin_pct)
    pad_x, pad_y = round(px * 0.8), round(px * 0.5)
    fonts = [overlay_font(font_name, bold, px)] + [
        overlay_font(font_name, bold, max(10, round(px * 0.8)))] * (len(lines) - 1)
    max_text_w = max(px, w - margin_x - max(margin_x, keep_right) - 2 * pad_x)
    texts = []
    for line, f in zip(lines, fonts, strict=True):
        texts.append(_shorten(line[:MAX_LINE_CHARS], f, max_text_w))
    heights = [_line_height(f) for f in fonts]
    box_w = max(_width(f, t) for t, f in zip(texts, fonts, strict=True)) + 2 * pad_x
    box_h = sum(heights) + 2 * pad_y
    box, layer, background = _layered((box_w, box_h), round(px * 0.6), background_pct,
                                      opacity_pct)
    draw = ImageDraw.Draw(layer)
    y = pad_y
    for i, (text, f, lh) in enumerate(zip(texts, fonts, heights, strict=True)):
        x = pad_x
        if background < SHADOW_BELOW:  # no or faint box: a shadow keeps it readable
            d = shadow_px(px)
            _text(draw, (x + d, y + d), text, f, SHADOW)
        _text(draw, (x, y), text, f, WHITE if i == 0 else MUTED)
        y += lh
    return _finish(box, layer, opacity_pct), (margin_x, h - margin_y - box_h)


MAX_LINE_CHARS = 400  # more never fits on a screen; a long XMP caption costs no time


def _fitting(text: str, fits: Any) -> int:
    """The largest n with ``fits(text[:n])`` (at least 1), by halving: a line is measured
    about log2(len) times, not once per character."""
    low, high = 1, len(text)
    while low < high:
        mid = (low + high + 1) // 2
        if fits(text[:mid]):
            low = mid
        else:
            high = mid - 1
    return low


def _shorten(text: str, f: Any, width: int) -> str:
    """``text``, with an ellipsis when it is wider than ``width``."""
    if _width(f, text) <= width or len(text) <= 2:
        return text
    cut = _fitting(text, lambda part: _width(f, part.rstrip() + "…") <= width)
    return text[:cut].rstrip() + "…"


def _wrap(runs: list[tuple[str, bool]], fonts: tuple[Any, Any], width: int
          ) -> list[list[tuple[str, bool]]]:
    """Runs of (text, bold) broken into lines no wider than ``width``."""
    words: list[tuple[str, bool]] = []  # each word keeps the space before it
    for text, bold in runs:
        for i, part in enumerate(text.split(" ")):
            words.append(((" " if i else "") + part, bold))
    lines: list[list[tuple[str, bool]]] = [[]]
    used = 0.0
    for text, bold in words:
        f = fonts[1] if bold else fonts[0]
        if not text:
            continue
        w = f.getlength(text)
        if lines[-1] and used + w > width:
            text = text.lstrip()
            w = f.getlength(text)
            lines.append([])
            used = 0.0
        while w > width and len(text) > 1:  # a word longer than the line: break it
            room = width - used
            cut = _fitting(text, lambda part, f=f, room=room: f.getlength(part) <= room)
            lines[-1].append((text[:cut], bold))
            text = text[cut:]
            w = f.getlength(text)
            lines.append([])
            used = 0.0
        lines[-1].append((text, bold))
        used += w
    return [ln for ln in lines if ln] or [[]]


def card_box(lines: list[Any], size: tuple[int, int], width_pct: int, size_pct: float,
             background_pct: int, margin_pct: float = 8.0, font_name: str = "",
             bold: bool = False, opacity_pct: int = 100
             ) -> tuple[Image.Image, tuple[int, int]] | None:
    """An info card (ADR 0059) as an RGBA image and its place: always in the top-right
    corner. ``lines``: ``infocards.parse``; ``width_pct``: the widest the card gets, in %
    of the width; it is narrower when its lines are short. Longer lines wrap at spaces
    (a word wider than the card breaks); lines that do not fit into the height of the
    screen are left out."""
    if not lines:
        return None
    w, h = size
    px = max(12, round(h * size_pct / 100))
    margin_x, margin_y = margins(size, margin_pct)
    pad_x, pad_y = round(px * 0.8), round(px * 0.5)
    max_w = max(4 * px, min(round(w * width_pct / 100), w - 2 * margin_x))
    max_h = h - 2 * margin_y
    scale = {"h1": 1.35, "h2": 1.15}
    bullet = "•  "
    # (kind, fonts, y offset, height, x indent, parts)
    rows: list[tuple[str, tuple[Any, Any], int, int, int, list[tuple[str, bool]]]] = []
    y, used_w = pad_y, 0
    text_w = max_w - 2 * pad_x
    for line in lines:
        size_px = round(px * scale.get(line.kind, 1))
        heading = line.kind in scale
        fonts = (overlay_font(font_name, heading or bold, size_px),
                 overlay_font(font_name, True, size_px))
        lh = _line_height(fonts[0])
        if line.kind == "gap":
            y += round(lh * 0.5)
            continue
        if line.kind == "hr":
            if y + round(lh * 0.6) > max_h - pad_y:
                break
            rows.append(("hr", fonts, y, round(lh * 0.6), 0, []))
            y += round(lh * 0.6)
            continue
        indent = round(fonts[0].getlength(bullet)) if line.kind == "li" else 0
        wrapped = _wrap(line.runs, fonts, text_w - indent)
        if y + lh > max_h - pad_y:
            break
        for i, parts in enumerate(wrapped):
            if y + lh > max_h - pad_y:
                break
            rows.append((line.kind if i == 0 else "more", fonts, y, lh, indent, parts))
            used_w = max(used_w, indent + round(sum(
                (fonts[1] if b else fonts[0]).getlength(t) for t, b in parts)))
            y += lh
    if not rows:
        return None
    box_w = min(max_w, used_w + 2 * pad_x)
    box_h = y + pad_y
    box, layer, background = _layered((box_w, box_h), round(px * 0.6), background_pct,
                                      opacity_pct)
    draw = ImageDraw.Draw(layer)
    for kind, fonts, top, lh, indent, parts in rows:
        if kind == "hr":
            mid = top + lh // 2
            draw.line((pad_x, mid, box_w - pad_x, mid), fill=MUTED, width=max(1, px // 12))
            continue
        x = pad_x
        d = shadow_px(px)
        targets = [(d, d, SHADOW)] if background < SHADOW_BELOW else []
        targets.append((0, 0, WHITE))
        for dx, dy, fill in targets:
            if kind == "li":
                _text(draw, (x + dx, top + dy), bullet.strip(), fonts[0], fill)
            cx = x + indent
            for text, bold in parts:
                f = fonts[1] if bold else fonts[0]
                _text(draw, (round(cx) + dx, top + dy), text, f, fill)
                cx += f.getlength(text)
    return _finish(box, layer, opacity_pct), (w - margin_x - box_w, margin_y)


@lru_cache(maxsize=8)
def _adhoc_icon(side: int) -> Image.Image:
    """The white MDI spotlight icon (same pictogram as in the web interface, ADR 0078)."""
    path = PACKAGE_DIR / "server" / "static" / "mdi" / "spotlight-beam.png"
    with Image.open(path) as source:
        return source.convert("RGBA").resize((side, side), Image.Resampling.LANCZOS)


def adhoc_badge(img: Image.Image) -> Image.Image:
    """The fixed spotlight badge in the top-left corner of a picture from an ad-hoc
    session (ADR 0049). It has a fixed place and size and ignores the overlay settings."""
    w, h = img.size
    side = max(32, round(min(w, h) * 0.075))
    margin = max(12, round(min(w, h) * 0.03))
    pad = max(5, round(side * 0.18))
    total = side + 2 * pad
    x0, y0 = margin, margin
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    draw.rounded_rectangle((x0, y0, x0 + total - 1, y0 + total - 1),
                           radius=round(total * 0.28), fill=(0, 0, 0, 160))
    icon = _adhoc_icon(side)
    layer.paste(icon, (x0 + pad, y0 + pad), icon)
    base = img.convert("RGBA")
    base.alpha_composite(layer)
    return base.convert(img.mode)


def touch_hint(size: tuple[int, int], side: str) -> tuple[Image.Image, tuple[int, int]]:
    """The arrow that answers a touch at once (ADR 0085): "left" or "right", RGBA, and its
    place at the middle of that edge."""
    w, h = size
    d = max(40, round(min(w, h) * 0.12))
    big = 4 * d  # drawn larger: smooth edges
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.ellipse((0, 0, big - 1, big - 1), fill=(0, 0, 0, 160))
    points = [(0.58, 0.28), (0.36, 0.5), (0.58, 0.72)]
    if side == "right":
        points = [(1 - x, y) for x, y in points]
    draw.line([(round(x * big), round(y * big)) for x, y in points],
              fill=(255, 255, 255, 255), width=round(big * 0.08), joint="curve")
    margin = max(12, round(min(w, h) * 0.03))
    return img.resize((d, d), Image.Resampling.LANCZOS), (
        margin if side == "left" else w - margin - d, (h - d) // 2)


def info_image(size: tuple[int, int], title: str, lines: list[str]) -> Image.Image:
    w, h = size
    img = Image.new("RGB", size, (16, 18, 24))
    draw = ImageDraw.Draw(img)
    big = _fitting_font(max(24, h // 10), [title], w * 0.94)
    small = _fitting_font(max(14, h // 30), lines, w * 0.94)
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
    landscape = w >= h
    n = max(1, len(steps))
    step_w = w // n if landscape else w
    big = _fitting_font(max(24, min(w, h) // 14), [title], w * 0.94)
    px = max(14, min(w, h) // 36)
    small = min(_fitting_font(px, footer or [], w * 0.94),
                _fitting_font(px, [ln for _, lines in steps for ln in lines], step_w * 0.94),
                key=lambda f: _line_height(f))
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
