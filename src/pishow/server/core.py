# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""State of the server process: configuration, database, indexer, sync, display link."""

from __future__ import annotations

import logging
import sqlite3
import threading
import time
from typing import Any

from pishow import config as config_mod
from pishow import db, examples, ipc, selfupdate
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
        self.updater = selfupdate.AutoUpdater(paths.data_dir, self.config, VERSION)
        self.started = time.time()
        self.login_failures: dict[str, list[float]] = {}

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
        with self._cfg_lock:
            config_mod.save(cfg, self.paths.config_file)
            self._cfg = cfg
            self._cfg_mtime = self._mtime()
        if sources_changed:
            try:
                self.sync.write_rclone_config()
            except Exception as exc:  # rclone missing: the sync will report it
                log.warning("rclone config: %s", exc)
            self.sync.request_rescan()
        self.display("reload")

    def display(self, command: str, **args: Any) -> dict[str, Any] | None:
        """Send a command to the display process; None if it is not running."""
        try:
            return ipc.request(self.paths.display_socket, command, **args)
        except ipc.IpcError as exc:
            log.debug("display %s: %s", command, exc)
            return None

    # ------------------------------------------------------------------ queries
    def image(self, image_id: int) -> sqlite3.Row | None:
        return self.conn.execute("SELECT * FROM images WHERE id = ?", (image_id,)).fetchone()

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
