# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""Picture cache for remote folders (ADR 0018).

The server lists a remote folder (``rclone lsjson``) and keeps one row per picture in the
``images`` table, without the file. A picture is loaded from the source when it is needed
(the display loads the next picture while the current one is shown, the web pages load
an original on request) and then stays in ``library/<source id>/`` on the card, or in
``<cache_dir>/pishow-cache/<source id>/`` on a USB drive (``root``). When the
cache is over its limit, the pictures loaded first leave first; the two loaded last (the
shown and the next picture) always stay. With the cache off the limit is 0, so only these
two are on the card.

A picture address (``image_url``, ADR 0033) has one row and no sync: ``fetch`` asks the
address again every time the picture is needed, with the ETag and date of the last answer,
and keeps a copy like any cached picture; by default it is scaled to the screen (ADR 0041
makes scaling and JPEG quality settings).

Both processes use this module; every file is written under a temporary name and renamed,
so that a power loss leaves either the old state or a whole file.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import re
import selectors
import shutil
import sqlite3
import subprocess
import tempfile
import threading
import time
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TypeGuard

from PIL import Image, ImageStat

from pishow import credentials, imaging, stats, usb
from pishow.config import GALLERY_TYPES, WEBCAM_TYPES, Config, Source, System
from pishow.paths import Paths

log = logging.getLogger(__name__)

# remote lists: the sync reads the list, pictures come when they are needed
CACHED_TYPES = ("nextcloud_share", "webdav", "sftp", "smb", *GALLERY_TYPES, *WEBCAM_TYPES)
FETCH_TIMEOUT_S = 45  # no data for this long: the source does not answer (ADR 0058)
TRANSFER_LIMIT_S = 180  # a transfer that still runs after this is given up, source online
FRESH_S = 120  # a file loaded or written this recently is in use: eviction and clean-up wait
PROBE_EVERY_S = 60
AUTO_SHARE = 0.5  # automatic limit: at most half of the card …
AUTO_SHARE_DRIVE = 0.9  # … or 90 % of a drive of its own …
RESERVE_BYTES = 1024**3  # … and 1 GB stays free
KEEP_NEWEST = 2  # the shown and the next picture
THUMB_PX = 480  # the thumbnail of the web pages (indexer.PREVIEW_PX["t"])
# Originals wait in memory, not on the card, while they are scaled (ADR 0069): the card
# gets only the copy in screen size. A file larger than this, or too little free memory,
# falls back to the card.
RAM_DIR = Path("/dev/shm")
RAM_MAX_BYTES = 64 * 1024**2
RAM_SPARE_BYTES = 128 * 1024**2  # memory that must stay free besides 3 times the file
ADDRESS_GUESS_BYTES = 16 * 1024**2  # a picture address does not say its size in advance
LIVE_FOLDER = "live"  # copies of pictures that change, in memory (ADR 0082)
URL_FILE = "picture.jpg"  # the one picture of a picture address (ADR 0033)
URL_TIMEOUT_S = 20  # a camera that does not answer must not hold up the slideshow
# a webcam picture darker than this mean brightness (0–255) is night: skipped (ADR 0081)
DARK_MEAN = 20
# the directory knows these of a webcam; the picture file must not replace them
WEBCAM_FIELDS = ("title", "place", "gps_lat", "gps_lon", "artist", "description",
                 "keywords", "fingerprint")


class FetchError(Exception):
    """The picture could not be loaded. ``offline``: the source did not answer;
    ``gone``: the source answered that the file is not there (any more); ``slow``: data
    came, but the whole file did not within ``TRANSFER_LIMIT_S``."""

    def __init__(self, message: str, offline: bool = True, gone: bool = False,
                 slow: bool = False) -> None:
        super().__init__(message)
        self.offline = offline and not gone and not slow
        self.gone = gone
        self.slow = slow


class ListingError(Exception):
    pass


def is_cached_source(src: Source | None) -> TypeGuard[Source]:
    return src is not None and src.type in CACHED_TYPES


def now_iso() -> str:
    """The time now in UTC, to the second (the format of the time columns)."""
    return datetime.now(UTC).isoformat(timespec="seconds")


# ---------------------------------------------------------------------------- place
DRIVE_FOLDER = "pishow-cache"


def drive_problem(cfg: Config, paths: Paths) -> str | None:
    """Why the configured cache drive cannot be used now (None: it can, or none is set).

    The folder must be on another file system than /var/lib/pishow: a folder below an
    unmounted mount point is on the card, and the cache must not fill the card there."""
    if not cfg.system.cache_dir:
        return None
    folder = Path(cfg.system.cache_dir)
    if folder == usb.MOUNT_POINT and not os.path.ismount(folder):
        # the USB cache drive (ADR 0024): pulled out, ejected, or the keeper mounts it
        if not usb.LABEL_DEVICE.exists():
            return "unplugged"
        return "ejected" if usb.ejected_flag(paths.data_dir).exists() else "not_mounted"
    try:
        if not folder.is_absolute() or not folder.is_dir():
            return "missing"
        if folder.stat().st_dev == paths.data_dir.stat().st_dev:
            return "not_mounted"
        target = folder / DRIVE_FOLDER
        target.mkdir(exist_ok=True)
        if not os.access(target, os.W_OK | os.X_OK):
            return "not_writable"
    except PermissionError:
        return "not_writable"
    except OSError:
        return "missing"
    return _probe(target)


_probes: dict[str, tuple[float, str | None]] = {}


def _probe(target: Path) -> str | None:
    """Write and delete a small file (at most once a minute): a stick pulled without
    unmounting still looks like a folder, but every write fails."""
    key = str(target)
    seen = _probes.get(key)
    if seen and time.monotonic() - seen[0] < PROBE_EVERY_S:
        return seen[1]
    result: str | None = None
    try:
        fd, name = tempfile.mkstemp(dir=target, prefix=".probe.")
        os.close(fd)
        os.unlink(name)
    except PermissionError:
        result = "not_writable"
    except OSError:
        result = "missing"
    _probes[key] = (time.monotonic(), result)
    return result


def drives(mounts: str = "/proc/mounts") -> list[str]:
    """Mount points of drives that can hold the cache (USB sticks and disks below /media
    and /mnt)."""
    try:
        lines = Path(mounts).read_text().splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        parts = line.split()
        if len(parts) < 3 or not parts[0].startswith("/dev/"):
            continue
        point = parts[1].replace("\\040", " ").replace("\\011", "\t")
        if point.startswith(("/media/", "/mnt/")) and point not in out:
            out.append(point)
    return sorted(out)


def root(cfg: Config, paths: Paths) -> Path:
    """The folder that holds the cached pictures now: the drive, or the card without it."""
    if cfg.system.cache_dir and drive_problem(cfg, paths) is None:
        return Path(cfg.system.cache_dir) / DRIVE_FOLDER
    return paths.library


# ---------------------------------------------------------------------------- size
def usage(conn: sqlite3.Connection, under: Path | None = None) -> tuple[int, int]:
    """(pictures, bytes) in the cache; with ``under`` only the files in that folder.
    Copies in memory (ADR 0082) do not count."""
    sql = ("SELECT COUNT(*), COALESCE(SUM(COALESCE(cached_bytes, size)), 0) FROM images "
           "WHERE remote = 1 AND cached_at IS NOT NULL AND path NOT LIKE ?")
    args: tuple[str, ...] = (f"{RAM_DIR}/%",)
    if under is not None:
        sql += " AND path LIKE ?"
        args = (*args, f"{under}/%")
    row = conn.execute(sql, args).fetchone()
    return int(row[0]), int(row[1])


def limit_bytes(cfg: Config, paths: Paths, conn: sqlite3.Connection) -> int:
    """How many bytes the cache may use now (0: only the shown and the next picture)."""
    if not cfg.system.cache:
        return 0
    place = root(cfg, paths)
    share = AUTO_SHARE if place == paths.library else AUTO_SHARE_DRIVE
    try:
        disk = shutil.disk_usage(place if place.is_dir() else paths.data_dir)
    except OSError:
        return 0
    # only what lies on this drive counts as space that eviction can free here
    _, used = usage(conn, place)
    room = used + disk.free - RESERVE_BYTES  # also a size set by hand never fills the drive
    wanted = cfg.system.cache_gb * 1024**3 if cfg.system.cache_gb > 0 else disk.total * share
    if place == paths.library and cfg.system.cache_dir:
        # the drive is missing: a size set for it does not apply to the card
        wanted = min(wanted, disk.total * AUTO_SHARE)
    return int(max(0, min(wanted, room)))


def trim(cfg: Config, paths: Paths, conn: sqlite3.Connection) -> int:
    """Keep the cache in the place it uses now below its limit; returns how many went."""
    return evict(conn, paths, limit_bytes(cfg, paths, conn), under=root(cfg, paths))


def evict(conn: sqlite3.Connection, paths: Paths, limit: int,
          under: Path | None = None, quiet: bool = False) -> int:
    """Delete the pictures loaded first until the cache fits ``limit``; returns how many.
    ``under``: only the pictures in that folder, the place that ``limit`` is for. While
    the cache drive is missing, its pictures do not count against the card."""
    sql = ("SELECT id, path, COALESCE(cached_bytes, size) AS size, cached_at FROM images "
           "WHERE remote = 1 AND cached_at IS NOT NULL")
    args: tuple[str, ...] = ()
    if under is not None:
        sql += " AND path LIKE ?"
        args = (f"{under}/%",)
    rows = conn.execute(sql + " ORDER BY cached_at DESC, id DESC", args).fetchall()
    total = removed = 0
    fresh = time.time() - FRESH_S
    for i, row in enumerate(rows):
        total += row["size"]
        # the 2 newest and what was loaded just now (shown or sent by the other process)
        if i < KEEP_NEWEST or total <= limit or row["cached_at"] > fresh:
            continue
        conn.execute("UPDATE images SET cached_at = NULL WHERE id = ?", (row["id"],))
        Path(row["path"]).unlink(missing_ok=True)
        removed += 1
    if removed and not quiet:  # quiet: memory, after every picture (no journal writes)
        log.info("cache: %d pictures removed to stay below %d MB", removed, limit // 1024**2)
    return removed


def usage_by_source(conn: sqlite3.Connection) -> dict[str, tuple[int, int]]:
    """Source id -> (pictures, bytes) in the cache; copies in memory do not count."""
    return {r[0]: (int(r[1]), int(r[2])) for r in conn.execute(
        "SELECT source_id, COUNT(*), COALESCE(SUM(COALESCE(cached_bytes, size)), 0) "
        "FROM images WHERE remote = 1 AND cached_at IS NOT NULL AND path NOT LIKE ? "
        "GROUP BY source_id", (f"{RAM_DIR}/%",))}


def clear(conn: sqlite3.Connection, source_id: str | None = None) -> int:
    """Empty the cache, or only the part of one source (the rows and the previews stay)."""
    sql = "SELECT id, path FROM images WHERE remote = 1 AND cached_at IS NOT NULL"
    args: tuple[str, ...] = ()
    if source_id is not None:
        sql += " AND source_id = ?"
        args = (source_id,)
    rows = conn.execute(sql, args).fetchall()
    for row in rows:
        conn.execute("UPDATE images SET cached_at = NULL WHERE id = ?", (row["id"],))
        Path(row["path"]).unlink(missing_ok=True)
    return len(rows)


# ---------------------------------------------------------------------------- loading
def remote_file(src: Source, relpath: str) -> str:
    from pishow.sources import rclone

    base = rclone.remote_path(src)
    return f"{base}/{relpath}" if not base.endswith(":") else f"{base}{relpath}"


def read_fields(src: Source, full: Path, st: os.stat_result | None = None
                ) -> tuple[str, dict[str, Any]]:
    """("ok" or "broken", metadata columns) of a picture file."""
    from pishow.metadata import read_metadata

    try:
        with Image.open(full) as img:
            md = read_metadata(img)
            fingerprint = imaging.fingerprint_image(img)
    except imaging.LowMemory:
        raise  # says nothing about the picture
    except Exception as exc:
        log.warning("cannot read %s: %s", full, exc)
        return "broken", {}
    fields: dict[str, Any] = {
        "taken_at": md.taken_at, "width": md.width, "height": md.height,
        "camera": md.camera, "artist": md.artist, "lens": md.lens,
        "exposure_time": md.exposure_time,
        "f_number": md.f_number, "iso": md.iso, "focal_length": md.focal_length,
        "gps_lat": md.gps_lat, "gps_lon": md.gps_lon, "title": md.title,
        "description": md.description, "keywords": ", ".join(md.keywords) or None,
        "rating": md.rating, "place": md.place, "fingerprint": fingerprint,
    }
    if not md.taken_at and st is not None and src.live:
        fields["taken_at"] = datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds")
    return "ok", fields


DEFAULT_SCREEN = (1920, 1080)


def screen_size(paths: Paths) -> tuple[int, int]:
    """The screen the display uses (written by it), for loading on the server side."""
    try:
        w, h = (int(x) for x in (paths.data_dir / "screen").read_text().strip().split("x"))
        if w > 0 and h > 0:
            return w, h
    except (OSError, ValueError):
        pass
    return DEFAULT_SCREEN


def remember_screen(paths: Paths, size: tuple[int, int]) -> None:
    """Display: tell the server which size cached pictures need (only when it changed)."""
    text = f"{size[0]}x{size[1]}"
    target = paths.data_dir / "screen"
    with contextlib.suppress(OSError):
        if target.read_text().strip() == text:
            return
    with contextlib.suppress(OSError):
        tmp = target.with_name(f".screen.{os.getpid()}")
        tmp.write_text(text)
        os.replace(tmp, target)


DEFAULT_JPEG_QUALITY = System.cache_jpeg_quality  # the setting's default


def cached_for_value(screen: tuple[int, int], scale: bool, quality: int) -> str:
    """The ``cached_for`` value of a newly stored file (ADR 0021, 0041)."""
    if not scale:
        return "original"
    value = f"{screen[0]}x{screen[1]}"
    return value if quality == DEFAULT_JPEG_QUALITY else f"{value}@{quality}"


def fits(cached_for: str | None, screen: tuple[int, int], scale: bool = True,
         quality: int = DEFAULT_JPEG_QUALITY) -> bool:
    """Is the cached file described by ``cached_for`` usable for ``screen`` and the cache
    settings? Only a larger screen, or changed scaling/JPEG quality, needs a new load; a
    smaller one scales the picture down."""
    if cached_for == "original":
        return not scale
    if not cached_for:
        return True  # an original of an older release, or scaling failed
    if not scale:
        return False  # a scaled copy is not the original
    size, sep, cached_quality = cached_for.partition("@")
    try:
        cached_q = int(cached_quality) if sep else DEFAULT_JPEG_QUALITY
        w, h = (int(x) for x in size.split("x"))
    except ValueError:
        return False
    if cached_q != quality:
        return False
    return max(w, h) >= max(screen) and min(w, h) >= min(screen)


def fetch(conn: sqlite3.Connection, paths: Paths, cfg: Config, row: sqlite3.Row | dict[str, Any],
          timeout: float = FETCH_TIMEOUT_S, screen: tuple[int, int] | None = None) -> Path:
    """The file of an image row on the card: loaded from its source if it is not there, or
    if it was made for a smaller screen or other cache settings (ADR 0021, 0041). Raises
    FetchError. Local pictures are returned as they are. ``screen``: the display's size;
    None: the last one it reported."""
    from pishow.indexer import META_REV

    screen = screen or screen_size(paths)
    path = Path(row["path"])
    max_bytes = cfg.system.max_file_mb * 1024**2
    if not row["remote"]:
        try:
            if path.stat().st_size > max_bytes:
                raise FetchError("larger than the limit", offline=False)
        except OSError as exc:
            raise FetchError(f"local: {exc}", offline=False) from exc
        return path
    src = cfg.source(row["source_id"])
    if src is not None and src.on_demand:
        return _fetch_address(conn, paths, cfg, row, src, screen)
    if src is not None and src.type in WEBCAM_TYPES:
        return _fetch_webcam(conn, paths, cfg, row, src, screen)
    if row["size"] > max_bytes:
        raise FetchError("larger than the limit", offline=False)
    if row["cached_at"] and path.is_file() and fits(row["cached_for"], screen,
                                                    cfg.system.cache_scale,
                                                    cfg.system.cache_jpeg_quality) \
            and row["meta_rev"] >= META_REV:
        return path
    if not is_cached_source(src):
        raise FetchError("source removed", offline=False)
    path = root(cfg, paths) / src.id / row["relpath"]  # the drive may have changed
    with _lock(path):  # two requests for one picture in this process load it once
        now = conn.execute("SELECT cached_at, cached_for FROM images WHERE id = ? AND path = ?",
                           (row["id"], str(path))).fetchone()
        if now is not None and now[0] and path.is_file() and fits(
                now[1], screen, cfg.system.cache_scale, cfg.system.cache_jpeg_quality) \
                and row["meta_rev"] >= META_REV:
            return path
        began = time.monotonic()
        try:
            original = _download(paths, src, row["relpath"], path, timeout, max_bytes,
                                 row["size"] or 0)
        except FetchError as exc:
            if not exc.gone and exc.offline:  # the source did not answer in time or at all
                stats.record_load(conn, src.id, time.monotonic() - began, 0, None, False)
            if exc.gone:  # the source is the truth: removed there, removed here
                log.info("%s is gone at the source, removing it", row["relpath"])
                forget(conn, paths, row["id"])
            raise
        loaded = time.monotonic()
        try:
            size = original.stat().st_size
        except OSError:
            size = None
        try:
            fields: dict[str, Any] = {}
            status = "ok"
            if row["meta_rev"] < META_REV:  # XMP and IPTC only exist in the original
                status, fields = read_fields(src, original)
                fields["meta_rev"] = META_REV
            made_for = _keep(original, path, screen, cfg, row["relpath"])
        except imaging.LowMemory as exc:  # loaded again in a later round
            raise FetchError(str(exc), offline=False) from exc
        except OSError as exc:
            raise FetchError(f"local: {exc}", offline=False) from exc
        finally:
            original.unlink(missing_ok=True)
        stats.record_load(conn, src.id, loaded - began, time.monotonic() - loaded, size, True)
        fields.update(status=status, cached_at=time.time(), path=str(path),
                      cached_for=made_for, cached_bytes=path.stat().st_size)
        _update(conn, row["id"], fields)
    if status == "ok":  # the thumbnail of the web pages, from the new file
        _thumbnail(paths, row["id"], path)
    trim(cfg, paths, conn)
    return path


def _keep(original: Path, path: Path, screen: tuple[int, int], cfg: Config,
          what: str) -> str | None:
    """Put a loaded original into the cache at ``path``: scaled to the screen, or
    unchanged (``system.cache_scale`` off or the picture cannot be scaled). Returns the
    ``cached_for`` value: what the copy was made for (None: the original)."""
    if not cfg.system.cache_scale:
        store(original, path)
        return cached_for_value(screen, False, cfg.system.cache_jpeg_quality)
    try:
        imaging.scale_for_screen(original, path, screen, quality=cfg.system.cache_jpeg_quality)
    except imaging.LowMemory:
        raise
    except Exception as exc:  # keep the original: the display can still try it
        log.warning("cannot scale %s: %s", what, exc)
        store(original, path)
        return None
    return cached_for_value(screen, True, cfg.system.cache_jpeg_quality)


def _update(conn: sqlite3.Connection, image_id: int, fields: dict[str, Any]) -> None:
    sets = ", ".join(f"{c} = :{c}" for c in fields)
    conn.execute(f"UPDATE images SET {sets} WHERE id = :id", {**fields, "id": image_id})


def _thumbnail(paths: Paths, image_id: int, path: Path) -> None:
    from pishow.indexer import preview_path

    try:
        imaging.make_preview(path, preview_path(paths, image_id, "t"), THUMB_PX)
    except Exception as exc:
        log.warning("preview of %s failed: %s", path, exc)


# what the address answered last, per cached file: ETag, date and hash of the content
_answers: dict[str, dict[str, Any]] = {}


def ensure_address_row(conn: sqlite3.Connection, paths: Paths, cfg: Config,
                       src: Source) -> None:
    """The one row of a picture address (ADR 0033). Rows of older releases (several
    addresses, kept pictures) leave, with their files."""
    path = root(cfg, paths) / src.id / URL_FILE
    rows = conn.execute("SELECT id, relpath, path FROM images WHERE source_id = ?",
                        (src.id,)).fetchall()
    for r in rows:
        if r["relpath"] != URL_FILE:
            forget(conn, paths, r["id"], r["path"])
    if not any(r["relpath"] == URL_FILE for r in rows):
        now = now_iso()
        conn.execute(
            "INSERT INTO images (source_id, path, relpath, size, mtime, status, indexed_at, "
            "scan, meta_rev, remote, cached_at, added_at) "
            "VALUES (?, ?, ?, 0, 0, 'ok', ?, 0, 0, 1, NULL, ?)",
            (src.id, str(path), URL_FILE, now, now))
        for base in {paths.library, root(cfg, paths)}:
            remove_strays(conn, base / src.id)


def _fetch_address(conn: sqlite3.Connection, paths: Paths, cfg: Config, row: Any,
                   src: Source, screen: tuple[int, int]) -> Path:
    """Ask the picture address again; the cached copy when it did not change."""
    password = credentials.source_password(src.id, paths) if src.user else ""
    return _fetch_fresh(conn, paths, cfg, row, src, screen, src.url,
                        live_path(cfg, paths, src, URL_FILE), f"the picture of {src.id}",
                        user=src.user, password=password, verify_tls=src.verify_tls)


def _fetch_webcam(conn: sqlite3.Connection, paths: Paths, cfg: Config, row: Any,
                  src: Source, screen: tuple[int, int]) -> Path:
    """The current picture of a camera of a webcam directory (ADR 0081): asked again each
    time, like a picture address. An error of one camera (HTTP status, a page without its
    picture) skips only that camera; no answer at all counts for the source."""
    from pishow.sources import webcams

    try:
        url = webcams.picture_url(src, row["relpath"], paths)
    except webcams.WebcamError as exc:
        raise FetchError(str(exc), offline=not str(exc).startswith(("HTTP", "no ", "unknown"))
                         ) from exc
    try:
        return _fetch_fresh(conn, paths, cfg, row, src, screen, url,
                            live_path(cfg, paths, src, row["relpath"]), row["relpath"],
                            keep=WEBCAM_FIELDS, dark=True, extra=webcams.headers(src))
    except FetchError as exc:
        if str(exc).startswith("HTTP") or "not a picture" in str(exc):
            raise FetchError(str(exc), offline=False) from exc
        raise


def live_path(cfg: Config, paths: Paths, src: Source, relpath: str) -> Path:
    """Where the copy of a picture that changes goes (ADR 0082): it is loaded again for
    each showing, so a copy on the card would be one write per showing. Memory keeps it
    when there is room, else the cache on the card or drive."""
    ram = ram_folder()
    if ram is not None and _available_memory() >= RAM_SPARE_BYTES + 3 * ADDRESS_GUESS_BYTES:
        return ram / LIVE_FOLDER / src.id / relpath
    return root(cfg, paths) / src.id / relpath


def _fetch_fresh(conn: sqlite3.Connection, paths: Paths, cfg: Config, row: Any, src: Source,
                 screen: tuple[int, int], url: str, path: Path, name: str, *,
                 user: str = "", password: str = "", verify_tls: bool = True,
                 keep: tuple[str, ...] = (), dark: bool = False,
                 extra: dict[str, str] | None = None) -> Path:
    """Ask ``url`` again (ETag, date, content hash); the cached copy when it did not
    change. ``keep``: columns the picture file must not replace. ``dark``: a picture that
    is almost black raises FetchError (not offline), so that only it is skipped."""
    from pishow.indexer import META_REV, PREVIEW_PX, preview_path
    from pishow.sources import download

    with _lock(path):
        answer = _answers.setdefault(str(path), {})
        cached = conn.execute("SELECT cached_at, cached_for, path FROM images WHERE id = ?",
                              (row["id"],)).fetchone()
        before = cached[2] if cached is not None else None
        usable = (cached is not None and cached[0] and before == str(path) and path.is_file()
                  and fits(cached[1], screen, cfg.system.cache_scale,
                           cfg.system.cache_jpeg_quality)
                  and answer.get("url") == url)
        if not usable:  # load it whole
            answer.clear()
        answer["url"] = url
        began = time.monotonic()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            original = download.fetch_image(
                url, scratch_dir(path.parent, ADDRESS_GUESS_BYTES), answer,
                cfg.system.max_file_mb * 1024 * 1024,
                user, password, timeout=URL_TIMEOUT_S, verify_tls=verify_tls, extra=extra)
        except download.DownloadError as exc:
            stats.record_load(conn, src.id, time.monotonic() - began, 0, None, False)
            raise FetchError(str(exc)) from exc
        except OSError as exc:
            raise FetchError(f"local: {exc}", offline=False) from exc
        if original is None:  # the same picture as last time
            if dark and answer.get("dark"):
                raise FetchError("dark", offline=False)
            conn.execute("UPDATE images SET cached_at = ? WHERE id = ?",
                         (time.time(), row["id"]))
            return path
        loaded = time.monotonic()
        try:
            st = original.stat()
            if dark:
                answer["dark"] = _is_dark(original)
                if answer["dark"]:
                    raise FetchError("dark", offline=False)
            status, fields = read_fields(src, original, st)
            for column in keep:
                fields.pop(column, None)
            made_for = _keep(original, path, screen, cfg, name)
        except imaging.LowMemory as exc:  # loaded again in a later round
            raise FetchError(str(exc), offline=False) from exc
        except OSError as exc:
            raise FetchError(f"local: {exc}", offline=False) from exc
        finally:
            original.unlink(missing_ok=True)
        stats.record_load(conn, src.id, loaded - began, time.monotonic() - loaded,
                          st.st_size, True)
        fields.update(status=status, meta_rev=META_REV, size=st.st_size, mtime=st.st_mtime,
                      cached_at=time.time(), path=str(path), cached_for=made_for,
                      cached_bytes=path.stat().st_size)
        _update(conn, row["id"], fields)
        if before and before != str(path):  # moved (memory, card, drive): the old copy goes
            Path(before).unlink(missing_ok=True)
    for kind in PREVIEW_PX:  # the previews show the new picture
        preview_path(paths, row["id"], kind).unlink(missing_ok=True)
    if status == "ok":
        _thumbnail(paths, row["id"], path)
    ram = ram_folder()
    if ram is not None and path.is_relative_to(ram):
        # memory keeps only the newest copies: the shown, the next, the ones just loaded
        evict(conn, paths, 0, under=ram / LIVE_FOLDER, quiet=True)
    else:
        trim(cfg, paths, conn)
    return path


def _is_dark(path: Path) -> bool:
    """A webcam at night: the mean brightness of a small copy is below ``DARK_MEAN``."""
    try:
        with Image.open(path) as img:
            img.draft("L", (160, 90))  # JPEG: decode at a fraction of the size
            small = img.convert("L").resize((64, 36))
            return ImageStat.Stat(small).mean[0] < DARK_MEAN
    except Exception:
        return False  # the decoder decides later whether the picture is broken


_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


def _lock(path: Path) -> threading.Lock:
    with _locks_guard:
        if len(_locks) > 1000:
            for key in [k for k, v in _locks.items() if not v.locked()]:
                del _locks[key]
        return _locks.setdefault(str(path), threading.Lock())


def _available_memory() -> int:
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) * 1024
    except (OSError, ValueError, IndexError):
        pass
    return 0


def ram_folder() -> Path | None:
    """The folder of this user in ``RAM_DIR`` (tmpfs), made if missing; None if it cannot
    be used safely (another user's folder or a link there)."""
    folder = RAM_DIR / f"pishow-{os.getuid()}"
    try:
        with contextlib.suppress(FileExistsError):
            folder.mkdir(mode=0o700)
        st = folder.lstat()
    except OSError:
        return None
    if os.path.islink(folder) or not os.path.isdir(folder) or st.st_uid != os.getuid() \
            or st.st_mode & 0o077:
        return None
    return folder


def scratch_dir(fallback: Path, size: int) -> Path:
    """Where a short-lived file of ``size`` bytes goes: the memory folder when it fits
    into free memory, else ``fallback`` on the card or drive (ADR 0069)."""
    if size > RAM_MAX_BYTES or _available_memory() < 3 * size + RAM_SPARE_BYTES:
        return fallback
    return ram_folder() or fallback


def store(original: Path, path: Path) -> None:
    """Move an original into the cache unchanged; also from memory to the card."""
    imaging.move_file(original, path)


def _download(paths: Paths, src: Source, relpath: str, path: Path, timeout: float,
              max_bytes: int, size: int = 0) -> Path:
    """``rclone cat`` into a temporary file of its own, in memory if it fits (ADR 0069),
    else beside ``path``; returns it (the caller scales it into ``path``). A local write
    error (full card, pulled stick) is not the source's fault: FetchError(offline=False)."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        where = scratch_dir(path.parent, size)
        fd, name = tempfile.mkstemp(dir=where, prefix=f".{path.name}.", suffix=".part")
    except OSError as exc:
        raise FetchError(f"local: {exc}", offline=False) from exc
    tmp = Path(name)
    try:
        out = os.fdopen(fd, "wb")
        try:
            with contextlib.closing(stream_original(paths, src, relpath, max_bytes=max_bytes,
                                                    timeout=timeout)) as chunks:
                written, in_ram = 0, where != path.parent
                for data in chunks:
                    written += len(data)
                    if in_ram and written > RAM_MAX_BYTES:
                        # larger than its listed size said: on to the card, before the
                        # memory runs out
                        out, tmp = _spill(out, tmp, path)
                        in_ram = False
                    out.write(data)
        finally:
            out.close()
        # no fsync: the file lives a few seconds; a crash loses nothing that the source
        # does not still have, and the card is spared the write (ADR 0069)
        if tmp.stat().st_size == 0:
            raise FetchError("empty file", offline=False)
    except OSError as exc:
        tmp.unlink(missing_ok=True)
        raise FetchError(f"local: {exc}", offline=False) from exc
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return tmp


def _spill(out: Any, tmp: Path, path: Path) -> tuple[Any, Path]:
    """Move a download that grew too large for memory to a file beside ``path``."""
    out.close()
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".part")
    moved = Path(name)
    new = os.fdopen(fd, "wb")
    try:
        with open(tmp, "rb") as old:
            shutil.copyfileobj(old, new)
    except BaseException:
        new.close()
        moved.unlink(missing_ok=True)
        raise
    finally:
        tmp.unlink(missing_ok=True)
    return new, moved


def stream_original(paths: Paths, src: Source, relpath: str,
                    chunk: int = 256 * 1024, *, max_bytes: int = 100 * 1024**2,
                    timeout: float = 60, limit: float = TRANSFER_LIMIT_S) -> Iterator[bytes]:
    """The original file from its source, piece by piece (``rclone cat`` or the gallery
    API; read only). It is not stored: the cache keeps the copy in screen size.
    ``timeout``: the longest time without data (then the source counts as offline);
    ``limit``: the longest whole transfer (ADR 0058)."""
    if src.type in GALLERY_TYPES:
        from pishow.sources import gallery

        began, size = time.monotonic(), 0
        try:
            for data in gallery.stream_original(src, relpath, paths, max_bytes, timeout):
                size += len(data)
                if time.monotonic() - began > limit:  # it answers, only slowly
                    raise FetchError(f"{size // 1024} KiB in {limit:.0f} s", slow=True)
                yield data
        except gallery.GalleryError as exc:
            message = str(exc)
            # a picture deleted in the gallery before the next listing is gone, the
            # source is not offline (ADR 0060)
            raise FetchError(message, offline=message != "larger than the limit",
                             gone=message == "HTTP 404") from exc
        return
    from pishow.sources import hostkeys, rclone

    try:
        hostkeys.ensure(src, paths.rclone_config)
        cmd = [rclone.binary(), "cat", remote_file(src, relpath),
               "--config", str(paths.rclone_config), "--contimeout", "10s", "--timeout", "20s",
               "--low-level-retries", "1", "--retries", "1"]
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except hostkeys.HostKeyError as exc:
        raise FetchError(str(exc)) from exc
    except (OSError, rclone.RcloneError) as exc:
        raise FetchError(str(exc), offline=False) from exc
    with proc, selectors.DefaultSelector() as selector:
        assert proc.stdout is not None and proc.stderr is not None
        began = time.monotonic()
        size, stderr, idle_until = 0, b"", began + timeout
        try:
            selector.register(proc.stdout, selectors.EVENT_READ)
            selector.register(proc.stderr, selectors.EVENT_READ)
            while selector.get_map():
                now = time.monotonic()
                if size and now - began > limit:  # it answers, only slowly
                    raise FetchError(f"{size // 1024} KiB in {limit:.0f} s", slow=True)
                delay = min(idle_until, began + limit) - now
                if delay <= 0 or not (events := selector.select(delay)):
                    if size and time.monotonic() < idle_until:
                        continue  # the limit, checked above
                    raise FetchError("timeout")
                idle_until = time.monotonic() + timeout
                for key, _ in events:
                    data = os.read(key.fd, chunk)
                    if not data:
                        selector.unregister(key.fileobj)
                    elif key.fileobj is proc.stderr:
                        stderr = (stderr + data)[-8192:]
                    else:
                        size += len(data)
                        if size > max_bytes:
                            raise FetchError("larger than the limit", offline=False)
                        yield data
            code = proc.wait(timeout=max(0, idle_until - time.monotonic()))
            if code:
                lines = stderr.decode(errors="replace").strip().splitlines()
                text = lines[-1] if lines else f"rclone exit {code}"
                low = text.lower()
                raise FetchError(text, offline="not found" not in low,
                                 gone="not found" in low and "directory not found" not in low)
        except subprocess.TimeoutExpired as exc:
            raise FetchError("timeout") from exc
        finally:
            if proc.poll() is None:
                proc.kill()


# ---------------------------------------------------------------------------- listing
@dataclass
class ListingResult:
    seen: int = 0
    added: int = 0
    changed: int = 0
    removed: int = 0


def list_command(src: Source, conf: Path, max_file_mb: int = 100) -> list[str]:
    from pishow.sources import rclone

    return [rclone.binary(), "lsjson", rclone.remote_path(src), "-R", "--files-only",
            "--no-mimetype", *rclone._common(conf), *rclone.filters(),
            "--max-size", f"{max_file_mb}M"]


def _mtime(value: str) -> int:
    """Seconds of an RFC 3339 time as rclone writes it (nanoseconds, Z or an offset)."""
    text = value.strip().replace("Z", "+00:00").replace("z", "+00:00")
    # Python 3.11 reads at most 6 decimals: cut the fraction, keep the offset after it
    match = re.fullmatch(r"([^.]+)(?:\.(\d+))?([+-]\d\d:\d\d)?", text)
    if match is None:
        return 0
    head, fraction, zone = match.groups()
    text = head + (f".{fraction[:6].ljust(6, '0')}" if fraction else "") + (zone or "+00:00")
    try:  # without an offset rclone means UTC, not the local time of the Pi
        return int(datetime.fromisoformat(text).timestamp())
    except ValueError:
        return 0


def parse_listing(text: str) -> list[tuple[str, int, int]]:
    """(relative path, size, modification time) of the pictures in ``rclone lsjson``."""
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise ListingError("unreadable answer from rclone") from exc
    if not isinstance(data, list):
        raise ListingError("expected a list from rclone")
    out = []
    for item in data:
        if (not isinstance(item, dict) or not isinstance(item.get("Path"), str) or not item["Path"]
                or "\0" in item["Path"] or not isinstance(item.get("IsDir", False), bool)):
            raise ListingError("invalid entry in rclone listing")
        if item.get("IsDir"):
            continue
        rel = str(item.get("Path", ""))
        parts = rel.split("/")
        if not rel or any(p in ("", ".", "..") or p.startswith(".") for p in parts):
            continue
        if not imaging.is_image(parts[-1]):
            continue
        size = item.get("Size")
        if type(size) is not int or not 0 <= size <= 2**63 - 1:
            raise ListingError("invalid file size in rclone listing")
        out.append((rel, size, _mtime(str(item.get("ModTime", "")))))
    return out


def apply_listing(conn: sqlite3.Connection, paths: Paths, src: Source,
                  entries: Iterable[tuple[str, int, int]],
                  place: Path | None = None) -> ListingResult:
    """Bring the rows of ``src`` in line with the listing of its folder. The source is
    the truth (ADR 0022): what is no longer listed leaves the frame, however much it is.
    A source that does not answer raises before this and keeps its rows."""
    from pishow.indexer import PREVIEW_PX, preview_path

    folder = (place or paths.library) / src.id
    result = ListingResult()
    existing = {r["relpath"]: r for r in conn.execute(
        "SELECT id, relpath, path, size, mtime, remote, cached_at FROM images "
        "WHERE source_id = ?", (src.id,))}
    listed: set[str] = set()
    now = now_iso()
    conn.execute("BEGIN")
    try:
        for rel, size, mtime in entries:
            if rel in listed:
                continue
            listed.add(rel)
            result.seen += 1
            full = folder / rel
            row = existing.get(rel)
            if row is None:
                on_card = full.is_file() and full.stat().st_size == size
                conn.execute(
                    "INSERT INTO images (source_id, path, relpath, size, mtime, taken_at, "
                    "status, indexed_at, scan, meta_rev, remote, cached_at, added_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, 'ok', ?, 0, 0, 1, ?, ?)",
                    (src.id, str(full), rel, size, mtime,
                     datetime.fromtimestamp(mtime).isoformat(timespec="seconds") if mtime
                     else None, now, (full.stat().st_mtime if on_card else None), now))
                result.added += 1
            elif row["size"] != size or int(row["mtime"]) != mtime:
                # changed at the source: load it again when it is needed
                Path(row["path"]).unlink(missing_ok=True)
                for kind in PREVIEW_PX:
                    preview_path(paths, row["id"], kind).unlink(missing_ok=True)
                conn.execute(
                    "UPDATE images SET size = ?, mtime = ?, meta_rev = 0, remote = 1, "
                    "cached_at = NULL, status = 'ok', indexed_at = ? WHERE id = ?",
                    (size, mtime, now, row["id"]))
                result.changed += 1
            elif not row["remote"]:  # a full copy of an older release: now the cache
                on_card = Path(row["path"]).is_file()
                conn.execute("UPDATE images SET remote = 1, cached_at = ? WHERE id = ?",
                             (Path(row["path"]).stat().st_mtime if on_card else None, row["id"]))
        gone = [r for rel, r in existing.items() if rel not in listed]
        for row in gone:
            forget(conn, paths, row["id"], row["path"])
        result.removed = len(gone)
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    for base in {paths.library, place or paths.library}:
        remove_strays(conn, base / src.id)
    return result


def apply_webcams(conn: sqlite3.Connection, paths: Paths, src: Source, cams: Iterable[Any],
                  place: Path | None = None) -> ListingResult:
    """The cameras of a webcam directory as rows (ADR 0081): the listing is the truth, as
    for every remote folder; name, place and position come from the directory and are
    written only when they changed (ADR 0069)."""
    from pishow.sources import webcams

    cams = list(cams)
    known = {r["relpath"]: (r["size"], int(r["mtime"])) for r in conn.execute(
        "SELECT relpath, size, mtime FROM images WHERE source_id = ?", (src.id,))}
    # the file sizes of loaded pictures stay: a webcam picture changes, the camera not
    result = apply_listing(conn, paths, src,
                           [(c.relpath, *known.get(c.relpath, (0, 0))) for c in cams], place)
    credit = webcams.CREDITS.get(src.directory, "")
    rows = {r["relpath"]: r for r in conn.execute(
        "SELECT id, relpath, title, place, gps_lat, gps_lon, artist, keywords FROM images "
        "WHERE source_id = ?", (src.id,))}
    with conn:
        for cam in cams:
            row = rows.get(cam.relpath)
            want = (cam.title, cam.place or None, cam.lat, cam.lon, cam.credit or credit,
                    cam.keywords or None)
            if row is not None and tuple(row)[2:] != want:
                conn.execute("UPDATE images SET title = ?, place = ?, gps_lat = ?, "
                             "gps_lon = ?, artist = ?, keywords = ? WHERE id = ?",
                             (*want, row["id"]))
    return result


def forget(conn: sqlite3.Connection, paths: Paths, image_id: int,
           path: str | None = None) -> None:
    """Remove a picture of a remote folder: its row, its cached file and its previews."""
    from pishow.indexer import PREVIEW_PX, preview_path

    if path is None:
        row = conn.execute("SELECT path FROM images WHERE id = ?", (image_id,)).fetchone()
        path = row[0] if row else None
    conn.execute("DELETE FROM images WHERE id = ?", (image_id,))
    if path:
        Path(path).unlink(missing_ok=True)
    for kind in PREVIEW_PX:
        preview_path(paths, image_id, kind).unlink(missing_ok=True)


def remove_strays(conn: sqlite3.Connection, root: Path) -> None:
    """Files in the cache folder that no row counts as cached (half-loaded files after a
    power loss, pictures removed at the source, copies of older releases)."""
    if not root.is_dir():
        return
    keep = {r[0] for r in conn.execute(
        "SELECT path FROM images WHERE path LIKE ? AND cached_at IS NOT NULL",
        (f"{root}/%",))}
    fresh = time.time() - FRESH_S
    for dirpath, _dirs, filenames in os.walk(root, topdown=False):
        for name in filenames:
            full = os.path.join(dirpath, name)
            if full in keep:
                continue
            with contextlib.suppress(OSError):
                if os.stat(full).st_mtime < fresh:  # not one the other process loads now
                    os.unlink(full)
        if dirpath != str(root):
            with contextlib.suppress(OSError):  # fails while the folder holds something
                os.rmdir(dirpath)
