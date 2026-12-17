# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""State of the server process: configuration, database, indexer, sync, display link."""

from __future__ import annotations

import logging
import socket
import sqlite3
import threading
import time
from typing import Any

from pishow import cache, db, examples, ipc, notify, selfupdate, stats, system
from pishow import config as config_mod
from pishow.config import Config
from pishow.credentials import CredentialStore
from pishow.indexer import Indexer
from pishow.paths import Paths
from pishow.sources.sync import SyncManager
from pishow.version import VERSION

log = logging.getLogger(__name__)


class Core:
    def __init__(self, paths: Paths) -> None:
        self.paths = paths
        paths.ensure()
        self.credentials = CredentialStore(paths.credentials_file)
        self.credentials.ensure()
        self.conn = db.open_db(paths.database)  # event loop thread only
        self._cfg_lock = threading.Lock()
        examples.seed(paths)
        self._cfg = config_mod.load(paths.config_file)
        self._cfg_mtime = self._mtime()
        self.indexer = Indexer(paths, db.connect(paths.database))
        self.sync = SyncManager(paths, db.connect(paths.database), self.indexer,
                                self.credentials, self.config)
        self.notifier = notify.Notifier(self._notify_settings)
        self.updater = selfupdate.AutoUpdater(
            paths.data_dir, self.config, VERSION,
            on_start=lambda version: self.notifier.send_now(
                "info", f"Automatic update to pishow {version} starts now. The frame is back "
                        "in a few minutes."))
        self.sync.on_finish = self._sync_finished
        self.watcher = notify.Watcher(
            self.notifier, paths.data_dir / "notify.json",
            disk=lambda: system.info(paths.data_dir).get("disk"),
            display_up=lambda: self.display("status") is not None,
            update_state=selfupdate.state,
            update_version=lambda: (self.updater.last_attempt() or {}).get("version"),
            current=VERSION)
        self.sampler = stats.Sampler(paths.data_dir, lambda: db.connect(paths.database),
                                     cache_bytes=lambda conn: cache.usage(conn)[1])
        self.started = time.time()
        self.login_failures: dict[str, list[float]] = {}

    def _notify_settings(self) -> tuple[bool, str, list[str], str]:
        cfg = self.config()
        name = cfg.system.name.strip() or socket.gethostname()
        return (cfg.notify.telegram, self.credentials.load().telegram_token,
                cfg.notify.chat_id_list(), name)

    def _sync_finished(self, src: Any, status: str, message: str) -> None:
        if status == "ok":
            self.notifier.change(f"sync:{src.id}", "ok",
                                 f"Picture source '{src.name}' works again.")
        else:  # rclone's text may hold addresses: the details stay on the frame
            self.notifier.change(f"sync:{src.id}", "error",
                                 f"Picture source '{src.name}': sync failed. Details: "
                                 "Settings › Picture sources.")

    def _mtime(self) -> float:
        try:
            return self.paths.config_file.stat().st_mtime
        except OSError:
            return 0.0

    def config(self) -> Config:
        """The current configuration; picks up edits made to the file by hand."""
        with self._cfg_lock:
            mtime = self._mtime()
            if mtime != self._cfg_mtime:
                self._cfg = config_mod.load(self.paths.config_file)
                self._cfg_mtime = mtime
            return self._cfg

    def save_config(self, cfg: Config, sources_changed: bool = False) -> None:
        old = self.config()
        with self._cfg_lock:
            config_mod.save(cfg, self.paths.config_file)
            self._cfg = cfg
            self._cfg_mtime = self._mtime()
        kept = {s.id for s in cfg.sources}
        for src in old.sources if hasattr(self, "sync") else ():
            if src.remote and src.id not in kept:  # a removed source takes its pictures along
                if self.sync.current == src.id:
                    self.sync.cancel()
                self.sync.remove_source_files(src.id)
                self.notifier.forget(f"sync:{src.id}")
        if sources_changed:
            try:
                self.sync.write_rclone_config()
            except Exception as exc:  # rclone missing: the sync will report it
                log.warning("rclone config: %s", exc)
            self.sync.request_rescan()
        self.display("reload")

    def display(self, command: str, timeout: float = 3.0,
                **args: Any) -> dict[str, Any] | None:
        """Send a command to the display process; None if it is not running."""
        try:
            return ipc.request(self.paths.display_socket, command, timeout=timeout, **args)
        except ipc.IpcError as exc:
            log.debug("display %s: %s", command, exc)
            return None

    # ------------------------------------------------------------------ queries
    def image(self, image_id: int) -> sqlite3.Row | None:
        return self.conn.execute("SELECT * FROM images WHERE id = ?", (image_id,)).fetchone()

    def mark(self, image_id: int, favorite: bool | None = None,
             hidden: bool | None = None) -> bool:
        """Set a picture as favorite or hidden (ADR 0027); the display reloads its list."""
        sets = {k: int(v) for k, v in (("favorite", favorite), ("hidden", hidden))
                if v is not None}
        if not sets:
            return self.image(image_id) is not None
        cur = self.conn.execute(
            f"UPDATE images SET {', '.join(f'{k} = ?' for k in sets)} WHERE id = ?",
            (*sets.values(), image_id))
        if cur.rowcount:
            self.display("reload")
        return bool(cur.rowcount)

    def hidden(self, limit: int = 500) -> list[sqlite3.Row]:
        return self.conn.execute(
            "SELECT id, source_id, relpath, title FROM images WHERE hidden = 1 "
            "ORDER BY id DESC LIMIT ?", (limit,)).fetchall()

    def recent(self, limit: int) -> list[sqlite3.Row]:
        return self.conn.execute(
            "SELECT i.*, h.shown_at AS shown_at FROM ("
            "  SELECT image_id, MAX(id) AS hid FROM history GROUP BY image_id"
            "  ORDER BY hid DESC LIMIT ?"
            ") r JOIN history h ON h.id = r.hid JOIN images i ON i.id = r.image_id "
            "ORDER BY r.hid DESC",
            (limit,),
        ).fetchall()

    def counts(self) -> dict[str, int]:
        rows = self.conn.execute(
            "SELECT source_id, status, COUNT(*) AS n FROM images GROUP BY source_id, status"
        ).fetchall()
        out: dict[str, int] = {}
        for r in rows:
            key = r["source_id"] if r["status"] == "ok" else f"{r['source_id']}:broken"
            out[key] = r["n"]
        return out
