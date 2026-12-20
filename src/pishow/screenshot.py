# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""A small copy of what the screen shows, for the live view (ADR 0061).

The display writes it after each new picture: the laid-out picture with the map or QR
code, the ad-hoc badge, the picture info and the info card, scaled to at most
``WIDTH`` pixels. The server serves it as ``/api/v1/images/{id}/screen`` while it
belongs to that picture.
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
    tmp = data_dir / (IMAGE + ".tmp")
    small.save(tmp, "JPEG", quality=80)
    os.replace(tmp, data_dir / IMAGE)
    meta = data_dir / (META + ".tmp")
    meta.write_text(json.dumps({"id": image_id}), encoding="utf-8")
    os.replace(meta, data_dir / META)


def path_for(data_dir: Path, image_id: int) -> Path | None:
    """The copy of the screen if it shows this picture, else None."""
    try:
        meta = json.loads((data_dir / META).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(meta, dict) or meta.get("id") != image_id:
        return None
    path = data_dir / IMAGE
    return path if path.is_file() else None
