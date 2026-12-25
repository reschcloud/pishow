# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""Keep the image table in step with the folders of all enabled sources.

A scan walks every folder, reads metadata only for new or changed files (size or mtime
differ) and removes rows of files that are gone. Thumbnails are made in the same pass,
because the file is open anyway when it is new.
"""

from __future__ import annotations

import logging
import os
import sqlite3
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from pishow import config as config_mod
from pishow import geo, imaging
from pishow.cache import THUMB_PX, ensure_address_row, is_cached_source, now_iso
from pishow.config import Config, Source
from pishow.paths import Paths

log = logging.getLogger(__name__)

# previews for the web pages: kind -> longest side in px; s and m are made on demand from
# a larger preview (the live view: list 72 px wide, picture about 900 px)
PREVIEW_PX = {"t": THUMB_PX, "l": 1600, "s": 160, "m": 960}
PREVIEW_FROM = {"s": ("t", "l"), "m": ("l",)}
META_REV = 3  # raise when read_metadata learns new fields: rows are read again
_SKIP_DIRS = {"@eaDir", "#recycle", "$RECYCLE.BIN", "lost+found", "System Volume Information"}


def source_root(paths: Paths, src: Source) -> Path:
    return Path(src.path) if src.type == "local" else paths.library / src.id


def preview_path(paths: Paths, image_id: int, kind: str) -> Path:
    return paths.thumbs / str(image_id // 1000) / f"{image_id}-{kind}.jpg"


def _walk(root: Path, errors: list[OSError]) -> Iterator[tuple[Path, os.stat_result]]:
    """The pictures under ``root``. A folder or file that cannot be read goes into
    ``errors``: the scan must then not take its pictures for removed."""
    def failed(exc: OSError) -> None:
        log.warning("index: %s", exc)
        errors.append(exc)

    for dirpath, dirnames, filenames in os.walk(root, onerror=failed):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith(".") and d not in _SKIP_DIRS)
        for name in sorted(filenames):
            if not imaging.is_image(name):
                continue
            full = Path(dirpath) / name
            try:
                st = full.stat()
            except FileNotFoundError:  # removed during the scan
                continue
            except OSError as exc:
                failed(exc)
                continue
            if st.st_size > 0:
                yield full, st


@dataclass
class ScanResult:
    seen: int = 0
    added: int = 0
    updated: int = 0
    removed: int = 0
    broken: int = 0


def _index_file(conn: sqlite3.Connection, src: Source, root: Path, full: Path,
                st: os.stat_result, scan: int, existing: sqlite3.Row | None) -> str:
    from pishow.cache import read_fields

    status, fields = read_fields(src, full, st)
    row = {
        "source_id": src.id, "path": str(full), "relpath": str(full.relative_to(root)),
        "size": st.st_size, "mtime": st.st_mtime, "status": status, "indexed_at": now_iso(),
        "scan": scan, "meta_rev": META_REV, **fields,
    }
    cols = ", ".join(row)
    marks = ", ".join(f":{c}" for c in row)
    if existing is None:
        row["added_at"] = row["indexed_at"]
        cols, marks = cols + ", added_at", marks + ", :added_at"
        conn.execute(f"INSERT INTO images ({cols}) VALUES ({marks})", row)
        return "added" if status == "ok" else "broken"
    # columns of the old metadata that the new read did not produce are cleared
    blank = {c: None for c in (
        "taken_at", "width", "height", "camera", "artist", "lens", "exposure_time", "f_number",
        "iso", "focal_length", "gps_lat", "gps_lon", "title", "description", "keywords",
        "rating", "place", "fingerprint",
    ) if c not in row}
    row.update(blank)
    sets = ", ".join(f"{c} = :{c}" for c in row)
    conn.execute(f"UPDATE images SET {sets} WHERE id = :id", {**row, "id": existing["id"]})
    return "updated" if status == "ok" else "broken"


class Indexer:
    def __init__(self, paths: Paths, conn: sqlite3.Connection) -> None:
        self.paths = paths
        self.conn = conn
        self._lock = threading.Lock()
        self.running = False
        self.last_result: ScanResult | None = None
        self.last_finished: str | None = None

    def scan(self, cfg: Config, only: str | None = None, settle_s: float = 0) -> ScanResult:
        """Scan all enabled sources (or just ``only``). Serialized; safe to call from threads.
        ``settle_s``: skip files changed within the last seconds (a sync is writing them)."""
        with self._lock:
            self.running = True
            try:
                result = self._scan(cfg, only, settle_s)
                try:  # places of new GPS positions (also of remote pictures loaded since)
                    geo.fill(self.conn)
                except Exception:
                    log.exception("places from GPS")
            finally:
                self.running = False
            self.last_result, self.last_finished = result, now_iso()
            return result

    def _scan(self, cfg: Config, only: str | None, settle_s: float = 0) -> ScanResult:
        result = ScanResult()
        settled_before = time.time() - settle_s if settle_s else None
        max_bytes = cfg.system.max_file_mb * 1024**2
        conn = self.conn
        # every source, also those left out of the slideshow: they keep their rows
        # (favorites, hidden pictures) and the slideshow settings show their count
        # (ADR 0032); only removed sources lose them
        active = list(cfg.sources)
        ids = [s.id for s in cfg.sources]
        # a config file that cannot be parsed reads as "no sources": keep every row then
        if config_mod.readable(self.paths.config_file):
            stale = conn.execute(
                f"SELECT id FROM images WHERE source_id NOT IN ({','.join('?' * len(ids))})",
                ids).fetchall()
            self._delete(row["id"] for row in stale)
            result.removed += len(stale)
        scan = int(conn.execute("SELECT COALESCE(MAX(scan), 0) + 1 FROM images").fetchone()[0])
        for src in active:
            if only and src.id != only:
                continue
            if is_cached_source(src):
                continue  # rows come from the listing of the folder (cache.py, ADR 0018)
            if src.on_demand:  # one row; the display loads the picture (ADR 0033)
                ensure_address_row(conn, self.paths, cfg, src)
                continue
            root = source_root(self.paths, src)
            if not root.is_dir():
                # an unmounted disk must not empty the slideshow: keep the rows
                log.warning("index: %s (%s) is not a folder – skipped", root, src.id)
                continue
            new_thumbs: list[tuple[int, Path]] = []
            # the rows seen in this scan are kept in memory, not marked in the database:
            # marking rewrote every row of the source each 15 min (SD card wear, ADR 0069)
            seen_ids: set[int] = set()
            indexed = {r["path"]: r for r in conn.execute(
                "SELECT id, path, size, mtime, meta_rev FROM images WHERE source_id = ?",
                (src.id,))}
            errors: list[OSError] = []
            for full, st in _walk(root, errors):
                if st.st_size > max_bytes:
                    continue
                result.seen += 1
                existing = indexed.get(str(full))
                if existing is None:  # an overlapping folder may already own the path
                    existing = conn.execute(
                        "SELECT id, size, mtime, meta_rev FROM images WHERE path = ?", (str(full),)
                    ).fetchone()
                unsettled = settled_before is not None and st.st_mtime > settled_before
                same_file = existing is not None and (existing["size"] == st.st_size
                                                      and existing["mtime"] == st.st_mtime)
                if existing and (unsettled or (same_file and existing["meta_rev"] >= META_REV)):
                    seen_ids.add(existing["id"])
                    continue
                if unsettled:
                    continue
                try:
                    outcome = _index_file(conn, src, root, full, st, scan, existing)
                except imaging.LowMemory as exc:  # the next scan tries again
                    log.warning("index: %s: %s", full, exc)
                    if existing:
                        seen_ids.add(existing["id"])
                    continue
                setattr(result, outcome, getattr(result, outcome) + 1)
                image_id = existing["id"] if existing else conn.execute(
                    "SELECT id FROM images WHERE path = ?", (str(full),)).fetchone()["id"]
                seen_ids.add(image_id)
                if same_file:
                    continue  # only the metadata was read again; previews stay valid
                for kind in PREVIEW_PX:
                    preview_path(self.paths, image_id, kind).unlink(missing_ok=True)
                if outcome != "broken":
                    new_thumbs.append((image_id, full))
            gone = [r["id"] for r in indexed.values() if r["id"] not in seen_ids]
            if errors or not root.is_dir():
                # a read error (USB disk, network mount) or a folder that went away during
                # the scan: what was not seen may still be there (favorites, previews)
                if gone:
                    log.warning("index: %s – %d read errors; %d pictures kept", src.id,
                                len(errors), len(gone))
                gone = []
            self._delete(iter(gone))
            result.removed += len(gone)
            for image_id, full in new_thumbs:
                self.ensure_preview(image_id, full, "t")
        log.info("index: %s", result)
        return result

    def forget_source(self, source_id: str) -> None:
        """Remove all rows of a source (its folder moved to another place)."""
        with self._lock:
            rows = self.conn.execute(
                "SELECT id FROM images WHERE source_id = ?", (source_id,)).fetchall()
            self._delete(row["id"] for row in rows)

    def _delete(self, image_ids: Iterator[int]) -> None:
        for image_id in image_ids:
            self.conn.execute("DELETE FROM images WHERE id = ?", (image_id,))
            for kind in PREVIEW_PX:
                preview_path(self.paths, image_id, kind).unlink(missing_ok=True)

    def ensure_preview(self, image_id: int, src: Path, kind: str) -> Path | None:
        dest = preview_path(self.paths, image_id, kind)
        if dest.exists():
            return dest
        for larger in PREVIEW_FROM.get(kind, ()):  # cheaper, and no original needed
            if preview_path(self.paths, image_id, larger).exists():
                src = preview_path(self.paths, image_id, larger)
                break
        try:
            imaging.make_preview(src, dest, PREVIEW_PX[kind])
        except Exception as exc:
            log.warning("preview of %s failed: %s", src, exc)
            return None
        return dest
