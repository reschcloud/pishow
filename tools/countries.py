# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""Build the country outlines of pishow (src/pishow/geodata/shapes.tsv).

Input, downloaded by hand (public domain, see THIRD_PARTY_NOTICES.md):

    https://raw.githubusercontent.com/nvkelso/natural-earth-vector/v5.1.2/geojson/
        ne_50m_admin_0_countries.geojson

    python tools/countries.py ne_50m_admin_0_countries.geojson

shapes.tsv has one ring per line, "CC PART HOLE POINTS" with tabs: the ISO country code
(ISO_A2_EH), the number of the polygon within the country, 1 for a hole, and the points
as "lon,lat" in 1/100 degree separated by spaces. Each ring is simplified with
Douglas-Peucker to 0.3 % of its own size, so that a small island keeps its shape when the
map shows only its part of the country (geomap.py, ADR 0056).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "src" / "pishow" / "geodata" / "shapes.tsv"
RELATIVE = 0.003  # tolerance: share of the ring's larger side
MIN_TOLERANCE = 0.01  # degree
MIN_EXTENT = 0.03  # degree; smaller rings (rocks, reefs) are left out
HEADER = ("# pishow country outlines: Natural Earth 1:50m admin 0 countries v5.1.2, public\n"
          "# domain (https://www.naturalearthdata.com/). Columns: ISO country code, polygon,\n"
          "# hole (1), points lon,lat in 1/100 degree. Built by tools/countries.py.\n")


def _distance(p: tuple[float, float], a: tuple[float, float], b: tuple[float, float]) -> float:
    (x, y), (x1, y1), (x2, y2) = p, a, b
    dx, dy = x2 - x1, y2 - y1
    if dx == dy == 0:
        return ((x - x1) ** 2 + (y - y1) ** 2) ** 0.5
    t = max(0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / (dx * dx + dy * dy)))
    return ((x - x1 - t * dx) ** 2 + (y - y1 - t * dy) ** 2) ** 0.5


def simplify(points: list[tuple[float, float]], tolerance: float) -> list[tuple[float, float]]:
    """Douglas-Peucker without recursion; the first and the last point stay."""
    if len(points) < 3:
        return points
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        first, last = stack.pop()
        best, index = 0.0, 0
        for i in range(first + 1, last):
            d = _distance(points[i], points[first], points[last])
            if d > best:
                best, index = d, i
        if best > tolerance:
            keep[index] = True
            stack += [(first, index), (index, last)]
    return [p for p, k in zip(points, keep, strict=True) if k]


def main(source: Path) -> None:
    data = json.loads(source.read_text(encoding="utf-8"))
    lines: list[str] = []
    parts: dict[str, int] = {}
    for feature in data["features"]:
        code = feature["properties"].get("ISO_A2_EH") or ""
        if len(code) != 2 or not code.isalpha():
            continue  # disputed areas without a code
        geometry = feature["geometry"]
        polygons = geometry["coordinates"] if geometry["type"] == "MultiPolygon" else [
            geometry["coordinates"]]
        for polygon in polygons:
            outer = polygon[0]
            xs, ys = [p[0] for p in outer], [p[1] for p in outer]
            extent = max(max(xs) - min(xs), max(ys) - min(ys))
            if extent < MIN_EXTENT and len(polygons) > 1:
                continue
            number = parts.get(code, 0)
            parts[code] = number + 1
            for hole, ring in enumerate(polygon):
                rx, ry = [p[0] for p in ring], [p[1] for p in ring]
                size = max(max(rx) - min(rx), max(ry) - min(ry))
                if hole and size < MIN_EXTENT:
                    continue
                tolerance = max(MIN_TOLERANCE, size * RELATIVE)
                points = simplify([(p[0], p[1]) for p in ring], tolerance)
                ints: list[tuple[int, int]] = []
                for x, y in points:
                    q = (round(x * 100), round(y * 100))
                    if not ints or ints[-1] != q:
                        ints.append(q)
                if len(ints) < 4:  # a triangle and its closing point at least
                    continue
                text = " ".join(f"{x},{y}" for x, y in ints)
                lines.append(f"{code}\t{number}\t{1 if hole else 0}\t{text}\n")
    lines.sort(key=lambda line: line.split("\t", 3)[:3])
    with OUT.open("w", encoding="utf-8", newline="\n") as out:
        out.write(HEADER)
        out.writelines(lines)
    print(f"{OUT}: {len(parts)} countries, {len(lines)} rings")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(Path(sys.argv[1]))
