# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""Open, scale and lay out images with Pillow, with as little memory as possible.

A Pi Zero 2 W has 512 MB of RAM; a 24-megapixel JPEG fully decoded needs 72 MB. For JPEGs
``Image.draft`` lets libjpeg decode at 1/2, 1/4 or 1/8 of the size directly, which saves
most of the memory and time. Every image is reduced to the display size before anything
else happens.
"""

from __future__ import annotations

import ctypes
import errno
import fcntl
import functools
import logging
import os
import shutil
import tempfile
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import ParamSpec, TypeVar

from PIL import Image, ImageFilter, ImageOps

from pishow import config as config_mod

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


P = ParamSpec("P")
R = TypeVar("R")
_decoding = threading.RLock()
_depth = 0  # of ``_decoding``: only its owner reads and changes it
# Pillow calls a JPEG with a second picture in it (phones, cameras) "MPO"; ``draft`` works
JPEG_FORMATS = ("JPEG", "MPO")
LARGE_PIXELS = 4_000_000  # more than this after ``draft``: mind the memory
SPARE_BYTES = 32 * 1024**2  # stays free besides the picture

try:
    _malloc_trim = ctypes.CDLL(None).malloc_trim
except (AttributeError, OSError, TypeError):  # not glibc
    _malloc_trim = None


@contextmanager
def _alone() -> Iterator[None]:
    """Only one thread of the display and the server together decodes here: one picture may
    take half of the memory (ADR 0088, 0090). Afterwards the free memory goes back to the
    system; glibc would keep it for the thread that used it."""
    global _depth
    with _decoding:
        lock = _lock_file() if _depth == 0 else None
        _depth += 1
        try:
            yield
        finally:
            _depth -= 1
            if _malloc_trim is not None:
                _malloc_trim(0)
            if lock is not None:
                os.close(lock)  # ends the lock


def _lock_file() -> int | None:
    """The lock between the two processes, in memory; None if it cannot be had."""
    from pishow.cache import ram_folder

    folder = ram_folder()
    if folder is None:
        return None
    try:
        fd = os.open(folder / "decode.lock", os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o600)
    except OSError:
        return None
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
    except OSError:
        os.close(fd)
        return None
    return fd


def _one_at_a_time(func: Callable[P, R]) -> Callable[P, R]:
    @functools.wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        with _alone():
            return func(*args, **kwargs)
    return wrapper


def is_image(name: str) -> bool:
    return os.path.splitext(name)[1].lower() in EXTENSIONS and not name.startswith(".")


class TooLarge(Exception):
    """More pixels than this device can decode safely."""


class LowMemory(MemoryError):
    """Not enough free memory for this picture now; later it may fit."""


def _meminfo() -> dict[str, int]:
    """/proc/meminfo in bytes; empty where unknown."""
    try:
        with open("/proc/meminfo") as fh:
            return {line.split(":")[0]: int(line.split()[1]) * 1024 for line in fh}
    except (OSError, ValueError, IndexError):
        return {}


def _memory_total() -> int:
    return _meminfo().get("MemTotal") or 4 * 1024**3


def max_pixels() -> int:
    """Pixels one picture may have after ``draft``: decoded as RGBA plus a copy, it may
    take half of the memory (Pi Zero 2 W: 32 MP; a PNG has no ``draft``)."""
    return _memory_total() // 2 // 8


def _held(img: Image.Image) -> int:
    """Bytes libjpeg holds while it decodes a progressive JPEG: 2 for each value of the
    picture in full size, whatever ``draft`` says. Call it before ``draft``, which changes
    the size. 24 megapixels: 72 MB (4:2:0) to 144 MB (4:4:4)."""
    if img.format not in JPEG_FORMATS or not img.info.get("progressive"):
        return 0
    pixels = img.size[0] * img.size[1]
    try:
        planes = [h * v for _, h, v, *_ in img.layer]  # type: ignore[attr-defined]
        return int(pixels * 2 * sum(planes) / max(planes))
    except (AttributeError, TypeError, ValueError, ZeroDivisionError):
        return pixels * 6


def _check_memory(img: Image.Image, held: int = 0) -> None:
    """Before decoding a large picture: raise instead of getting a process killed. Pillow
    takes 4 bytes per pixel, the HEIF decoder about as much again beside it; ``held`` comes
    on top (``_held``). Swap counts a third: on a Raspberry Pi it is compressed memory
    (zram)."""
    pixels = img.size[0] * img.size[1]
    if pixels > max_pixels() or held > _memory_total() // 2:
        raise TooLarge(f"{img.size[0]}×{img.size[1]} pixels: too large for this frame")
    need = pixels * (9 if img.format in ("HEIF", "AVIF") else 5) + held + SPARE_BYTES
    if not _is_large(img, held) or "MemAvailable" not in (info := _meminfo()):
        return
    if info["MemAvailable"] + info.get("SwapFree", 0) // 3 < need:
        raise LowMemory(f"{img.size[0]}×{img.size[1]} pixels: not enough free memory")


def _is_large(img: Image.Image, held: int) -> bool:
    return img.size[0] * img.size[1] > LARGE_PIXELS or held > LARGE_PIXELS * 4


def _shrunk(img: Image.Image, side: int) -> Image.Image:
    """Decode a large picture and reduce it at once to at least ``side`` pixels on both
    sides, before anything makes a copy in full size. The EXIF orientation stays noted."""
    if img.size[0] * img.size[1] <= LARGE_PIXELS:
        return img
    orientation = img.getexif().get(0x0112)
    factor = min(img.size) // max(1, side)
    if factor < 2:
        return img
    if img.mode in ("P", "PA", "1") or "transparency" in img.info:
        small = img.convert("RGBA")
        img.close()
        small = small.reduce(factor)
    elif img.mode in ("RGB", "RGBA", "L", "LA", "CMYK", "YCbCr"):
        small = img.reduce(factor)
        img.close()
    else:
        return img
    if orientation:
        small.getexif()[0x0112] = orientation
    return small


def open_image(path: Path | str, target: tuple[int, int] | None = None) -> Image.Image:
    """Open, decode at reduced size where possible, apply the EXIF orientation, return RGB.
    Raises TooLarge for a picture that would not fit into memory: decoding it would get the
    process killed, again in every round."""
    img = Image.open(path)
    held = _held(img)
    if target and img.format in JPEG_FORMATS:
        # draft works on the stored (unrotated) size; allow for a 90° rotation
        side = max(target)
        img.draft("RGB", (side, side))
    try:
        if _is_large(img, held):
            with _alone():
                _check_memory(img, held)  # inside: another picture has given its memory back
                if target:
                    img = _shrunk(img, max(target))
                img.load()
        else:
            _check_memory(img)
    except (TooLarge, LowMemory):
        img.close()
        raise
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


@_one_at_a_time
def fingerprint_image(img: Image.Image) -> str | None:
    """A 64-bit difference hash of a picture (16 hex digits), used to find duplicates."""
    try:
        held = _held(img)
        if img.format in JPEG_FORMATS:
            img.draft("RGB", (32, 32))
        _check_memory(img, held)
        img = _shrunk(img, 256)
        rgb = ImageOps.exif_transpose(img).convert("RGB").resize(
            (9, 8), Image.Resampling.BILINEAR)
        values = list(rgb.convert("L").tobytes())
        bits = 0
        for y in range(8):
            row = y * 9
            for x in range(8):
                if values[row + x] > values[row + x + 1]:
                    bits |= 1 << (y * 8 + x)
        mean = rgb.resize((1, 1), Image.Resampling.BILINEAR).getpixel((0, 0))
        return f"{bits:016x}{mean[0]:02x}{mean[1]:02x}{mean[2]:02x}"
    except LowMemory:
        raise
    except Exception:
        log.debug("fingerprint failed", exc_info=True)
        return None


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


shape = config_mod.shape  # "landscape", "portrait" or "square" (ADR 0065)


def compose(img: Image.Image, size: tuple[int, int], fit: str) -> Image.Image:
    """Lay out ``img`` on a canvas of exactly ``size`` (fit: blur, contain, cover, auto or
    matching).

    ``auto`` fills the screen with pictures in its orientation (landscape on a landscape
    screen) and puts the others, and square ones, on a blurred background. ``matching``
    shows only pictures in the orientation of the screen and square ones (the playlist
    leaves out the others) and fills the screen with them; a picture of the other
    orientation that comes anyway (a picture address) gets the blurred background.
    """
    if fit == "matching":
        kind = shape(img.width, img.height)
        fit = "cover" if kind in ("square", shape(*size)) else "blur"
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


def move_file(src: Path, dest: Path) -> None:
    """``os.replace``, also across file systems (an original in memory, ADR 0069): then
    copied beside ``dest`` first, so that ``dest`` is never half written."""
    try:
        os.replace(src, dest)
    except OSError as exc:
        if exc.errno != errno.EXDEV:
            raise
        fd, tmp = tempfile.mkstemp(dir=dest.parent, prefix=".move-", suffix=".part")
        os.close(fd)
        try:
            shutil.copyfile(src, tmp)
            os.replace(tmp, dest)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
        Path(src).unlink(missing_ok=True)


@_one_at_a_time
def scale_for_screen(src: Path, dest: Path, screen: tuple[int, int], quality: int = 90) -> None:
    """Write ``src`` as a JPEG that just covers ``screen`` in either orientation (the
    frame may be turned, and "fill" crops). A JPEG that is not larger stays as it is;
    other formats (HEIC, PNG, …) always become a JPEG, which decodes faster on a Pi.
    ``quality`` is the JPEG quality (1–100). EXIF stays (orientation applied); XMP is
    read from the original before."""
    long_side, short_side = max(screen), min(screen)
    with Image.open(src) as probe:
        width, height = probe.size
        fmt = probe.format
    w, h = (width, height) if width >= height else (height, width)
    scale = max(long_side / w, short_side / h)
    if scale >= 1 and fmt in JPEG_FORMATS:
        if src != dest:
            dest.parent.mkdir(parents=True, exist_ok=True)
            move_file(src, dest)
        return
    with Image.open(src) as raw:
        exif = raw.getexif()
    del raw  # a PNG is decoded by now: its pixels must not stay beside the next copy
    # draft decodes JPEGs at 1/2, 1/4 … but never below the long side of the screen
    img = open_image(src, (long_side, long_side))
    factor = max(long_side / max(img.size), short_side / min(img.size))
    if factor < 1:
        img = img.resize((max(1, round(img.width * factor)),
                          max(1, round(img.height * factor))), Image.Resampling.LANCZOS)
    exif[0x0112] = 1  # the pixels are turned already
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=dest.parent, prefix=".scale-", suffix=".part")
    os.close(fd)
    try:
        img.save(tmp, "JPEG", quality=quality, exif=exif.tobytes())
        with open(tmp, "rb") as fh:
            os.fsync(fh.fileno())
        os.replace(tmp, dest)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


@_one_at_a_time
def make_preview(src: Path | str, dest: Path, max_px: int) -> None:
    """Scaled-down JPEG for the web pages (thumbnail or large preview)."""
    img = open_image(src, (max_px, max_px))
    img.thumbnail((max_px, max_px), Image.Resampling.LANCZOS)
    write_jpeg_atomic(img, dest)
