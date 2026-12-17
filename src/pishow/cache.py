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

Both processes use this module; every file is written under a temporary name and renamed,
so that a power loss leaves either the old state or a whole file.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import threading
import time
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from PIL import Image

from pishow import imaging
from pishow.config import Config, Source
from pishow.paths import Paths

log = logging.getLogger(__name__)

CACHED_TYPES = ("nextcloud_share", "webdav", "sftp", "smb")  # folders rclone reads file by file
FETCH_TIMEOUT_S = 45  # below the display's PREPARE_TIMEOUT_S (60 s)
FRESH_S = 120  # a file loaded or written this recently is in use: eviction and clean-up wait
PROBE_EVERY_S = 60
AUTO_SHARE = 0.5  # automatic limit: at most half of the card …
AUTO_SHARE_DRIVE = 0.9  # … or 90 % of a drive of its own …
RESERVE_BYTES = 1024**3  # … and 1 GB stays free
KEEP_NEWEST = 2  # the shown and the next picture
THUMB_PX = 480


class FetchError(Exception):
    """The picture could not be loaded. ``offline``: the source did not answer."""

    def __init__(self, message: str, offline: bool = True) -> None:
        super().__init__(message)
        self.offline = offline


class ListingError(Exception):
    pass


def is_cached_source(src: Source | None) -> bool:
    return src is not None and src.type in CACHED_TYPES


def _now_iso() -> str:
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
    """(pictures, bytes) in the cache; with ``under`` only the files in that folder."""
    sql = ("SELECT COUNT(*), COALESCE(SUM(size), 0) FROM images "
           "WHERE remote = 1 AND cached_at IS NOT NULL")
    args: tuple[str, ...] = ()
    if under is not None:
        sql += " AND path LIKE ?"
        args = (f"{under}/%",)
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
    return int(max(0, min(wanted, room)))


def evict(conn: sqlite3.Connection, paths: Paths, limit: int) -> int:
    """Delete the pictures loaded first until the cache fits ``limit``; returns how many."""
    rows = conn.execute(
        "SELECT id, path, size, cached_at FROM images WHERE remote = 1 "
        "AND cached_at IS NOT NULL ORDER BY cached_at DESC, id DESC").fetchall()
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
    if removed:
        log.info("cache: %d pictures removed to stay below %d MB", removed, limit // 1024**2)
    return removed


def clear(conn: sqlite3.Connection) -> int:
    """Empty the cache (the rows and the previews stay)."""
    rows = conn.execute(
        "SELECT id, path FROM images WHERE remote = 1 AND cached_at IS NOT NULL").fetchall()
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
    except Exception as exc:
        log.warning("cannot read %s: %s", full, exc)
        return "broken", {}
    fields: dict[str, Any] = {
        "taken_at": md.taken_at, "width": md.width, "height": md.height,
        "camera": md.camera, "lens": md.lens, "exposure_time": md.exposure_time,
        "f_number": md.f_number, "iso": md.iso, "focal_length": md.focal_length,
        "gps_lat": md.gps_lat, "gps_lon": md.gps_lon, "title": md.title,
        "description": md.description, "keywords": ", ".join(md.keywords) or None,
        "rating": md.rating, "place": md.place,
    }
    if not md.taken_at and st is not None and src.type == "image_url":
        fields["taken_at"] = datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds")
    return "ok", fields


def fetch(conn: sqlite3.Connection, paths: Paths, cfg: Config, row: sqlite3.Row | dict[str, Any],
          timeout: float = FETCH_TIMEOUT_S) -> Path:
    """The file of an image row on the card: loaded from its source if it is not there.
    Raises FetchError. Local pictures are returned as they are."""
    from pishow.indexer import META_REV, preview_path

    path = Path(row["path"])
    if not row["remote"] or (row["cached_at"] and path.is_file()):
        return path
    src = cfg.source(row["source_id"])
    if not is_cached_source(src):
        raise FetchError("source removed", offline=False)
    assert src is not None
    path = root(cfg, paths) / src.id / row["relpath"]  # the drive may have changed
    with _lock(path):  # two requests for one picture in this process load it once
        now = conn.execute("SELECT cached_at FROM images WHERE id = ? AND path = ?",
                           (row["id"], str(path))).fetchone()
        if now is not None and now[0] and path.is_file():
            return path
        _download(paths, src, row["relpath"], path, timeout)
        fields: dict[str, Any] = {}
        status = "ok"
        if row["meta_rev"] < META_REV:
            status, fields = read_fields(src, path)
            fields["meta_rev"] = META_REV
        fields.update(status=status, cached_at=time.time(), path=str(path))
        sets = ", ".join(f"{c} = :{c}" for c in fields)
        conn.execute(f"UPDATE images SET {sets} WHERE id = :id", {**fields, "id": row["id"]})
    if status == "ok" and not preview_path(paths, row["id"], "t").exists():
        try:
            imaging.make_preview(path, preview_path(paths, row["id"], "t"), THUMB_PX)
        except Exception as exc:
            log.warning("preview of %s failed: %s", path, exc)
    evict(conn, paths, limit_bytes(cfg, paths, conn))
    return path


_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


def _lock(path: Path) -> threading.Lock:
    with _locks_guard:
        if len(_locks) > 1000:
            for key in [k for k, v in _locks.items() if not v.locked()]:
                del _locks[key]
        return _locks.setdefault(str(path), threading.Lock())


def _download(paths: Paths, src: Source, relpath: str, path: Path, timeout: float) -> None:
    """``rclone cat`` into a temporary file of its own, then rename. A local write error
    (full card, pulled stick) is not the source's fault: FetchError(offline=False)."""
    from pishow.sources import rclone

    cmd = [rclone.binary(), "cat", remote_file(src, relpath),
           "--config", str(paths.rclone_config), "--contimeout", "10s", "--timeout", "20s",
           "--low-level-retries", "1", "--retries", "1"]
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".part")
    except OSError as exc:
        raise FetchError(f"local: {exc}", offline=False) from exc
    tmp = Path(name)
    try:
        with os.fdopen(fd, "wb") as out:
            try:
                result = subprocess.run(cmd, stdout=out, stderr=subprocess.PIPE, text=False,
                                        timeout=timeout, check=False)
            except subprocess.TimeoutExpired as exc:
                raise FetchError("timeout") from exc
            except (OSError, rclone.RcloneError) as exc:  # rclone missing
                raise FetchError(str(exc), offline=False) from exc
            out.flush()
            os.fsync(out.fileno())
        if result.returncode != 0:
            message = result.stderr.decode(errors="replace").strip().splitlines()
            text = message[-1] if message else f"rclone exit {result.returncode}"
            raise FetchError(text, offline="not found" not in text.lower())
        if tmp.stat().st_size == 0:
            raise FetchError("empty file", offline=False)
        os.replace(tmp, path)
    except OSError as exc:
        raise FetchError(f"local: {exc}", offline=False) from exc
    finally:
        tmp.unlink(missing_ok=True)


# ---------------------------------------------------------------------------- listing
@dataclass
class ListingResult:
    seen: int = 0
    added: int = 0
    changed: int = 0
    removed: int = 0


def list_command(src: Source, conf: Path) -> list[str]:
    from pishow.sources import rclone

    return [rclone.binary(), "lsjson", rclone.remote_path(src), "-R", "--files-only",
            "--no-mimetype", *rclone._common(conf), *rclone.filters(),
            "--max-size", f"{src.max_file_mb}M"]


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
        data = json.loads(text or "[]")
    except ValueError as exc:
        raise ListingError("unreadable answer from rclone") from exc
    out = []
    for item in data if isinstance(data, list) else []:
        if not isinstance(item, dict) or item.get("IsDir"):
            continue
        rel = str(item.get("Path", ""))
        parts = rel.split("/")
        if not rel or any(p in ("", ".", "..") or p.startswith(".") for p in parts):
            continue
        if not imaging.is_image(parts[-1]):
            continue
        out.append((rel, int(item.get("Size") or 0), _mtime(str(item.get("ModTime", "")))))
    return out


def apply_listing(conn: sqlite3.Connection, paths: Paths, src: Source,
                  entries: Iterable[tuple[str, int, int]],
                  place: Path | None = None) -> ListingResult:
    """Bring the rows of ``src`` in line with the listing of its folder.

    Like ``--max-delete`` for copies: if the listing would remove more than half of the
    pictures (and more than 20), nothing is removed and ListingError is raised, so that a
    wrong path or an emptied folder cannot empty the frame."""
    from pishow.indexer import preview_path

    folder = (place or paths.library) / src.id
    result = ListingResult()
    existing = {r["relpath"]: r for r in conn.execute(
        "SELECT id, relpath, path, size, mtime, remote, cached_at FROM images "
        "WHERE source_id = ?", (src.id,))}
    listed: set[str] = set()
    now = _now_iso()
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
                    "status, indexed_at, scan, meta_rev, remote, cached_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, 'ok', ?, 0, 0, 1, ?)",
                    (src.id, str(full), rel, size, mtime,
                     datetime.fromtimestamp(mtime).isoformat(timespec="seconds") if mtime
                     else None, now, (full.stat().st_mtime if on_card else None)))
                result.added += 1
            elif row["size"] != size or int(row["mtime"]) != mtime:
                # changed at the source: load it again when it is needed
                Path(row["path"]).unlink(missing_ok=True)
                for kind in ("t", "l"):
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
        if len(gone) > max(20, len(existing) // 2):
            raise ListingError("too_many_deletions")
        for row in gone:
            conn.execute("DELETE FROM images WHERE id = ?", (row["id"],))
            Path(row["path"]).unlink(missing_ok=True)
            for kind in ("t", "l"):
                preview_path(paths, row["id"], kind).unlink(missing_ok=True)
        result.removed = len(gone)
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    for base in {paths.library, place or paths.library}:
        remove_strays(conn, base / src.id)
    return result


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
