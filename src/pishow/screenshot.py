# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""A small copy of what the screen shows, for the live view (ADR 0061).

The display writes it after each new picture: the laid-out picture with the map or QR
code, the ad-hoc badge, the picture info and the info card, scaled to at most
``WIDTH`` pixels. The server serves it as ``/api/v1/images/{id}/screen`` while it
belongs to that picture. It is written into memory (the folder of ``cache.scratch_dir``),
not on the card, after every picture (ADR 0069); the data folder only when memory is
short.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

IMAGE = "screen.jpg"
META = "screen.json"
WIDTH = 960
SIZE_GUESS = 1024**2  # memory to ask for: the copy has some 100 KB


def _folders(data_dir: Path, write: bool = False) -> list[Path]:
    """Memory first, then the data folder (both processes run as the same user). Writing
    uses memory only while enough is free; reading always looks there."""
    from pishow import cache

    ram = cache.scratch_dir(data_dir, SIZE_GUESS) if write else cache.ram_folder()
    return [ram, data_dir] if ram not in (None, data_dir) else [data_dir]


def write(data_dir: Path, image_id: int, picture: Any,
          layers: list[tuple[Any, tuple[int, int]]],
          finish: Callable[[Any], Any] | None = None,
          visible: tuple[tuple[int, int], tuple[int, int]] | None = None) -> None:
    """Scale the picture (Pillow, screen size) with its RGBA layers at their places
    and replace the copy. Layers are scaled one by one: cheaper than the whole screen.
    ``finish`` draws on the scaled picture last (the ad-hoc badge). ``visible`` is the
    part of the screen that the frame does not cover, (size, top-left offset): the copy
    shows only that part, without the black covered edges."""
    from PIL import Image

    if visible is not None and visible[0] != picture.size:
        (w, h), (x0, y0) = visible
        picture = picture.crop((x0, y0, x0 + w, y0 + h))
        layers = [(layer, (x - x0, y - y0)) for layer, (x, y) in layers]
    scale = min(1.0, WIDTH / max(1, picture.width))
    size = (max(1, round(picture.width * scale)), max(1, round(picture.height * scale)))
    small = picture.convert("RGB").resize(size, Image.BILINEAR)
    for layer, (x, y) in layers:
        w, h = max(1, round(layer.width * scale)), max(1, round(layer.height * scale))
        part = layer.convert("RGBA").resize((w, h), Image.BILINEAR)
        small.paste(part, (round(x * scale), round(y * scale)), part)
    if finish is not None:
        small = finish(small)
    folders = _folders(data_dir, write=True)
    target = folders[0]
    # an older copy in the other folder must not answer for this picture (and goes)
    for other in [f for f in _folders(data_dir) if f != target]:
        (other / META).unlink(missing_ok=True)
        (other / IMAGE).unlink(missing_ok=True)
    tmp = target / (IMAGE + ".tmp")
    small.save(tmp, "JPEG", quality=80)
    # the old note goes first: in between, no picture is claimed by the new copy
    (target / META).unlink(missing_ok=True)
    os.replace(tmp, target / IMAGE)
    meta = target / (META + ".tmp")
    meta.write_text(json.dumps({"id": image_id}), encoding="utf-8")
    os.replace(meta, target / META)


def path_for(data_dir: Path, image_id: int) -> Path | None:
    """The copy of the screen if it shows this picture, else None."""
    for folder in _folders(data_dir):
        try:
            meta = json.loads((folder / META).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(meta, dict) and meta.get("id") == image_id:
            path = folder / IMAGE
            return path if path.is_file() else None
    return None
