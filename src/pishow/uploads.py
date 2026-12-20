# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""Pictures uploaded in the web interface or through the API, and the pictures of the
first start.

Uploads go into ``<data>/uploads``, which is the folder of the local source "uploads"
(created with the first upload). At the very first start the shipped pictures are copied
there too and the source is enabled. Each uploaded file is checked before it is kept:
a known picture type, a size limit, enough free space left on the SD card, and Pillow
must be able to read it.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import sqlite3
import unicodedata
from dataclasses import replace
from pathlib import Path
from typing import BinaryIO

from PIL import Image

from pishow import config as config_mod
from pishow import imaging
from pishow.config import Config, Source
from pishow.paths import PACKAGE_DIR, Paths

log = logging.getLogger(__name__)

SOURCE_ID = "uploads"
MAX_FILE_BYTES = 100 * 1024**2
KEEP_FREE_BYTES = 500 * 1024**2  # the frame, its index and the OS need room too


def folder(paths: Paths) -> Path:
    return paths.data_dir / "uploads"


def shipped() -> list[Path]:
    """The pictures delivered with pishow for the first start."""
    samples = PACKAGE_DIR / "samples"
    if not samples.is_dir():
        return []
    return sorted(Path(str(f)) for f in samples.iterdir() if imaging.is_image(f.name))


def source_name() -> str:
    return "Hochgeladen" if os.environ.get("LANG", "").startswith("de") else "Uploads"


def seed(paths: Paths) -> None:
    """Put the shipped pictures into uploads at the very first start and enable the source."""
    if paths.config_file.exists():
        return
    pictures = shipped()
    if not pictures:
        return
    target = folder(paths)
    target.mkdir(parents=True, exist_ok=True)
    for picture in pictures:
        tmp = target / f".{picture.name}.tmp{os.getpid()}"
        shutil.copyfile(picture, tmp)
        tmp.replace(target / picture.name)
    cfg = Config(sources=[Source(id=SOURCE_ID, name=source_name(), type="local",
                                 path=str(target))])
    if not paths.config_file.exists():  # the other process may have been faster
        config_mod.save(cfg, paths.config_file)
        log.info("first start: %d pictures in uploads", len(pictures))


def safe_name(name: str) -> str:
    """A plain file name from whatever the browser sent (no folders, no odd characters)."""
    name = name.replace("\\", "/").rsplit("/", 1)[-1]
    stem, dot, ext = name.rpartition(".")
    if not dot:
        stem, ext = name, ""
    stem = unicodedata.normalize("NFKD", stem).encode("ascii", "ignore").decode()
    stem = re.sub(r"[^A-Za-z0-9_-]+", "_", stem).strip("_.")[:80] or "picture"
    return f"{stem}.{ext.lower()}" if ext else stem


def room_for(paths: Paths, size: int) -> bool:
    target = folder(paths)
    target.mkdir(parents=True, exist_ok=True)
    return shutil.disk_usage(target).free - size >= KEEP_FREE_BYTES


def store(paths: Paths, filename: str, data: BinaryIO, size: int,
          max_bytes: int = MAX_FILE_BYTES) -> tuple[str, str]:
    """Keep one uploaded file. Returns (stored name, "") or (sent name, error code):
    ``type``, ``too_big``, ``disk_full``, ``not_image``."""
    name = safe_name(filename)
    if not imaging.is_image(name):
        return filename, "type"
    if size > min(max_bytes, MAX_FILE_BYTES):
        return filename, "too_big"
    if not room_for(paths, size):
        return filename, "disk_full"
    target = folder(paths)
    tmp = target / f".upload-{os.getpid()}-{id(data)}"
    try:
        with tmp.open("wb") as out:
            shutil.copyfileobj(data, out, 1024 * 1024)
        try:
            with Image.open(tmp) as img:
                img.verify()
        except Exception:
            return filename, "not_image"
        final = target / name
        stem, ext = final.stem, final.suffix
        n = 2
        while final.exists():
            final = target / f"{stem}-{n}{ext}"
            n += 1
        tmp.replace(final)
        return final.name, ""
    finally:
        tmp.unlink(missing_ok=True)


def with_source(cfg: Config, paths: Paths) -> Config:
    """Add the uploads source if absent; only the slideshow switches existing sources."""
    src = cfg.source(SOURCE_ID)
    if src is None:
        cfg = replace(cfg, sources=[*cfg.sources, Source(
            id=SOURCE_ID, name=source_name(), type="local", path=str(folder(paths)))])
    return cfg


def keep_source(cfg: Config, old: Config, paths: Paths) -> Config:
    """The uploads source cannot be deleted (ADR 0064): a configuration without it gets
    it back, with its old settings, or new as at the first start."""
    if cfg.source(SOURCE_ID) is not None:
        return cfg
    if (src := old.source(SOURCE_ID)) is not None:
        return replace(cfg, sources=[*cfg.sources, src])
    return with_source(cfg, paths)


def delete(paths: Paths, conn: sqlite3.Connection, image_ids: list[int]) -> int:
    """Delete uploaded pictures (file, row, previews); other pictures are left alone.
    Returns how many were deleted."""
    from pishow.indexer import PREVIEW_PX, preview_path

    base = folder(paths).resolve()
    deleted = 0
    for image_id in image_ids:
        row = conn.execute("SELECT path FROM images WHERE id = ? AND source_id = ?",
                           (image_id, SOURCE_ID)).fetchone()
        if row is None:
            continue
        path = Path(row[0])
        if path.resolve().parent != base:  # only files directly in the uploads folder
            continue
        path.unlink(missing_ok=True)
        conn.execute("DELETE FROM images WHERE id = ?", (image_id,))
        for kind in PREVIEW_PX:
            preview_path(paths, image_id, kind).unlink(missing_ok=True)
        deleted += 1
    return deleted


def pictures(conn: sqlite3.Connection, limit: int = 500,
             offset: int = 0) -> list[sqlite3.Row]:
    """The uploaded pictures, newest upload first."""
    return conn.execute(
        "SELECT id, relpath, title, taken_at, mtime FROM images WHERE source_id = ? "
        "ORDER BY mtime DESC, id DESC LIMIT ? OFFSET ?", (SOURCE_ID, limit, offset)).fetchall()


def count(conn: sqlite3.Connection) -> int:
    """How many uploaded pictures the index has."""
    return int(conn.execute("SELECT COUNT(*) FROM images WHERE source_id = ?",
                            (SOURCE_ID,)).fetchone()[0])
