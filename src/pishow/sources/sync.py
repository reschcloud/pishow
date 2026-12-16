# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""Runs the synchronization of remote sources and the rescans of local folders.

One background thread, one job at a time: a Pi Zero should not copy two sources at once.
After every sync the source is re-indexed; the display notices the change by itself.
"""

from __future__ import annotations

import logging
import os
import shutil
import sqlite3
import subprocess
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from pishow import imaging
from pishow.config import Config, Source
from pishow.credentials import CredentialStore
from pishow.indexer import Indexer
from pishow.paths import Paths

from . import rclone

log = logging.getLogger(__name__)

LOCAL_RESCAN_S = 15 * 60
TICK_S = 20
SYNC_TIMEOUT_S = 6 * 3600
INDEX_DURING_SYNC_S = 60  # a long first sync shows pictures while it copies
LOG_LIMIT = 200_000
RUNS_KEPT = 30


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
        self.reset_ids: set[str] = set()  # copies to drop before the next sync
        self._cancelled = False
        self.rescan_requested = False
        self.current: str | None = None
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
        cfg = self.get_config()
        rclone.write_config(cfg, self.credentials.load().source_passwords,
                            self.paths.rclone_config)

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
        return started + timedelta(minutes=src.interval_min)

    # ------------------------------------------------------------------ loop
    def _due(self, cfg: Config) -> list[Source]:
        with self._lock:
            requested, self.requested = self.requested, set()
        due = []
        for src in cfg.sources:
            if not (src.remote and src.enabled):
                continue
            nxt = self.next_due(src)
            if src.id in requested or nxt is None or nxt <= _now():
                due.append(src)
        return due

    def _loop(self) -> None:
        time.sleep(5)  # let the server come up first
        while not self._stop.is_set():
            try:
                cfg = self.get_config()
                for src in self._due(cfg):
                    if self._stop.is_set():
                        break
                    self._sync(src)
                    self.indexer.scan(self.get_config(), only=src.id)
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
        cfg = self.get_config()
        dest = self.paths.library / src.id
        with self._lock:
            reset = src.id in self.reset_ids
            self.reset_ids.discard(src.id)
        if reset and dest.is_dir() and dest.resolve().parent == self.paths.library.resolve():
            log.info("sync %s: the source moved, dropping the old copy", src.id)
            shutil.rmtree(dest, ignore_errors=True)
        dest.mkdir(parents=True, exist_ok=True)
        local_count, _ = _folder_stats(dest)
        max_transfer = None
        if cfg.system.max_library_gb > 0:
            _, used = _folder_stats(self.paths.library)
            max_transfer = int(cfg.system.max_library_gb * 1024**3) - used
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
                                      max_transfer)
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
        except (OSError, rclone.RcloneError) as exc:
            status, message = "error", str(exc)
        finally:
            self._process = None
            self.current = None
        self._trim_log(log_path)
        self.conn.execute(
            "UPDATE sync_runs SET status = ?, message = ?, finished_at = ? WHERE id = ?",
            (status, message[:500], _iso(_now()), run_id))
        self.conn.execute(
            "DELETE FROM sync_runs WHERE source_id = ? AND id NOT IN "
            "(SELECT id FROM sync_runs WHERE source_id = ? ORDER BY id DESC LIMIT ?)",
            (src.id, src.id, RUNS_KEPT))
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

    def remove_source_files(self, source_id: str) -> None:
        """Delete the synchronized copy of a removed source."""
        target = self.paths.library / source_id
        if target.is_dir() and target.resolve().parent == self.paths.library.resolve():
            shutil.rmtree(target, ignore_errors=True)
        (self.paths.sync_logs / f"{source_id}.log").unlink(missing_ok=True)
        self.conn.execute("DELETE FROM sync_runs WHERE source_id = ?", (source_id,))
