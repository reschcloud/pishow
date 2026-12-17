# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""Place names from GPS coordinates, offline (ADR 0025).

``geodata/places.tsv`` (GeoNames, places with at least 1000 inhabitants) is sorted by
1-degree cells. The first lookup reads it once to note where each cell starts; each
lookup then reads only the 9 cells around the point. Nothing leaves the frame.
"""

from __future__ import annotations

import json
import math
import sqlite3
import threading
from functools import lru_cache
from importlib import resources
from pathlib import Path

MAX_KM = 25  # farther away (sea, desert, mountains): no place
EARTH_KM = 6371.0
BATCH = 500

_lock = threading.Lock()


def _data(name: str) -> Path:
    return Path(str(resources.files("pishow").joinpath("geodata", name)))


class Places:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or _data("places.tsv")
        self._cells: dict[tuple[int, int], tuple[int, int]] | None = None

    def _index(self) -> dict[tuple[int, int], tuple[int, int]]:
        with _lock:
            if self._cells is None:
                cells: dict[tuple[int, int], tuple[int, int]] = {}
                offset = 0
                with self.path.open("rb") as fh:
                    for line in fh:
                        if not line.startswith(b"#"):
                            lat, lon, _ = line.split(b"\t", 2)
                            key = (math.floor(int(lat) / 10000), math.floor(int(lon) / 10000))
                            start, _end = cells.get(key, (offset, offset))
                            cells[key] = (start, offset + len(line))
                        offset += len(line)
                self._cells = cells
            return self._cells

    def nearest(self, lat: float, lon: float) -> tuple[str, str] | None:
        """(place, ISO country code) of the nearest place within MAX_KM, or None."""
        if not (-90 <= lat <= 90 and -180 <= lon <= 180) or (lat == 0 and lon == 0):
            return None
        cells = self._index()
        best, best_km = None, MAX_KM
        cos_lat = math.cos(math.radians(lat))
        with self.path.open("rb") as fh:
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    key = (math.floor(lat) + dy, (math.floor(lon) + dx + 180) % 360 - 180)
                    span = cells.get(key)
                    if span is None:
                        continue
                    fh.seek(span[0])
                    for line in fh.read(span[1] - span[0]).decode("utf-8").splitlines():
                        plat, plon, name, cc = line.split("\t")
                        dlat = math.radians(int(plat) / 10000 - lat)
                        dlon = math.radians((int(plon) / 10000 - lon + 540) % 360 - 180)
                        km = EARTH_KM * math.hypot(dlat, dlon * cos_lat)
                        if km < best_km:
                            best, best_km = (name, cc), km
        return best


@lru_cache(maxsize=1)
def places() -> Places:
    return Places()


@lru_cache(maxsize=1)
def _countries() -> dict[str, dict[str, str]]:
    try:
        return json.loads(_data("countries.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def country(lang: str, code: str) -> str:
    names = _countries()
    return names.get(lang, names.get("en", {})).get(code, code)


def label(lang: str, place: str | None, code: str | None) -> str:
    """"Konstanz, Deutschland" from the stored place and country code."""
    if not place:
        return ""
    return f"{place}, {country(lang, code)}" if code else place


def fill(conn: sqlite3.Connection, lookup: Places | None = None, limit: int = 5000) -> int:
    """Find the place of rows with GPS coordinates that have none yet; returns how many
    rows were looked at. A row without a place nearby gets an empty one (not asked
    again)."""
    lookup = lookup or places()
    done = 0
    while done < limit:
        rows = conn.execute(
            "SELECT id, gps_lat, gps_lon FROM images WHERE gps_lat IS NOT NULL "
            "AND gps_lon IS NOT NULL AND geo_place IS NULL LIMIT ?", (BATCH,)).fetchall()
        if not rows:
            break
        updates = []
        for row in rows:
            try:
                found = lookup.nearest(float(row[1]), float(row[2]))
            except (OSError, ValueError):
                found = None
            updates.append((found[0] if found else "", found[1] if found else None, row[0]))
        conn.executemany("UPDATE images SET geo_place = ?, geo_country = ? WHERE id = ?",
                         updates)
        done += len(rows)
    return done
