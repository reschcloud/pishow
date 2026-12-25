# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""Runs the synchronization of remote sources and the rescans of local folders.

One background thread, one job at a time: a Pi Zero should not copy two sources at once.
After every sync the source is re-indexed; the display notices the change by itself.
"""

from __future__ import annotations

import contextlib
import dataclasses
import hashlib
import logging
import os
import shutil
import sqlite3
import subprocess
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

from pishow import cache, imaging
from pishow.config import GALLERY_TYPES, WEBCAM_TYPES, Config, Source
from pishow.credentials import CredentialStore
from pishow.indexer import Indexer
from pishow.paths import Paths

from . import hostkeys, rclone

log = logging.getLogger(__name__)
RETRY_MIN = (2, 5, 15, 30)  # minutes after 1, 2, 3, 4+ failed runs in a row

LOCAL_RESCAN_S = 15 * 60
TICK_S = 20
SYNC_TIMEOUT_S = 6 * 3600
LIST_TIMEOUT_S = 30 * 60  # only a list of files: much longer means the server hangs
INDEX_DURING_SYNC_S = 60  # a long first sync shows pictures while it copies
LOG_LIMIT = 200_000
RUNS_KEPT = 30


Entry = tuple[str, int, int]  # a listed picture: relative path, size, modification time


class ListingFailed(RuntimeError):
    """rclone did not deliver a listing (error, timeout, cancelled): the rows stay."""


def _now() -> datetime:
    return datetime.now(UTC)


def _iso(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds")


def _folder_stats(path: os.PathLike[str] | str) -> tuple[int, int]:
    """(number of image files, bytes of all files) below ``path``."""
    count = size = 0
    for dirpath, _dirs, files in os.walk(path):
        for name in files:
            try:
                size += os.stat(os.path.join(dirpath, name)).st_size
            except OSError:
                continue
            if imaging.is_image(name):
                count += 1
    return count, size


class SyncManager:
    def __init__(self, paths: Paths, conn: sqlite3.Connection, indexer: Indexer,
                 credentials: CredentialStore, get_config: Callable[[], Config]) -> None:
        self.paths = paths
        self.conn = conn
        self.indexer = indexer
        self.credentials = credentials
        self.get_config = get_config
        self.requested: set[str] = set()
        self.queued: set[str] = set()  # their turn comes in this round of the loop
        self.reset_ids: set[str] = set()  # copies to drop before the next sync
        self._rclone_mark = ""  # what rclone.conf was last written from
        self._cancelled = False
        self.rescan_requested = False
        self.current: str | None = None
        # called after each run with (source, status, message); notifications (ADR 0023)
        self.on_finish: Callable[[Source, str, str], None] | None = None
        self._process: subprocess.Popen[str] | None = None
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._last_local_scan = 0.0
        self.conn.execute(
            "UPDATE sync_runs SET status = 'error', message = 'interrupted', finished_at = ? "
            "WHERE status = 'running'", (_iso(_now()),))

    # ------------------------------------------------------------------ control
    def start(self) -> None:
        threading.Thread(target=self._loop, name="sync", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        self.cancel()

    def request(self, source_id: str) -> None:
        with self._lock:
            self.requested.add(source_id)
        self._wake.set()

    def request_rescan(self) -> None:
        self.rescan_requested = True
        self._wake.set()

    def cancel(self) -> None:
        process = self._process
        if process and process.poll() is None:
            self._cancelled = True
            process.terminate()

    def reset(self, source_id: str) -> None:
        """The source points somewhere else now (server, folder, user): stop its running
        sync and drop the old copy before the next one. Otherwise a mirror sync would
        have to delete the whole old copy, which ``--max-delete`` refuses, and the old
        pictures would stay on the frame."""
        with self._lock:
            self.reset_ids.add(source_id)
        if self.current == source_id:
            self.cancel()

    def write_rclone_config(self) -> None:
        """Write rclone.conf when its sources or passwords changed. ``rclone obscure``
        gives new text for the same password every time: without this check every
        listing would rewrite the file (ADR 0069)."""
        cfg = self.get_config()
        passwords = self.credentials.load().source_passwords
        mark = hashlib.sha256(repr((
            [(s.id, s.type, dataclasses.astuple(s)) for s in cfg.sources if s.synced],
            sorted(passwords.items()))).encode()).hexdigest()
        if mark == self._rclone_mark and self.paths.rclone_config.exists():
            return
        rclone.write_config(cfg, passwords, self.paths.rclone_config)
        self._rclone_mark = mark  # in memory only: no password hash on the card

    # ------------------------------------------------------------------ state for the UI
    def last_run(self, source_id: str) -> sqlite3.Row | None:
        return self.conn.execute(
            "SELECT * FROM sync_runs WHERE source_id = ? ORDER BY id DESC LIMIT 1", (source_id,)
        ).fetchone()

    def runs(self, source_id: str, limit: int = 10) -> list[sqlite3.Row]:
        return self.conn.execute(
            "SELECT * FROM sync_runs WHERE source_id = ? ORDER BY id DESC LIMIT ?",
            (source_id, limit)).fetchall()

    def log_text(self, source_id: str) -> str:
        try:
            return (self.paths.sync_logs / f"{source_id}.log").read_text(errors="replace")
        except OSError:
            return ""

    def next_due(self, src: Source) -> datetime | None:
        last = self.last_run(src.id)
        if last is None:
            return None  # never synced: due now
        started = datetime.fromisoformat(last["started_at"])
        minutes = src.interval_min
        if last["status"] == "error":
            # often only the network was not up yet (boot, Wi-Fi): try again soon, then
            # less and less often, at most at the normal interval
            failures = 0
            for run in self.runs(src.id, len(RETRY_MIN)):
                if run["status"] != "error":
                    break
                failures += 1
            minutes = min(minutes, RETRY_MIN[max(failures, 1) - 1])
        return started + timedelta(minutes=minutes)

    # ------------------------------------------------------------------ loop
    def _due(self, cfg: Config) -> list[Source]:
        with self._lock:
            requested, self.requested = self.requested, set()
            self.queued = set(requested)
        due = []
        for src in cfg.sources:
            if not (src.synced and src.enabled):
                continue
            nxt = self.next_due(src)
            if src.id in requested or nxt is None or nxt <= _now():
                due.append(src)
        self.queued = {src.id for src in due}
        return due

    def active(self, src: Source) -> bool:
        """A sync of this source runs or is about to start (its page follows it)."""
        if not (src.synced and src.enabled):
            return self.current == src.id
        return (self.current == src.id or src.id in self.requested or src.id in self.queued
                or self.last_run(src.id) is None)

    def _loop(self) -> None:
        time.sleep(5)  # let the server come up first
        while not self._stop.is_set():
            try:
                cfg = self.get_config()
                for src in self._due(cfg):
                    if self._stop.is_set():
                        break
                    try:
                        self._sync(src)
                    finally:
                        self.queued.discard(src.id)
                    self.indexer.scan(self.get_config(), only=src.id)
                cache.trim(self.get_config(), self.paths, self.conn)  # the limit may have changed
                stale = time.monotonic() - self._last_local_scan > LOCAL_RESCAN_S
                if self.rescan_requested or stale:
                    self.rescan_requested = False
                    self._last_local_scan = time.monotonic()
                    self.indexer.scan(self.get_config())
            except Exception:
                log.exception("sync loop")
            self._wake.wait(TICK_S)
            self._wake.clear()

    def _sync(self, src: Source) -> None:
        dest = self.paths.library / src.id
        with self._lock:
            reset = src.id in self.reset_ids
            self.reset_ids.discard(src.id)
        if reset and dest.is_dir() and dest.resolve().parent == self.paths.library.resolve():
            log.info("sync %s: the source moved, dropping the old copy", src.id)
            shutil.rmtree(dest, ignore_errors=True)
        if reset and cache.is_cached_source(src):  # the old list is no longer true
            self.indexer.forget_source(src.id)
            self._remove_drive_copy(src.id)
        dest.mkdir(parents=True, exist_ok=True)
        if cache.is_cached_source(src):
            self._list(src, dest)
            return
        local_count, _ = _folder_stats(dest)
        max_transfer = None
        # full copies (Dropbox links) leave 1 GB free on the card
        with contextlib.suppress(OSError):
            max_transfer = shutil.disk_usage(dest).free - cache.RESERVE_BYTES
        started = _now()
        run_id = self.conn.execute(
            "INSERT INTO sync_runs (source_id, started_at, status) VALUES (?, ?, 'running')",
            (src.id, _iso(started))).lastrowid
        self.current = src.id
        self._cancelled = False
        log_path = self.paths.sync_logs / f"{src.id}.log"
        status, message = "ok", ""
        try:
            if max_transfer is not None and max_transfer <= 0:
                raise rclone.RcloneError("library_full")
            self.write_rclone_config()
            cmd = rclone.sync_command(src, self.paths.rclone_config, dest, local_count,
                                      max_transfer, self.get_config().system.max_file_mb)
            with log_path.open("w") as log_file:
                log_file.write(f"{_iso(started)} {' '.join(cmd[1:3])} → {dest}\n")
                log_file.flush()
                self._process = subprocess.Popen(
                    cmd, stdout=log_file, stderr=subprocess.STDOUT, text=True,
                    preexec_fn=lambda: os.nice(10),  # noqa: PLW1509 – no threads in the child
                )
                deadline = time.monotonic() + SYNC_TIMEOUT_S
                while True:
                    try:
                        code = self._process.wait(timeout=INDEX_DURING_SYNC_S)
                        break
                    except subprocess.TimeoutExpired:
                        if time.monotonic() > deadline:
                            self._process.kill()
                            self._process.wait()
                            code, message = -1, "timeout"
                            break
                        # files still being written are left for the next scan
                        self.indexer.scan(self.get_config(), only=src.id,
                                          settle_s=INDEX_DURING_SYNC_S)
            if self._cancelled:
                code, message = -1, "cancelled"
            if code != 0:
                status = "error"
                message = message or self._last_error(log_path) or f"rclone exit {code}"
        except (OSError, sqlite3.Error, rclone.RcloneError) as exc:
            status, message = "error", str(exc)
        except Exception as exc:  # a bug: the run must still end, not stay "running"
            log.exception("sync of %s", src.id)
            status, message = "error", type(exc).__name__
        finally:
            self._process = None
        try:
            self._finish(src, run_id, status, message, log_path)
        finally:
            self.current = None  # last: whoever sees it can read the result

    def _list(self, src: Source, dest: os.PathLike[str]) -> None:
        """Read the list of pictures of a remote folder (ADR 0018); the pictures themselves
        are loaded when they are needed."""
        started = _now()
        run_id = self.conn.execute(
            "INSERT INTO sync_runs (source_id, started_at, status) VALUES (?, ?, 'running')",
            (src.id, _iso(started))).lastrowid
        self.current = src.id
        self._cancelled = False
        log_path = self.paths.sync_logs / f"{src.id}.log"
        status, message = "ok", ""
        try:
            if src.type in WEBCAM_TYPES:
                self._webcam_listing(src, started, log_path)
            elif src.type in GALLERY_TYPES:
                self._apply(src, self._gallery_listing(src, started, log_path), log_path)
            else:
                self._apply(src, self._rclone_listing(src, started, log_path), log_path)
        except ListingFailed as exc:
            status, message = "error", str(exc)
        except (OSError, sqlite3.Error, rclone.RcloneError, cache.ListingError) as exc:
            status, message = "error", str(exc)
        except Exception as exc:
            from pishow.sources import gallery, webcams

            if isinstance(exc, (gallery.GalleryError, webcams.WebcamError)):
                status, message = "error", str(exc)
            else:  # a bug or an answer nobody expected: the run must still end
                log.exception("sync of %s", src.id)
                status, message = "error", type(exc).__name__
        finally:
            self._process = None
        try:
            self._finish(src, run_id, status, message, log_path)
        finally:
            self.current = None  # last: whoever sees it can read the result

    def _gallery_listing(self, src: Source, started: datetime,
                         log_path: Path) -> list[Entry]:
        from pishow.sources import gallery

        with log_path.open("w") as log_file:
            log_file.write(f"{_iso(started)} {src.type} list {src.url}\n")
        return gallery.list_entries(src, self.paths, self.get_config().system.max_file_mb)

    def _webcam_listing(self, src: Source, started: datetime, log_path: Path) -> None:
        """The cameras of a webcam directory (ADR 0081); their pictures come fresh when
        they are shown."""
        from pishow.sources import webcams

        with log_path.open("w") as log_file:
            log_file.write(f"{_iso(started)} {src.directory} list\n")
        cams = webcams.list_cameras(src, self.paths)
        result = cache.apply_webcams(self.conn, self.paths, src, cams,
                                     cache.root(self.get_config(), self.paths))
        with log_path.open("a") as log_file:
            log_file.write(f"{_iso(_now())} {result.seen} cameras, {result.added} new,"
                           f" {result.removed} removed\n")
        cache.trim(self.get_config(), self.paths, self.conn)

    def _rclone_listing(self, src: Source, started: datetime, log_path: Path) -> list[Entry]:
        """``rclone lsjson`` of the folder; the list stays in memory (written to the card
        it would cost a few MB per run)."""
        self.write_rclone_config()
        try:
            hostkeys.ensure(src, self.paths.rclone_config)
        except hostkeys.HostKeyError as exc:
            raise ListingFailed(str(exc)) from exc
        cmd = cache.list_command(src, self.paths.rclone_config,
                                 self.get_config().system.max_file_mb)
        text, message = "", ""
        with log_path.open("w") as log_file:
            log_file.write(f"{_iso(started)} lsjson {cmd[2]}\n")
            log_file.flush()
            self._process = subprocess.Popen(
                cmd, stdout=subprocess.PIPE, stderr=log_file, text=True,
                preexec_fn=lambda: os.nice(10),  # noqa: PLW1509 – no threads in the child
            )
            try:
                text, _ = self._process.communicate(timeout=LIST_TIMEOUT_S)
                code = self._process.returncode
            except subprocess.TimeoutExpired:
                self._process.kill()
                self._process.communicate()
                code, message = -1, "timeout"
        if self._cancelled:
            code, message = -1, "cancelled"
        if code != 0:
            raise ListingFailed(message or hostkeys.explain(self._last_error(log_path))
                                or f"rclone exit {code}")
        return cache.parse_listing(text)

    def _apply(self, src: Source, entries: list[Entry], log_path: Path) -> None:
        """The listing is the truth (ADR 0022); then the cache keeps to its size."""
        result = cache.apply_listing(self.conn, self.paths, src, entries,
                                     cache.root(self.get_config(), self.paths))
        with log_path.open("a") as log_file:
            log_file.write(f"{_iso(_now())} {result.seen} pictures, {result.added} new,"
                           f" {result.changed} changed, {result.removed} removed\n")
        cache.trim(self.get_config(), self.paths, self.conn)

    def _finish(self, src: Source, run_id: int | None, status: str, message: str,
                log_path: os.PathLike[str]) -> None:
        self._trim_log(log_path)
        try:
            self.conn.execute(
                "UPDATE sync_runs SET status = ?, message = ?, finished_at = ? WHERE id = ?",
                (status, message[:500], _iso(_now()), run_id))
            self.conn.execute(
                "DELETE FROM sync_runs WHERE source_id = ? AND id NOT IN "
                "(SELECT id FROM sync_runs WHERE source_id = ? ORDER BY id DESC LIMIT ?)",
                (src.id, src.id, RUNS_KEPT))
        except sqlite3.Error as exc:  # full card: the next start marks the run interrupted
            log.error("sync %s: cannot note the result: %s", src.id, exc)
        if self.on_finish is not None and message != "cancelled":
            try:
                self.on_finish(src, status, message)
            except Exception:
                log.exception("sync %s: notification", src.id)
        log.info("sync %s: %s %s", src.id, status, message)

    @staticmethod
    def _last_error(log_path: os.PathLike[str]) -> str:
        try:
            lines = open(log_path, errors="replace").read().splitlines()  # noqa: SIM115
        except OSError:
            return ""
        errors = [ln for ln in lines if "ERROR" in ln or "Failed" in ln]
        return (errors[-1] if errors else "").split(" : ", 1)[-1].strip()

    @staticmethod
    def _trim_log(log_path: os.PathLike[str]) -> None:
        try:
            size = os.path.getsize(log_path)
            if size > LOG_LIMIT:
                with open(log_path, "rb") as fh:
                    fh.seek(size - LOG_LIMIT)
                    tail = fh.read()
                with open(log_path, "wb") as fh:
                    fh.write(b"[...]\n" + tail)
        except OSError:
            pass

    def _remove_drive_copy(self, source_id: str) -> None:
        """The cached pictures of a source on the cache drive (USB stick), if there is one."""
        place = cache.root(self.get_config(), self.paths)
        target = place / source_id
        if place != self.paths.library and target.is_dir() \
                and target.resolve().parent == place.resolve():
            shutil.rmtree(target, ignore_errors=True)

    def remove_source_files(self, source_id: str) -> None:
        """Delete the copy or the cached pictures of a removed source."""
        target = self.paths.library / source_id
        if target.is_dir() and target.resolve().parent == self.paths.library.resolve():
            shutil.rmtree(target, ignore_errors=True)
        self._remove_drive_copy(source_id)
        (self.paths.sync_logs / f"{source_id}.log").unlink(missing_ok=True)
        self.conn.execute("DELETE FROM sync_runs WHERE source_id = ?", (source_id,))
