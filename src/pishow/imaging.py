# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""Open, scale and lay out images with Pillow, with as little memory as possible.

A Pi Zero 2 W has 512 MB of RAM; a 24-megapixel JPEG fully decoded needs 72 MB. For JPEGs
``Image.draft`` lets libjpeg decode at 1/2, 1/4 or 1/8 of the size directly, which saves
most of the memory and time. Every image is reduced to the display size before anything
else happens.
"""

from __future__ import annotations

import logging
import os
import tempfile
from pathlib import Path

from PIL import Image, ImageFilter, ImageOps

log = logging.getLogger(__name__)

EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".tif", ".tiff"}
HEIF_EXTENSIONS = {".heic", ".heif"}

try:  # optional: iPhone photos
    import pillow_heif  # type: ignore[import-not-found]

    pillow_heif.register_heif_opener()
    EXTENSIONS |= HEIF_EXTENSIONS
    HEIF = True
except Exception:  # not installed, or no wheel for this Pi
    HEIF = False


def is_image(name: str) -> bool:
    return os.path.splitext(name)[1].lower() in EXTENSIONS and not name.startswith(".")


def open_image(path: Path | str, target: tuple[int, int] | None = None) -> Image.Image:
    """Open, decode at reduced size where possible, apply the EXIF orientation, return RGB."""
    img = Image.open(path)
    if target and img.format == "JPEG":
        # draft works on the stored (unrotated) size; allow for a 90° rotation
        side = max(target)
        img.draft("RGB", (side, side))
    img = ImageOps.exif_transpose(img)
    if img.mode not in ("RGB",):
        if img.mode in ("RGBA", "LA", "P") or "transparency" in img.info:
            img = img.convert("RGBA")
            background = Image.new("RGB", img.size, (0, 0, 0))
            background.paste(img, mask=img.getchannel("A"))
            img = background
        else:
            img = img.convert("RGB")
    return img


def _scaled(img: Image.Image, scale: float) -> Image.Image:
    size = (max(1, round(img.width * scale)), max(1, round(img.height * scale)))
    if size == img.size:
        return img
    if scale < 0.5:  # cheap pre-shrink, then a good filter for the last step
        img = img.reduce(max(1, int(1 / scale / 2)))
    return img.resize(size, Image.Resampling.LANCZOS)


def contain(img: Image.Image, size: tuple[int, int]) -> Image.Image:
    return _scaled(img, min(size[0] / img.width, size[1] / img.height))


def cover(img: Image.Image, size: tuple[int, int]) -> Image.Image:
    scaled = _scaled(img, max(size[0] / img.width, size[1] / img.height))
    left = (scaled.width - size[0]) // 2
    top = (scaled.height - size[1]) // 2
    return scaled.crop((left, top, left + size[0], top + size[1]))


def _blurred_background(img: Image.Image, size: tuple[int, int]) -> Image.Image:
    # blur a tiny version and scale it up: costs almost nothing even on a Pi Zero
    small = (max(1, size[0] // 24), max(1, size[1] // 24))
    bg = cover(img, small).filter(ImageFilter.GaussianBlur(2))
    bg = bg.resize(size, Image.Resampling.BILINEAR)
    return Image.eval(bg, lambda v: int(v * 0.55))


def compose(img: Image.Image, size: tuple[int, int], fit: str) -> Image.Image:
    """Lay out ``img`` on a canvas of exactly ``size`` (fit: blur, contain, cover or auto).

    ``auto`` fills the screen with pictures in its orientation (landscape on a landscape
    screen) and puts the others, and square ones, on a blurred background.
    """
    if fit == "auto":
        same = (img.width > img.height) == (size[0] > size[1]) and img.width != img.height
        fit = "cover" if same else "blur"
    if fit == "cover":
        return cover(img, size)
    fg = contain(img, size)
    if fg.size == size:
        return fg
    if fit == "blur" and abs(fg.width - size[0]) + abs(fg.height - size[1]) > 8:
        canvas = _blurred_background(img, size)
    else:
        canvas = Image.new("RGB", size, (0, 0, 0))
    canvas.paste(fg, ((size[0] - fg.width) // 2, (size[1] - fg.height) // 2))
    return canvas


def write_jpeg_atomic(img: Image.Image, dest: Path, quality: int = 82) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=dest.parent, prefix=".tmp-", suffix=".jpg")
    os.close(fd)
    try:
        img.save(tmp, "JPEG", quality=quality, optimize=True)
        os.replace(tmp, dest)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def make_preview(src: Path | str, dest: Path, max_px: int) -> None:
    """Scaled-down JPEG for the web pages (thumbnail or large preview)."""
    img = open_image(src, (max_px, max_px))
    img.thumbnail((max_px, max_px), Image.Resampling.LANCZOS)
    write_jpeg_atomic(img, dest)
