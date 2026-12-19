# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""A small map of the country of a picture, with a dot where it was taken (ADR 0056).

``geodata/shapes.tsv`` (Natural Earth, built by tools/countries.py) holds the outlines.
A country with parts far away (France with French Guiana and Réunion, the USA with
Hawaii) is split into groups of parts that lie near each other; the map shows the group
of the picture. Longitudes are taken around the middle of that group, so that a country
across 180° (Russia, Fiji) stays in one piece. Nothing leaves the frame.
"""

from __future__ import annotations

import math
import threading
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

from pishow.paths import PACKAGE_DIR

GROUP_GAP = 0.25  # parts nearer than this share of the largest part form one group
SMALL = 0.05  # parts smaller than this share of the largest part do not link groups
NEAR_DEG = 0.5  # a point in the sea this near to a coast still belongs to that country
SUPERSAMPLE = 3
DOT = (229, 57, 53)  # red, like a pin on a map
_lock = threading.Lock()

Point = tuple[float, float]  # lon, lat


@dataclass
class Part:
    outer: list[Point]
    holes: list[list[Point]] = field(default_factory=list)
    box: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)  # lon0 lat0 lon1 lat1


def _box(points: list[Point]) -> tuple[float, float, float, float]:
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return min(xs), min(ys), max(xs), max(ys)


def _inside(lon: float, lat: float, ring: list[Point]) -> bool:
    found = False
    j = len(ring) - 1
    for i in range(len(ring)):
        (xi, yi), (xj, yj) = ring[i], ring[j]
        if (yi > lat) != (yj > lat) and lon < (xj - xi) * (lat - yi) / (yj - yi) + xi:
            found = not found
        j = i
    return found


def _wrap(lon: float, around: float) -> float:
    """``lon`` moved by 360° so that it is within 180° of ``around``."""
    while lon - around > 180:
        lon -= 360
    while lon - around < -180:
        lon += 360
    return lon


def _box_gap(a: tuple[float, float, float, float], b: tuple[float, float, float, float]
             ) -> float:
    """Distance in degrees between two boxes (0 when they overlap), across 180° too."""
    shift = _wrap((b[0] + b[2]) / 2, (a[0] + a[2]) / 2) - (b[0] + b[2]) / 2
    dx = max(0.0, a[0] - (b[2] + shift), (b[0] + shift) - a[2])
    dy = max(0.0, a[1] - b[3], b[1] - a[3])
    scale = math.cos(math.radians(min(80.0, abs((a[1] + a[3]) / 2))))
    return math.hypot(dx * scale, dy)


def _extent(box: tuple[float, float, float, float]) -> float:
    scale = math.cos(math.radians(min(80.0, abs((box[1] + box[3]) / 2))))
    return max((box[2] - box[0]) * scale, box[3] - box[1])


class Shapes:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or PACKAGE_DIR / "geodata" / "shapes.tsv"
        self._countries: dict[str, list[Part]] | None = None
        self._groups: dict[str, list[int]] = {}

    def countries(self) -> dict[str, list[Part]]:
        with _lock:
            if self._countries is None:
                countries: dict[str, dict[int, Part]] = {}
                with self.path.open(encoding="utf-8") as fh:
                    for line in fh:
                        if line.startswith("#"):
                            continue
                        code, number, hole, text = line.rstrip("\n").split("\t", 3)
                        points = [(int(x) / 100, int(y) / 100) for x, y in (
                            p.split(",") for p in text.split(" "))]
                        part = countries.setdefault(code, {}).get(int(number))
                        if hole == "1":
                            if part is not None:
                                part.holes.append(points)
                        else:
                            countries[code][int(number)] = Part(points, box=_box(points))
                self._countries = {c: [parts[k] for k in sorted(parts)]
                                   for c, parts in countries.items()}
            return self._countries

    def groups(self, code: str) -> list[int]:
        """Group number of each part of a country: parts near each other share one."""
        if code not in self._groups:
            parts = self.countries()[code]
            limit = GROUP_GAP * max(_extent(p.box) for p in parts)
            group = list(range(len(parts)))

            def find(i: int) -> int:
                while group[i] != i:
                    group[i] = group[group[i]]
                    i = group[i]
                return i

            # large parts link to each other, also in a chain (an archipelago); a small
            # part (a rock, an island) only joins the group of a large part near it, so
            # that it cannot bridge two far groups (Bear Island between Norway and
            # Svalbard)
            largest = max(_extent(p.box) for p in parts)
            big = [i for i, p in enumerate(parts) if _extent(p.box) >= SMALL * largest]
            for n, i in enumerate(big):
                for j in big[n + 1:]:
                    if find(i) != find(j) and _box_gap(parts[i].box, parts[j].box) <= limit:
                        group[find(j)] = find(i)
            for i in range(len(parts)):
                if i in big:
                    continue
                near = min(big, key=lambda j: _box_gap(parts[i].box, parts[j].box))
                if _box_gap(parts[i].box, parts[near].box) <= limit:
                    group[i] = find(near)
            self._groups[code] = [find(i) for i in range(len(parts))]
        return self._groups[code]

    def locate(self, lat: float, lon: float, hint: str = "") -> tuple[str, int] | None:
        """(country code, part number) of a point; ``hint``: the country from the place
        names (geo.py), tried first. A point near a coast counts for that coast."""
        countries = self.countries()
        order = ([hint] if hint in countries else []) + [c for c in countries if c != hint]
        for code in order:
            for i, part in enumerate(countries[code]):
                x0, y0, x1, y1 = part.box
                if not (y0 <= lat <= y1 and x0 <= lon <= x1):
                    continue
                if _inside(lon, lat, part.outer) and not any(
                        _inside(lon, lat, h) for h in part.holes):
                    return code, i
        best: tuple[float, str, int] | None = None
        scale = math.cos(math.radians(min(80.0, abs(lat))))
        for code in order:
            for i, part in enumerate(countries[code]):
                if _box_gap(part.box, (lon, lat, lon, lat)) > NEAR_DEG:
                    continue
                d = min(math.hypot((_wrap(x, lon) - lon) * scale, y - lat)
                        for x, y in part.outer)
                if d <= NEAR_DEG and (best is None or d < best[0]):
                    best = (d, code, i)
            if best is not None and code == hint:
                break  # the named country is near: no need to look at the others
        return (best[1], best[2]) if best else None

    def view(self, code: str, part: int) -> list[Part]:
        """The parts of the group of ``part``, with longitudes around its middle."""
        parts = self.countries()[code]
        groups = self.groups(code)
        mine = [parts[i] for i in range(len(parts)) if groups[i] == groups[part]]
        middle = (parts[part].box[0] + parts[part].box[2]) / 2
        out = []
        for p in mine:
            shift = _wrap((p.box[0] + p.box[2]) / 2, middle) - (p.box[0] + p.box[2]) / 2
            moved = [(x + shift, y) for x, y in p.outer]
            out.append(Part(moved, [[(x + shift, y) for x, y in h] for h in p.holes],
                            _box(moved)))
        return out


_shapes = Shapes()


def _radii(side: int) -> tuple[float, float]:
    """Radius of the dot and of its white ring."""
    r = max(3.0, side * 0.035)
    return r, r + max(1.5, r * 0.45)


@lru_cache(maxsize=16)
def _base(code: str, part: int, side: int
          ) -> tuple[Image.Image, tuple[float, float, float, float, float]]:
    """The silhouette of a group (RGBA, at most ``side`` pixels on its longer side) and
    the projection (lon0, lat1, scale, cos, pad) that turns a point into a pixel."""
    parts = _shapes.view(code, part)
    lon0 = min(p.box[0] for p in parts)
    lon1 = max(p.box[2] for p in parts)
    lat0 = min(p.box[1] for p in parts)
    lat1 = max(p.box[3] for p in parts)
    cos = math.cos(math.radians(min(80.0, abs((lat0 + lat1) / 2))))
    w, h = max(1e-6, (lon1 - lon0) * cos), max(1e-6, lat1 - lat0)
    pad = math.ceil(_radii(side)[1]) + 1  # room for the dot at the edge
    scale = (side - 2 * pad) / max(w, h)
    size = (max(1, round(w * scale)) + 2 * pad, max(1, round(h * scale)) + 2 * pad)
    big = (size[0] * SUPERSAMPLE, size[1] * SUPERSAMPLE)

    def px(p: Point) -> tuple[float, float]:
        return ((pad + (p[0] - lon0) * cos * scale) * SUPERSAMPLE,
                (pad + (lat1 - p[1]) * scale) * SUPERSAMPLE)

    mask = Image.new("L", big, 0)
    draw = ImageDraw.Draw(mask)
    for p in parts:
        draw.polygon([px(q) for q in p.outer], fill=255)
    for p in parts:
        for hole in p.holes:
            draw.polygon([px(q) for q in hole], fill=0)
    mask = mask.resize(size, Image.Resampling.LANCZOS)
    # a faint dark edge keeps the white land visible on a bright sky
    edge = mask.filter(ImageFilter.MaxFilter(3))
    tile = Image.new("RGBA", size, (0, 0, 0, 0))
    tile.putalpha(edge.point(lambda v: round(v * 0.45)))
    land = Image.new("RGBA", size, (255, 255, 255, 0))
    land.putalpha(mask.point(lambda v: round(v * 0.9)))
    tile.alpha_composite(land)
    return tile, (lon0, lat1, scale, cos, pad)


def country_map(lat: float, lon: float, side: int, hint: str = "",
                opacity_pct: int = 100, shapes: Shapes | None = None) -> Image.Image | None:
    """The map tile (RGBA) of the country at ``lat``/``lon`` with a dot on the point, at
    most ``side`` pixels on its longer side. None: no country there (sea, no GPS)."""
    if not (-90 <= lat <= 90 and -180 <= lon <= 180) or (lat == 0 and lon == 0):
        return None
    sh = shapes or _shapes
    found = sh.locate(lat, lon, (hint or "").upper())
    if found is None:
        return None
    code, part = found
    if sh is _shapes:
        tile, (lon0, lat1, scale, cos, pad) = _base(code, part, side)
    else:  # tests with their own outlines
        tile, (lon0, lat1, scale, cos, pad) = _base.__wrapped__(code, part, side)
    tile = tile.copy()
    middle = (sh.countries()[code][part].box[0] + sh.countries()[code][part].box[2]) / 2
    x = pad + (_wrap(lon, middle) - lon0) * cos * scale
    y = pad + (lat1 - lat) * scale
    r, ring = _radii(side)
    # the dot, drawn large and made small for soft edges
    k = 4
    d = math.ceil(ring * 2 + 2)
    dot = Image.new("RGBA", (d * k, d * k), (0, 0, 0, 0))
    dd = ImageDraw.Draw(dot)
    c = d * k / 2
    dd.ellipse((c - ring * k, c - ring * k, c + ring * k, c + ring * k), fill=(255, 255, 255, 255))
    dd.ellipse((c - r * k, c - r * k, c + r * k, c + r * k), fill=(*DOT, 255))
    dot = dot.resize((d, d), Image.Resampling.LANCZOS)
    at = (min(max(0, round(x - d / 2)), tile.width - d), min(max(0, round(y - d / 2)),
                                                           tile.height - d))
    tile.alpha_composite(dot, (max(0, at[0]), max(0, at[1])))
    if opacity_pct < 100:
        alpha = tile.getchannel("A").point(lambda v: round(v * max(0, opacity_pct) / 100))
        tile.putalpha(alpha)
    return tile
