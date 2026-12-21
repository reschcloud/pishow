# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""State of the server process: configuration, database, indexer, sync, display link."""

from __future__ import annotations

import asyncio
import logging
import socket
import sqlite3
import threading
import time
from collections.abc import Callable
from dataclasses import replace
from typing import Any

from pishow import (
    cache,
    db,
    factory,
    i18n,
    ipc,
    logbook,
    notify,
    queries,
    selfupdate,
    stats,
    system,
    uploads,
    usb,
)
from pishow import config as config_mod
from pishow.config import Config
from pishow.credentials import CredentialStore
from pishow.indexer import Indexer
from pishow.paths import Paths
from pishow.sources.sync import SyncManager
from pishow.version import VERSION

log = logging.getLogger(__name__)


class ConfigConflict(Exception):
    """A configuration edit was based on a stale snapshot."""


class Core:
    def __init__(self, paths: Paths) -> None:
        self.paths = paths
        factory.apply_pending(paths)  # before anything opens the database (ADR 0074)
        paths.ensure()
        self.credentials = CredentialStore(paths.credentials_file)
        self.credentials.ensure()
        self.conn = db.open_db(paths.database)  # event loop thread only
        self._cfg_lock = threading.RLock()
        uploads.seed(paths)
        self._cfg = config_mod.load(paths.config_file)
        self._cfg_mtime = self._mtime()
        if self._cfg.source(uploads.SOURCE_ID) is None and config_mod.readable(
                paths.config_file):  # deleted by an older version; never over a bad file
            config_mod.save(uploads.keep_source(self._cfg, self._cfg, paths), paths.config_file)
            self._cfg = config_mod.load(paths.config_file)
            self._cfg_mtime = self._mtime()
        self.indexer = Indexer(paths, db.connect(paths.database))
        self.sync = SyncManager(paths, db.connect(paths.database), self.indexer,
                                self.credentials, self.config)
        self.notifier = notify.Notifier(self._notify_settings)
        self.telegram_uploads = notify.Uploads(
            paths.data_dir / "telegram.json", self._notify_settings, self._store_telegram)
        self._source_state: dict[str, str] = {}
        self.updater = selfupdate.AutoUpdater(
            paths.data_dir, self.config, VERSION, on_start=self._update_started)
        self.sync.on_finish = self._sync_finished
        self.watcher = notify.Watcher(
            self.notifier, paths.data_dir / "notify.json",
            disk=lambda: system.info(paths.data_dir).get("disk"),
            display_up=lambda: self.display("status") is not None,
            update_state=selfupdate.state,
            update_version=lambda: (self.updater.last_attempt() or {}).get("version"),
            current=VERSION, on_event=self._watcher_event)
        self.usb_keeper = usb.Keeper(paths.data_dir, lambda: self.config().system.cache_dir)
        self.sampler = stats.Sampler(paths.data_dir, lambda: db.connect(paths.database),
                                     cache_bytes=lambda conn: cache.usage(conn)[1])
        self.queries = queries.Queries(
            paths.data_dir, self.config, lambda: self.credentials.load().query_secrets,
            lambda: self.config().system.language or i18n.system_language(),
            on_event=self._watcher_event)
        self.started = time.time()
        self.login_failures: dict[str, list[float]] = {}
        self.login_locked_logged: dict[str, float] = {}  # one logbook line per window
        self.password_work = asyncio.Semaphore(2)
        self.upload_feedback: dict[str, list[dict[str, str]]] = {}
        self._hidden_to_exclude()

    def _notify_settings(self) -> tuple[bool, str, list[str], str]:
        cfg = self.config()
        name = cfg.system.name.strip() or socket.gethostname()
        return (cfg.notify.telegram, self.credentials.load().telegram_token,
                cfg.notify.chat_id_list(), name)

    def _store_telegram(self, filename: str, data: Any, size: int) -> tuple[str, str]:
        max_bytes = min(uploads.MAX_FILE_BYTES, self.config().system.max_file_mb * 1024**2)
        name, error = uploads.store(self.paths, filename, data, size, max_bytes)
        if error:
            return name, error
        cfg = self.config()
        new = uploads.with_source(cfg, self.paths)
        if new != cfg:
            self.save_config(new, True, base=cfg)
        self.indexer.scan(self.config(), uploads.SOURCE_ID)
        self.display("reload")
        return name, ""

    def _update_started(self, version: str) -> None:
        logbook.record_path(self.paths.database, "update_started", "info", version=version)
        self.notifier.send_now("info", f"Update to pishow {version} starts now. The frame "
                                       "is back in a few minutes.")

    def _watcher_event(self, kind: str, level: str, data: dict[str, Any]) -> None:
        logbook.record_path(self.paths.database, kind, level, **data)

    def _sync_finished(self, src: Any, status: str, message: str) -> None:
        previous = self._source_state.get(src.id)
        self._source_state[src.id] = status
        if status == "ok":
            if previous == "error":
                logbook.record_path(self.paths.database, "source_ok", "ok", name=src.name)
            self.notifier.change(f"sync:{src.id}", "ok",
                                 f"Picture source '{src.name}' works again.")
        else:  # rclone's text may hold addresses: the details stay on the frame
            if previous != "error":
                logbook.record_path(self.paths.database, "source_error", "error",
                                    name=src.name, message=message[:300])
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

    def save_config(self, cfg: Config, sources_changed: bool = False, *,
                    base: Config | None = None, after_write: Callable[[], None] | None = None
                    ) -> None:
        with self._cfg_lock:
            old = self.config()
            if base is not None and base is not old:
                raise ConfigConflict
            cfg = uploads.keep_source(cfg, old, self.paths)
            config_mod.save(cfg, self.paths.config_file)
            self._cfg = cfg
            self._cfg_mtime = self._mtime()
            if after_write is not None:
                after_write()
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
        if sources_changed or old.system.max_file_mb != cfg.system.max_file_mb:
            self.sync.request_rescan()
        if hasattr(self, "queries") and (old.cards != cfg.cards or old.queries != cfg.queries
                                         or old.system.language != cfg.system.language):
            for q in old.queries:  # another address: its old answer is not this one's
                new = cfg.query(q.id)
                if new is None or (new.url, new.headers) != (q.url, q.headers):
                    self.queries.forget(q.id)
            self.queries.wake()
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
        """Set a picture as favorite (ADR 0027) or hide it: hiding puts its path into the
        word filter of the slideshow (ADR 0035). The display reloads its list."""
        row = self.image(image_id)
        if row is None:
            return False
        if hidden is not None and not self.config().is_address(row["source_id"]):
            self.set_hidden(row["relpath"], hidden)  # picture addresses stay exempt (ADR 0038)
        sets = {"favorite": int(favorite)} if favorite is not None else {}
        if not sets:
            return True
        cur = self.conn.execute(
            f"UPDATE images SET {', '.join(f'{k} = ?' for k in sets)} WHERE id = ?",
            (*sets.values(), image_id))
        if cur.rowcount:
            self.display("reload")
        return bool(cur.rowcount)

    def set_hidden(self, path: str, hidden: bool) -> None:
        """Add the path of a picture to the word filter, or take it out (ADR 0035)."""
        cfg = self.config()
        lines = [ln for ln in cfg.slideshow.exclude.splitlines() if ln.strip()]
        has = [ln for ln in lines if ln.strip().casefold() == path.casefold()]
        if hidden and not has:
            lines.append(path)
        elif not hidden and has:
            lines = [ln for ln in lines if ln not in has]
        else:
            return
        self.save_config(replace(cfg, slideshow=replace(cfg.slideshow, exclude="\n".join(lines))),
                         base=cfg)

    def _hidden_to_exclude(self) -> None:
        """Pictures hidden with an older version: their paths go into the word filter."""
        rows = self.conn.execute("SELECT relpath FROM images WHERE hidden = 1").fetchall()
        if not rows:
            return
        cfg = self.config()
        lines = [ln for ln in cfg.slideshow.exclude.splitlines() if ln.strip()]
        known = {ln.strip().casefold() for ln in lines}
        lines += [r["relpath"] for r in rows if r["relpath"].casefold() not in known]
        cfg = replace(cfg, slideshow=replace(cfg.slideshow, exclude="\n".join(lines)))
        with self._cfg_lock:
            config_mod.save(cfg, self.paths.config_file)
            self._cfg, self._cfg_mtime = cfg, self._mtime()
        self.conn.execute("UPDATE images SET hidden = 0 WHERE hidden = 1")
        self.conn.commit()

    def recent(self, limit: int) -> list[sqlite3.Row]:
        return self.conn.execute(
            "SELECT i.*, h.shown_at AS shown_at, h.adhoc_session AS adhoc_session FROM ("
            "  SELECT image_id, MAX(id) AS hid FROM history GROUP BY image_id"
            "  ORDER BY hid DESC LIMIT ?"
            ") r JOIN history h ON h.id = r.hid JOIN images i ON i.id = r.image_id "
            "ORDER BY r.hid DESC",
            (limit,),
        ).fetchall()

    def recent_entries(self, limit: int) -> list[dict[str, Any]]:
        """The recently shown pictures together with the start and end of ad-hoc
        sessions, newest first (ADR 0049)."""
        images = self.recent(limit)
        cutoff = min((r["shown_at"] for r in images), default=None)
        if cutoff is not None:
            sessions = self.conn.execute(
                "SELECT * FROM adhoc_sessions WHERE COALESCE(ended_at, started_at) >= ? "
                "ORDER BY started_at DESC LIMIT 50", (cutoff,)).fetchall()
        else:
            sessions = self.conn.execute(
                "SELECT * FROM adhoc_sessions ORDER BY started_at DESC LIMIT 10").fetchall()
        entries: list[dict[str, Any]] = [
            {"kind": "image", "at": row["shown_at"], "image": row} for row in images]
        for session in sessions:
            entries.append({"kind": "adhoc_start", "at": session["started_at"],
                            "mode": session["mode"], "session": session})
            if session["ended_at"]:
                entries.append({"kind": "adhoc_end", "at": session["ended_at"],
                                "mode": session["mode"], "reason": session["end_reason"],
                                "session": session})
        entries.sort(key=lambda e: e["at"], reverse=True)
        return entries

    def counts(self) -> dict[str, int]:
        rows = self.conn.execute(
            "SELECT source_id, status, COUNT(*) AS n FROM images GROUP BY source_id, status"
        ).fetchall()
        out: dict[str, int] = {}
        for r in rows:
            key = r["source_id"] if r["status"] == "ok" else f"{r['source_id']}:broken"
            out[key] = r["n"]
        return out
