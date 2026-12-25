# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""The display process: shows the slideshow and obeys commands from the server.

One main thread owns pygame and the screen. Images are decoded and laid out in a worker
thread one step ahead, so a change of picture costs only the transition. The IPC thread
never touches pygame: it answers ``status`` from a snapshot and queues everything else.
"""

from __future__ import annotations

import contextlib
import logging
import math
import os
import queue
import signal
import socket
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from PIL import Image

from pishow import (
    cache,
    db,
    factory,
    i18n,
    imaging,
    infocards,
    ipc,
    logbook,
    overlay,
    schedule,
    screenshot,
    system,
    uploads,
    wifi,
)
from pishow import config as config_mod
from pishow.indexer import source_root
from pishow.paths import Paths
from pishow.playlist import Playlist, load_candidates

from . import screen as screen_mod
from .render import overlay_box
from .touch import Gestures, upright

log = logging.getLogger(__name__)

# a slow download may take cache.TRANSFER_LIMIT_S, then the picture is scaled (ADR 0058)
PREPARE_TIMEOUT_S = cache.TRANSFER_LIMIT_S + 30
QUICK_S = 0.5  # a move waits this long for its picture before the loop goes on
RETRY_S = 10  # after a turn in which no picture could be shown
UNREACHABLE_LOG_S = 600  # a source folder that is not there: one warning per 10 min
# errors that are not the picture's fault: it is not marked broken
NOT_BROKEN = ("gone", "internal", "offline", "slow", "unreachable")
HOTPLUG_EVERY_S = 5
SCHEDULE_EVERY_S = 15
INDEX_EVERY_S = 30
SETUP_EVERY_S = 5  # how often the display looks whether the WLAN setup network runs
CARD_EVERY_S = 5  # how often the display looks for a new text of the info card
OPEN_RETRY_S = 10
POWER_SETTLE_S = 8  # a TV needs this long to switch; later switches wait for it
EDGE_PREVIEW_S = 120  # the test picture for the covered edges stays this long
AHEAD = 3
STATUS_WAIT_MAX_S = 25.0  # longest wait of one status request (long polling, ADR 0031)
OFFLINE_S = 5 * 60  # a source that did not answer: only cached pictures for this long
FAILURES_OFFLINE = 2  # failed loads in a row before a source counts as offline (ADR 0060)
FAILURE_WINDOW_S = 10 * 60  # an older failure does not count towards them
# a picture address is asked this long before its turn, not a whole interval (ADR 0033)
ADDRESS_LEAD_S = 10
AWAKE_GRACE_S = 10 * 60  # after start, a wake-up by hand or a command: no suspend
HISTORY_KEEP = 5000
# touchscreen (ADR 0085): after a touch the cross-fade is short; no second touch counts
# until the picture has changed, at most this long when it loads slowly
TOUCH_FADE_S = 0.5
TOUCH_DEAD_MAX_S = 10
TOUCH_POLL_S = 0.02  # how often the loop runs while a finger is on the screen


def web_url(scheme: str, host: str, suffix: str) -> str:
    """An address of the web interface; an IPv6 address goes into brackets."""
    if ":" in host:
        host = f"[{host}]"
    return f"{scheme}://{host}{suffix}/"


class SourceHealth:
    """Which remote sources do not answer (ADR 0060). One failed load only skips its
    picture; the second in a row within ``FAILURE_WINDOW_S`` takes the source off for
    ``OFFLINE_S`` (cached pictures still come). A load that works ends it at once.
    Used from the loop, the preparing threads and the warmer."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._failures: dict[str, tuple[int, float, str, str]] = {}  # n, at, error, since
        self._until: dict[str, float] = {}  # monotonic

    def failed(self, source_id: str, error: str) -> bool:
        """Count a failure; True when the source is offline now."""
        now = time.monotonic()
        with self._lock:
            n, at, _error, since = self._failures.get(source_id, (0, 0.0, "", ""))
            if not n or now - at > FAILURE_WINDOW_S:  # monotonic may start near 0
                n, since = 0, datetime.now(UTC).isoformat(timespec="seconds")
            n += 1
            self._failures[source_id] = (n, now, error[:200], since)
            if n >= FAILURES_OFFLINE:
                self._until[source_id] = now + OFFLINE_S
                return True
            return False

    def worked(self, source_id: str) -> None:
        with self._lock:
            self._failures.pop(source_id, None)
            self._until.pop(source_id, None)

    def is_offline(self, source_id: str) -> bool:
        with self._lock:
            return self._until.get(source_id, 0) > time.monotonic()

    def active(self) -> dict[str, float]:
        now = time.monotonic()
        with self._lock:
            return {s: until for s, until in self._until.items() if until > now}

    def details(self) -> list[dict[str, str]]:
        """The sources that are offline now, with the last error and since when."""
        active = self.active()
        with self._lock:
            return [{"id": s, "error": self._failures.get(s, (0, 0, "", ""))[2],
                     "since": self._failures.get(s, (0, 0, "", ""))[3]}
                    for s in sorted(active)]


@dataclass
class Prepared:
    image_id: int
    picture: Image.Image | None  # laid out at the logical screen size; None: unreadable
    overlay: tuple[Image.Image, tuple[int, int]] | None = None  # RGBA box and its position
    error: str = ""


class DisplayApp:
    def __init__(self, paths: Paths) -> None:
        self.paths = paths
        factory.apply_pending(paths)  # before anything opens the database (ADR 0074)
        paths.ensure()
        uploads.seed(paths)
        self.cfg = config_mod.load(paths.config_file)
        self.conn = db.open_db(paths.database)
        self._readers = threading.local()  # one connection per preparing thread
        self.commands: queue.Queue[dict[str, Any]] = queue.Queue()
        self.screen = screen_mod.Screen()
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="prepare")
        # previous/show from the live view: not queued behind a slow download (ADR 0055)
        self.urgent = ThreadPoolExecutor(max_workers=1, thread_name_prefix="urgent")
        self._nav: tuple[int, Future[Prepared], float, int] | None = None  # move loading
        # loads pictures from the network into the cache, beside the preparing thread
        self.warmer = ThreadPoolExecutor(max_workers=1, thread_name_prefix="cache")
        # the small copy of the screen for the live view (ADR 0061)
        self.snapshots = ThreadPoolExecutor(max_workers=1, thread_name_prefix="snapshot")
        self._warm_conn: Any = None  # the warmer thread's own connection
        self._warming: set[int] = set()
        self.prefetched: dict[int, Future[Prepared]] = {}
        self._address_pending: int | None = None  # a picture address waits for its time
        self.health = SourceHealth()  # sources that do not answer (ADR 0060)
        self._offline_seen: frozenset[str] = frozenset()
        self.playlist = Playlist(self._candidates, "shuffle", **self._mix(), **self._boost())
        self.running = True
        self.paused = False
        self.manual_on: bool | None = None  # set by the API; reset at the next schedule switch
        self.schedule_wanted: bool | None = None
        self.adhoc_mode: str | None = None
        self.adhoc_until = 0.0  # monotonic
        self.adhoc_total_s = 0  # the duration chosen for the running mode
        self.adhoc_session_id: int | None = None
        self.shown_adhoc = False  # the current picture was selected by an ad-hoc mode
        self._pending_adhoc: int | None = None  # first picture of a mode, loading ahead
        self._pending_until = 0.0  # monotonic; the slideshow stops waiting for it then
        self._adhoc_seq = 0  # changes when a session starts or ends (live view refresh)
        self._close_stale_sessions()
        self.dimmed = False
        self.is_on = True
        self.current: Prepared | None = None
        self.shown_at = 0.0  # monotonic
        self.shown_wall = ""
        self.next_change = 0.0
        self._rerender: tuple[int, Future[Prepared]] | None = None
        self.retry_at = 0.0  # monotonic; no new turn before it after a failed one
        self._unreachable_logged: dict[str, float] = {}
        self._open_error = ""  # the last reason the screen did not open
        self.overlay_until = 0.0
        self.overlay_visible = False
        self.frame_plain = None
        self.frame_overlay = None
        self.info_until = time.monotonic() + config_mod.STARTUP_INFO_S
        self.info_drawn_at = 0.0
        self.needs_redraw = True
        self.last_open_try = 0.0
        self.outputs = screen_mod.output_signature()
        self.index_signature: tuple[Any, ...] = ()
        self.history_inserts = 0
        self._status_lock = threading.Lock()
        self._status: dict[str, Any] = {}
        # long polling: "status" with wait=<seq> answers when the live state changed
        self._status_changed = threading.Condition(self._status_lock)
        self._status_seq = 0
        self._live_state: tuple[Any, ...] | None = None
        self._timers: dict[str, float] = {}
        self.awake_until = time.time() + AWAKE_GRACE_S  # wall clock
        self.suspend_offset = _suspend_offset()
        self._web_url_cache = ""
        self._web_url_at = -1e9
        self.setup_ap: dict[str, Any] = {}  # the WLAN setup network while it runs
        self.power_switched = -1e9  # monotonic time of the last switch of the screen
        self.edge_preview: tuple[tuple[float, float, float, float], float] | None = None
        # the info card in the top-right corner (ADR 0059): its text, the image and place
        # on the upright picture, and the surface for the screen made from them
        self.card_text = ""
        self.card_image: tuple[Image.Image, tuple[int, int]] | None = None
        self._card_file: tuple[float, dict[str, Any] | None] = (-1.0, None)
        self._card_surface: tuple[Any, Any] | None = None  # (key, (surface, place))
        self.gestures = Gestures()
        self._touched: str | None = None  # the half of the picture touched last, to do
        self._touch_at: float | None = None  # monotonic; a touch changes the picture
        self._touch_hint: tuple[Any, Any] | None = None  # the arrow: (surface, place)

    # ------------------------------------------------------------------ helpers
    @property
    def lang(self) -> str:
        return self.cfg.system.language or i18n.system_language()

    def _sources(self) -> dict[str, int]:
        """Source id -> minimum rating, for the sources the slideshow shows. The spotlight
        "Webcams" shows every webcam directory, also one left out of the slideshow
        (ADR 0081)."""
        if getattr(getattr(self, "playlist", None), "adhoc", None) == "webcams":
            return {s.id: 0 for s in self.cfg.sources if s.type in config_mod.WEBCAM_TYPES}
        return {s.id: s.min_rating for s in self.cfg.sources if s.enabled}

    def _webcam_count(self) -> int:
        ids = [s.id for s in self.cfg.sources if s.type in config_mod.WEBCAM_TYPES]
        if not ids:
            return 0
        return int(self.conn.execute(
            f"SELECT COUNT(*) FROM images WHERE status = 'ok' AND source_id IN "
            f"({','.join('?' * len(ids))})", ids).fetchone()[0])

    def _mix(self) -> dict[str, Any]:
        """How the playlist mixes the sources (ADR 0017)."""
        return {"mix": "weights" if self.cfg.slideshow.weighted else "pictures",
                "weights": {s.id: config_mod.WEIGHT_VALUES[s.weight] for s in self.cfg.sources},
                "every": {s.id: s.every_n for s in self.cfg.sources if s.every_n > 0}}

    def _boost(self) -> dict[str, Any]:
        """How much more often favorites and new pictures come (ADR 0027)."""
        show = self.cfg.slideshow
        return {"favorite": config_mod.BOOST if show.favorites else 1.0,
                "new": config_mod.BOOST if show.new_pictures else 1.0,
                "new_days": config_mod.NEW_DAYS}

    def _offline_sources(self) -> frozenset[str]:
        return frozenset(self.health.active())

    def _candidates(self) -> list[Any]:
        self._offline_seen = self._offline_sources()
        addresses = {s.id for s in self.cfg.sources if s.enabled and s.on_demand}
        orientation = None
        if self.cfg.slideshow.fit == "matching":  # only pictures that fill the screen
            w, h = self._logical_size()
            orientation = "landscape" if w >= h else "portrait"
        playlist = getattr(self, "playlist", None)  # none yet at the first loading
        return load_candidates(self.conn, self._sources(), self.cfg.slideshow.exclude_terms(),
                               self._offline_seen, addresses,
                               duplicates=self.cfg.slideshow.duplicates,
                               orientation=orientation,
                               live={s.id for s in self.cfg.sources if s.live},
                               known=playlist.candidates if playlist else None)

    def _every(self, name: str, seconds: float) -> bool:
        now = time.monotonic()
        if now - self._timers.get(name, 0) >= seconds:
            self._timers[name] = now
            return True
        return False

    def _logical_size(self) -> tuple[int, int]:
        from .render import logical_size

        return logical_size(self.screen.size, self.cfg.display.rotation)

    def _cache_size(self) -> tuple[int, int]:
        """The size cached pictures are scaled to; also told to the server (ADR 0021)."""
        size = self._logical_size()
        if min(size) <= 0:
            return cache.DEFAULT_SCREEN
        cache.remember_screen(self.paths, size)
        return size

    def _framed(self, draw: Any) -> Any:
        """``draw(size)`` for the visible part of the screen, on black at its place."""
        from .render import framed, inner_area

        size = self._logical_size()
        inner, offset = inner_area(size, self.cfg.display.edges())
        return framed(draw(inner), size, offset)

    # ------------------------------------------------------------------ IPC
    def handle(self, message: dict[str, Any]) -> dict[str, Any]:
        """Runs in the IPC thread."""
        cmd = message.get("cmd")
        if cmd == "status":
            with self._status_changed:
                wait = message.get("wait")
                if isinstance(wait, int) and not isinstance(wait, bool):
                    # the server asks again at once when this ends: it holds one IPC
                    # thread, never the display loop (ADR 0031)
                    limit = min(float(message.get("wait_s") or 0), STATUS_WAIT_MAX_S)
                    self._status_changed.wait_for(
                        lambda: self._status_seq != wait or not self.running, limit)
                return {"ok": True, **self._status, "seq": self._status_seq}
        if cmd in ("next", "previous", "pause", "resume", "toggle_pause", "reload", "show",
                   "display", "edges", "adhoc"):
            self.commands.put(message)
            return {"ok": True}
        return {"ok": False, "error": f"unknown command {cmd!r}"}

    def _publish_status(self) -> None:
        status = {
            "image_id": self.current.image_id if self.current else None,
            "shown_at": self.shown_wall,
            "paused": self.paused,
            "display_on": self.is_on,
            "manual": self.manual_on,
            "seconds_left": max(0, round(self.next_change - time.monotonic()))
            if self.current and not self.paused else None,
            "interval_s": self.cfg.slideshow.interval_s,
            "image_count": len(self.playlist),
            "adhoc": self.adhoc_mode,
            "adhoc_seq": self._adhoc_seq,
            "adhoc_left": max(0, round(self.adhoc_until - time.monotonic()))
            if self.adhoc_mode else None,
            "adhoc_minutes": max(1, round(self.adhoc_total_s / 60))
            if self.adhoc_mode else None,
            # the screen takes another on/off command after this many seconds
            "power_ready_in": max(0, round(self.power_switched + POWER_SETTLE_S
                                           - time.monotonic())),
            "power_settle_s": POWER_SETTLE_S,  # the whole dead time, for the button
            "power_pending": self._power_target() != self.is_on,
            "offline_sources": sorted(self._offline_sources()),
            "offline_details": self.health.details(),  # last error and since when
            "can_go_back": self.playlist.cursor > 0,
            "web_url": self._web_url(),  # what the QR code holds by default
            # prepared already: the web interface loads its preview ahead of the change
            "next_image_id": next(iter(self.prefetched), None),
            # where "previous" goes: the live view shows it at once when pressed
            "previous_image_id": self.playlist.history[self.playlist.cursor - 1]
            if self.playlist.cursor > 0 else None,
            "screen": {
                "width": self.screen.size[0], "height": self.screen.size[1],
                "driver": self.screen.driver,
                "output": self.screen.output.connector if self.screen.output else None,
                "open": self.screen.is_open,
            },
        }
        # what the live view shows; a change wakes the server's waiting status request
        live = (status["image_id"], status["shown_at"], status["paused"], status["display_on"],
                status["can_go_back"], status["image_count"], status["next_image_id"],
                status["previous_image_id"],
                bool(status["power_ready_in"]), status["power_pending"],
                tuple(status["offline_sources"]), status["adhoc"], status["adhoc_seq"])
        with self._status_changed:
            self._status = status
            if live != self._live_state:
                self._live_state = live
                self._status_seq += 1
                self._status_changed.notify_all()

    def _apply(self, message: dict[str, Any]) -> None:
        cmd = message["cmd"]
        self.awake_until = max(self.awake_until, time.time() + AWAKE_GRACE_S)
        if cmd == "next":
            self._advance("next")
        elif cmd == "previous":
            self._advance("previous")
        elif cmd == "pause":
            self.paused = True
        elif cmd == "resume":
            self.paused = False
            self.next_change = time.monotonic() + self.cfg.slideshow.interval_s
        elif cmd == "toggle_pause":
            self._apply({"cmd": "resume" if self.paused else "pause"})
        elif cmd == "show":
            try:
                image_id = int(message.get("id", 0))
            except (TypeError, ValueError):
                return
            self._advance("show", image_id)
        elif cmd == "display":
            state = message.get("state")
            self.manual_on = None if state == "auto" else bool(state == "on")
            self._update_power()
        elif cmd == "reload":
            self.edge_preview = None
            self._reload()
            self._check_index()  # a deleted picture leaves the screen at once
        elif cmd == "edges":
            try:
                edges = tuple(max(0.0, min(20.0, round(float(message.get(k, 0)), 1)))
                              for k in ("top", "right", "bottom", "left"))
                if not all(math.isfinite(e) for e in edges):
                    return
            except (TypeError, ValueError):
                return
            self.edge_preview = (edges, time.monotonic() + EDGE_PREVIEW_S)  # type: ignore[assignment]
            self.needs_redraw = True
        elif cmd == "adhoc":
            mode = str(message.get("mode") or "")
            if not mode:
                self._finish_adhoc("stopped")
                return
            if mode not in config_mod.ADHOC_MODES:
                return
            try:
                seconds = int(message.get("seconds") or 0)
            except (TypeError, ValueError):
                return
            if seconds > 0:
                self._start_adhoc(mode, seconds)

    def _close_stale_sessions(self) -> None:
        """A display restart ends an ad-hoc session that was still open."""
        rows = self.conn.execute(
            "SELECT id, mode FROM adhoc_sessions WHERE ended_at IS NULL").fetchall()
        now = logbook.now_iso()
        for row in rows:
            self.conn.execute(
                "UPDATE adhoc_sessions SET ended_at = ?, end_reason = 'restart' WHERE id = ?",
                (now, row["id"]))
            logbook.record(self.conn, "mode_ended", "info", mode=row["mode"], reason="restart")

    def _open_session(self, mode: str) -> int:
        now = logbook.now_iso()
        self._adhoc_seq += 1
        return self.conn.execute(
            "INSERT INTO adhoc_sessions (mode, started_at) VALUES (?, ?)",
            (mode, now)).lastrowid

    def _end_session(self, mode: str, reason: str) -> None:
        now = logbook.now_iso()
        if self.adhoc_session_id is not None:
            self.conn.execute(
                "UPDATE adhoc_sessions SET ended_at = ?, end_reason = ? WHERE id = ?",
                (now, reason, self.adhoc_session_id))
        self.adhoc_session_id = None
        self._adhoc_seq += 1
        logbook.record(self.conn, "mode_ended", "info", mode=mode, reason=reason)

    def _refresh_frames(self) -> None:
        """Rebuild the current picture after the ad-hoc badge state changed."""
        if self.current is not None and self.current.picture is not None:
            self._frames(self.current)
            self.needs_redraw = True

    def _start_adhoc(self, mode: str, seconds: int) -> None:
        if self.adhoc_mode is not None:
            self._finish_adhoc("replaced")
        count = self._webcam_count() if mode == "webcams" else self.playlist.adhoc_count(mode)
        if count == 0:
            # no suitable picture: record the short session without touching the playlist
            # or the picture already prepared for the normal slideshow
            self.adhoc_session_id = self._open_session(mode)
            log.info("temporary mode %s for %d s", mode, seconds)
            logbook.record(self.conn, "mode_started", "info", mode=mode,
                           minutes=max(1, round(seconds / 60)))
            self._end_session(mode, "exhausted")
            return
        self.adhoc_mode = mode
        self.adhoc_until = time.monotonic() + seconds
        self.adhoc_total_s = seconds
        self.adhoc_session_id = self._open_session(mode)
        self.playlist.set_adhoc(mode)
        self._drop_prefetch()
        self._nav = None
        log.info("temporary mode %s for %d s", mode, seconds)
        logbook.record(self.conn, "mode_started", "info", mode=mode,
                       minutes=max(1, round(seconds / 60)))
        if self.is_on and self.screen.is_open:
            ahead = self.playlist.peek_ahead(1)
            target = ahead[0] if ahead else None
            if target is None:
                self._finish_adhoc("exhausted")
                return
            # load the first picture in the background: the live view and the stop button
            # stay responsive while a remote picture is on its way
            self.prefetched[target] = self.executor.submit(
                self._prepare, target, self._logical_size())
            self._pending_adhoc = target
            self._pending_until = time.monotonic() + PREPARE_TIMEOUT_S
            self._prefetch_next()

    def _finish_adhoc(self, reason: str) -> None:
        if self.adhoc_mode is None:
            return
        mode = self.adhoc_mode
        self.adhoc_mode = None
        self.adhoc_until = 0.0
        self.adhoc_total_s = 0
        self._pending_adhoc = None
        self.playlist.set_adhoc(None)
        self._drop_prefetch()
        self._end_session(mode, reason)
        log.info("temporary mode %s ended (%s)", mode, reason)
        self._refresh_frames()
        if self.is_on and self.screen.is_open:
            self._prefetch_next()  # the normal next picture can load in the background

    def _reload(self) -> None:
        old = self.cfg
        self.cfg = config_mod.load(self.paths.config_file)
        self.playlist.set_mix(**self._mix())
        self.playlist.set_boost(**self._boost())
        self.playlist.refresh()
        self._drop_prefetch()
        if old.display.rotation != self.cfg.display.rotation:
            self.screen.close()  # reopen with the new orientation
        if self.current:
            # in the background: the loop must not wait for it (a download may be
            # running in the prepare thread); the old frames stay until it is ready
            self._rerender_current(wait=False)
        self.next_change = self.shown_at + self.cfg.slideshow.interval_s
        self._update_dim()
        self._update_power()
        self._check_card(force=True)
        self.needs_redraw = True

    # ------------------------------------------------------------------ preparing images
    def _root_missing(self, row: Any) -> bool:
        """The folder of a source on disk is not there (unplugged disk, lost mount): its
        pictures are not gone, they show again when it is back."""
        src = self.cfg.source(row["source_id"])
        return src is not None and not row["remote"] and not source_root(
            self.paths, src).is_dir()

    def _prepare(self, image_id: int, size: tuple[int, int]) -> Prepared:
        """Worker thread: decode, lay out, format the overlay text."""
        from .render import framed, inner_area

        reader = getattr(self._readers, "conn", None)
        if reader is None:
            reader = self._readers.conn = db.connect(self.paths.database)
        row = reader.execute("SELECT * FROM images WHERE id = ?", (image_id,)).fetchone()
        if row is None:
            return Prepared(image_id, None, error="gone")
        full = size
        size, offset = inner_area(full, self.cfg.display.edges())
        path = self._fetch(reader, row, full)
        if isinstance(path, Prepared):
            return path
        picture = self._decode(row, path, size)
        if isinstance(picture, Prepared):
            return picture
        keep_right = self._paste_corner(picture, size, row)
        box = self._caption(row, size, keep_right)
        if box is not None:
            box = (box[0], (box[1][0] + offset[0], box[1][1] + offset[1]))
        return Prepared(image_id, framed(picture, full, offset), box)

    def _fetch(self, reader: Any, row: Any, screen: tuple[int, int]) -> Path | Prepared:
        """The file of a picture, loaded from its source if needed; a Prepared with the
        error when it cannot be had. Remote sources count as offline only after the
        second failure (ADR 0060)."""
        image_id, source_id = row["id"], row["source_id"]
        # a picture that comes over the network now: its source's health counts
        loads = row["remote"] and (row["cached_at"] is None or self.cfg.is_live(source_id))
        if loads and self.health.is_offline(source_id):
            return Prepared(image_id, None, error="offline")
        try:
            path = cache.fetch(reader, self.paths, self.cfg, row, screen=screen)
        except cache.FetchError as exc:
            if exc.slow:  # the source answers, the source stays on: skip only this picture
                return Prepared(image_id, None, error=f"slow: {exc}")
            if exc.offline:  # the second time: cached pictures only for a while (ADR 0060)
                log.warning("source %s did not answer for %s: %s", source_id, image_id, exc)
                if self.health.failed(source_id, str(exc)):
                    return Prepared(image_id, None, error=f"offline: {exc}")
                return Prepared(image_id, None, error=f"gone: {exc}")  # only this picture
            if self._root_missing(row):
                return Prepared(image_id, None, error=f"unreachable: {source_id}")
            return Prepared(image_id, None, error=f"gone: {exc}")
        if loads:
            self.health.worked(source_id)
        return Path(path)

    def _decode(self, row: Any, path: Path, size: tuple[int, int]) -> Any:
        """The picture laid out for ``size``, or a Prepared with the error. Only a decode
        error marks a picture broken; a missing drive or memory does not."""
        image_id = row["id"]
        try:
            img = imaging.open_image(path, size)
            fit = self.cfg.slideshow.fit
            source = self.cfg.source(row["source_id"])
            if source is not None and source.type in config_mod.WEBCAM_TYPES and fit != "contain":
                fit = "blur"  # webcam pictures are shown whole, never cut (ADR 0081)
            picture = imaging.compose(img, size, fit)
            img.close()
            return picture
        except (FileNotFoundError, PermissionError) as exc:
            # unmounted disk, file removed since the last scan: not the image's fault
            if self._root_missing(row):
                return Prepared(image_id, None, error=f"unreachable: {row['source_id']}")
            return Prepared(image_id, None, error=f"gone: {exc}")
        except MemoryError:
            return Prepared(image_id, None, error="gone: not enough memory")
        except OSError as exc:
            if exc.errno is not None:  # EIO, ESTALE, ENODEV: the drive, not the picture
                return Prepared(image_id, None, error=f"gone: {exc}")
            return Prepared(image_id, None, error=str(exc) or exc.__class__.__name__)
        except Exception as exc:
            return Prepared(image_id, None, error=str(exc) or exc.__class__.__name__)

    def _paste_corner(self, picture: Any, size: tuple[int, int], row: Any) -> int:
        """The map or the QR code into the corner; returns the width the text must keep
        free on the right."""
        ov = self.cfg.overlay
        if ov.corner == "off":
            return 0
        try:
            tile = self._corner(ov, size, row)
            if tile is not None:
                tile_img, where, keep_right = tile
                picture.paste(tile_img, where, tile_img)
                return keep_right
        except Exception:  # the picture is fine; show it without the map or the code
            log.exception("%s in the corner", ov.corner)
        return 0

    def _caption(self, row: Any, size: tuple[int, int], keep_right: int) -> Any:
        """The box with the picture info, or None. A picture address has a caption of its
        own (its name and how long ago it was asked) instead of the picture info."""
        ov = self.cfg.overlay
        source = self.cfg.source(row["source_id"])
        address = source is not None and source.on_demand
        webcam = source is not None and source.type in config_mod.WEBCAM_TYPES
        # a webcam always names its directory: its terms ask for it (ADR 0081)
        if not (webcam or (source.caption if address else ov.enabled)):
            return None
        try:
            if webcam:
                from pishow.sources.webcams import CREDITS

                credit = " · ".join(x for x in (CREDITS.get(source.directory, ""),
                                                self._fetched_text(row["id"])) if x)
                lines = [x for x in (row["title"] or source.name, row["place"], credit) if x]
            elif address:
                lines = [x for x in (source.name, self._fetched_text(row["id"])) if x]
            else:
                values = overlay.values(dict(row), self.lang, source.name if source else "",
                                        gps_place=ov.gps_place)
                lines = overlay.render(ov.template, values)
            text = self.cfg.display
            return overlay_box(lines, size, text.text_size_pct, ov.background_pct,
                               ov.margin_pct, keep_right, font_name=text.font,
                               bold=ov.bold, opacity_pct=ov.opacity_pct)
        except Exception:  # the picture is fine; show it without text
            log.exception("overlay of image %s", row["id"])
            return None

    def _fetched_text(self, image_id: int) -> str:
        """How long ago a picture address was asked last, for its caption."""
        found = self.conn.execute("SELECT cached_at FROM images WHERE id = ?",
                                  (image_id,)).fetchone()
        if not found or not found[0]:
            return ""
        return i18n.age(self.lang, datetime.fromtimestamp(found[0]), datetime.now())

    def _is_live(self, image_id: int) -> bool:
        row = self.conn.execute("SELECT source_id, remote FROM images WHERE id = ?",
                                (image_id,)).fetchone()
        return row is not None and bool(row["remote"]) and self.cfg.is_live(row["source_id"])

    def _prefetch_next(self) -> None:
        self._address_pending = None
        ahead = self.playlist.peek_ahead(AHEAD)
        upcoming = ahead[0] if ahead else None
        for image_id in ahead[1:]:
            if image_id not in self._warming:
                self._warming.add(image_id)
                self.warmer.submit(self._warm, image_id)
        for stale in [k for k in self.prefetched if k != upcoming]:
            self.prefetched.pop(stale).cancel()
        if upcoming is not None and upcoming not in self.prefetched:
            if self._is_live(upcoming) and (
                    time.monotonic() < self.next_change - ADDRESS_LEAD_S):
                self._address_pending = upcoming  # asked shortly before its turn
                return
            self.prefetched[upcoming] = self.executor.submit(
                self._prepare, upcoming, self._logical_size())

    def _warm(self, image_id: int) -> None:
        """Warmer thread: put a picture from the network into the cache ahead of time."""
        try:
            if self._warm_conn is None:
                self._warm_conn = db.connect(self.paths.database)
            row = self._warm_conn.execute(
                "SELECT * FROM images WHERE id = ?", (image_id,)).fetchone()
            if row is None or not row["remote"] or row["cached_at"] is not None:
                return
            if self.cfg.is_live(row["source_id"]):
                return  # loaded just before its turn, not ahead (ADR 0033, 0081)
            if self.health.is_offline(row["source_id"]):
                return
            cache.fetch(self._warm_conn, self.paths, self.cfg, row,
                        screen=self._cache_size())
            self.health.worked(row["source_id"])
        except cache.FetchError as exc:
            if exc.offline:
                log.warning("source %s did not answer for %s (ahead): %s",
                            row["source_id"], image_id, exc)
                self.health.failed(row["source_id"], str(exc))
        except Exception:
            log.exception("loading picture %s ahead failed", image_id)
        finally:
            self._warming.discard(image_id)

    def _drop_prefetch(self) -> None:
        for future in self.prefetched.values():
            future.cancel()
        self.prefetched.clear()

    def _wait(self, future: Future[Prepared]) -> Prepared | None:
        deadline = time.monotonic() + PREPARE_TIMEOUT_S
        while time.monotonic() < deadline:
            system.sd_notify("WATCHDOG=1")
            try:
                return future.result(timeout=1)
            except FutureTimeout:
                continue
            except Exception as exc:  # a bug in _prepare must not stop the slideshow
                log.exception("preparing an image failed")
                return Prepared(-1, None, error=f"internal: {exc}")
        return None

    # ------------------------------------------------------------------ slideshow
    def _advance(self, how: str, image_id: int | None = None, attempts: int = 20) -> None:
        """Move in the slideshow. It does not block the loop: a picture that is not ready
        within ``QUICK_S`` shows when it is (``_step_nav``); a newer move replaces it."""
        self._pending_adhoc = None
        if self._nav is not None:  # a newer move wins; the loading picture may come later
            self.prefetched.setdefault(self._nav[0], self._nav[1])
            self._nav = None
        if not self.is_on or not self.screen.is_open:
            # remember the move; it shows when the display is back
            if how == "next":
                self.playlist.next()
            elif how == "previous":
                self.playlist.previous()
            elif image_id is not None:
                self.playlist.show(image_id)
            return
        self.info_until = 0
        if how == "next" and self.adhoc_mode is not None \
                and self.playlist.adhoc_remaining() == 0:
            self._finish_adhoc("exhausted")
        if how == "next":
            target = self.playlist.next()
        elif how == "previous":
            target = self.playlist.previous()
            if self.current and target == self.current.image_id:
                # back from a picture that was still loading, or at the start of the
                # history: the picture on screen stays a full turn
                self.next_change = time.monotonic() + self.cfg.slideshow.interval_s
                return
        else:
            target = self.playlist.show(image_id) if image_id is not None else None
        if target is None:
            return
        future = self.prefetched.pop(target, None)
        if future is None:
            # going back or to a chosen picture must not wait behind the download of the
            # next picture in the prepare thread
            pool = self.executor if how == "next" else self.urgent
            future = pool.submit(self._prepare, target, self._logical_size())
        with contextlib.suppress(Exception):
            future.result(timeout=QUICK_S)  # most pictures: shown in this step
        self._nav = (target, future, time.monotonic() + PREPARE_TIMEOUT_S, attempts)
        self._step_nav()

    def _step_nav(self) -> bool:
        """Show the picture of the last move once it is ready. True while it loads."""
        if self._nav is None:
            return False
        target, future, deadline, attempts = self._nav
        if not future.done():
            if time.monotonic() < deadline:
                return True
            # a slow source: keep the current picture and try again at the next turn
            log.warning("image %s not ready after %d s", target, PREPARE_TIMEOUT_S)
            self._nav = None
            self.next_change = time.monotonic() + self.cfg.slideshow.interval_s
            return False
        self._nav = None
        try:
            prepared = future.result()
        except Exception as exc:  # a bug in _prepare must not stop the slideshow
            log.exception("preparing image %s failed", target)
            prepared = Prepared(target, None, error=f"internal: {exc}")
        if prepared.picture is not None:
            self._show(prepared)
            if self.adhoc_mode is not None and self.playlist.adhoc_remaining() == 0:
                # the last picture of the session is on screen: end it now and use the
                # rest of its time to load the next picture of the normal order
                self._finish_adhoc("exhausted")
            self._prefetch_next()
            return False
        self._skip(target, prepared, keep=True)
        if attempts > 1:
            self._advance("next", attempts=attempts - 1)
        else:  # nothing could be shown in this turn: do not try again at once
            self.next_change = time.monotonic() + self.cfg.slideshow.interval_s
            self.retry_at = time.monotonic() + RETRY_S
        return self._nav is not None

    def _skip(self, target: int, prepared: Prepared, keep: bool = False) -> None:
        """A picture that could not be shown: mark it broken (decode errors only) and take
        it out of the plan. ``keep``: a picture whose source folder is missing stays in the
        plan, so that the slideshow does not empty itself while a disk is unplugged."""
        error = prepared.error
        if error.startswith("unreachable"):
            source_id = error.split(":", 1)[1].strip()
            now = time.monotonic()
            if now - self._unreachable_logged.get(source_id, -UNREACHABLE_LOG_S) \
                    >= UNREACHABLE_LOG_S:
                self._unreachable_logged[source_id] = now
                log.warning("source %s: its folder is not there", source_id)
            if keep:
                return
        else:
            log.warning("image %s skipped: %s", target, error)
        if not error.startswith(NOT_BROKEN):
            self.conn.execute("UPDATE images SET status = 'broken' WHERE id = ?", (target,))
        self.playlist.drop(target)
        if error.startswith("offline") and self._offline_sources() != self._offline_seen:
            self.playlist.refresh()  # from now on only its cached pictures

    def _frames(self, prepared: Prepared) -> None:
        from .render import oriented, to_surface

        assert prepared.picture is not None
        rotation = self.cfg.display.rotation
        picture = prepared.picture
        if self.shown_adhoc:
            from .render import adhoc_badge

            picture = adhoc_badge(picture)
        base = to_surface(picture)
        self.frame_plain = oriented(base, rotation)
        if prepared.overlay:
            box, position = prepared.overlay
            with_text = base.copy()
            with_text.blit(to_surface(box), position)
            self.frame_overlay = oriented(with_text, rotation)
        else:
            self.frame_overlay = None

    def _show(self, prepared: Prepared) -> None:
        old = self._visible_frame()
        self.current = prepared
        self.shown_adhoc = self.adhoc_mode is not None
        self._frames(prepared)
        now = time.monotonic()
        self.shown_at = now
        self.shown_wall = datetime.now(UTC).isoformat(timespec="microseconds")
        self.next_change = now + self.cfg.slideshow.interval_s
        duration = self.cfg.overlay.duration_s
        self.overlay_visible = self.frame_overlay is not None
        self.overlay_until = now + duration if duration else float("inf")
        fade_s = config_mod.FADE_S if self._touch_at is None \
            else min(TOUCH_FADE_S, config_mod.FADE_S)
        if old is not None and fade_s > 0:  # always a cross-fade (ADR 0073)
            new = self._visible_frame()
            if new is not None:
                self._fade(old, new, fade_s)
        self._touch_hint = None
        self._blit(self._visible_frame(), card=True)
        self._record(prepared.image_id)
        self._snapshot()

    def _rerender_current(self, wait: bool = True) -> None:
        """Lay out the picture on screen again (new settings, another screen). It runs in
        the ``urgent`` pool, not behind the download of the next picture. ``wait``: the
        old frames do not fit any more (a screen of another size), so wait for it."""
        if self.current is None or not self.screen.is_open:
            return  # _ensure_screen calls this again once the screen is open
        future = self.urgent.submit(self._prepare, self.current.image_id,
                                    self._logical_size())
        if not wait:
            self._rerender = (self.current.image_id, future)
            return
        self._rerender = None
        self._apply_rerender(self._wait(future))

    def _step_rerender(self) -> None:
        if self._rerender is None or not self._rerender[1].done():
            return
        image_id, future = self._rerender
        self._rerender = None
        if self.current is None or self.current.image_id != image_id:
            return  # another picture came meanwhile; it has the new settings
        try:
            prepared = future.result()
        except Exception:
            log.exception("preparing image %s again failed", image_id)
            return
        self._apply_rerender(prepared)

    def _apply_rerender(self, prepared: Prepared | None) -> None:
        if prepared and prepared.picture is not None:
            self.current = prepared
            self._frames(prepared)
            self.overlay_visible = self.frame_overlay is not None and (
                time.monotonic() < self.overlay_until)
            self.needs_redraw = True
            self._snapshot()

    def _visible_frame(self) -> Any:
        """The picture as it is on the screen now (the frame surface itself, no copy)."""
        if self.current is None:
            return None
        if self.overlay_visible and self.frame_overlay is not None:
            return self.frame_overlay
        return self.frame_plain

    def _dim_overlay(self, size: tuple[int, int]) -> Any:
        import pygame

        if not self.dimmed or self.cfg.display.dim_pct <= 0:
            return None
        alpha = round(255 * min(100, self.cfg.display.dim_pct) / 100)
        overlay = pygame.Surface(size)
        overlay.fill((0, 0, 0))
        overlay.set_alpha(alpha)
        return overlay

    def _blit(self, frame: Any, card: bool = False) -> None:
        import pygame

        if frame is None or self.screen.surface is None:
            return
        self.screen.surface.fill((0, 0, 0))
        self.screen.surface.blit(frame, (0, 0))
        if card:
            self._blit_card(self.screen.surface)
            if self._touch_hint is not None:
                self.screen.surface.blit(*self._touch_hint)
        shade = self._dim_overlay(self.screen.surface.get_size())
        if shade is not None:
            self.screen.surface.blit(shade, (0, 0))
        pygame.display.flip()
        self.needs_redraw = False

    def _snapshot(self) -> None:
        """Write the small copy of the screen for the live view in its own thread: the
        picture with the info, the card and the badge (ADR 0061)."""
        prepared = self.current
        if prepared is None or prepared.picture is None:
            return
        layers = [x for x in (prepared.overlay, self.card_image) if x is not None]
        finish = None
        if self.shown_adhoc:
            from .render import adhoc_badge

            finish = adhoc_badge

        from .render import inner_area

        # the live view shows what can be seen: without the covered edges
        visible = inner_area(prepared.picture.size, self.cfg.display.edges())

        def write() -> None:
            try:
                screenshot.write(self.paths.data_dir, prepared.image_id, prepared.picture,
                                 layers, finish, visible)
            except Exception:  # only the live view misses it
                log.exception("copy of the screen")

        self.snapshots.submit(write)

    # ------------------------------------------------------------------ info card
    def _check_card(self, force: bool = False) -> None:
        """Read the card the server wrote (card.json) and draw it again when its text,
        the settings or the screen changed (ADR 0059)."""
        path = infocards.path(self.paths.data_dir)
        try:
            mtime = path.stat().st_mtime
        except OSError:
            mtime = 0.0
        if mtime != self._card_file[0]:
            self._card_file = (mtime, infocards.read(self.paths.data_dir) if mtime else None)
        text = infocards.shown_text(self.cfg, self._card_file[1])
        if text == self.card_text and not force:
            return
        self.card_text = text
        self.card_image = None
        self._card_surface = None
        if text.strip() and min(self.screen.size) > 0:
            from .render import card_box, inner_area

            size = self._logical_size()
            inner, offset = inner_area(size, self.cfg.display.edges())
            ic = self.cfg.infocard
            try:
                screen = self.cfg.display
                drawn = card_box(infocards.parse(text), inner, ic.width_pct,
                                 screen.text_size_pct, ic.background_pct, ic.margin_pct,
                                 screen.font, ic.bold, ic.opacity_pct)
            except Exception:  # the picture is fine: show it without the card
                log.exception("info card")
                drawn = None
            if drawn is not None:
                box, (x, y) = drawn
                self.card_image = (box, (x + offset[0], y + offset[1]))
        self.needs_redraw = True
        self._snapshot()

    def _blit_card(self, surface: Any) -> None:
        if self.card_image is None or self.current is None:
            return
        from .render import oriented, rotate_rect, to_surface

        rotation = self.cfg.display.rotation
        key = (id(self.card_image), rotation, surface.get_size())
        if self._card_surface is None or self._card_surface[0] != key:
            box, (x, y) = self.card_image
            place = rotate_rect((x, y, box.width, box.height), self._logical_size(), rotation)
            self._card_surface = (key, (oriented(to_surface(box), rotation), place[:2]))
        card, place = self._card_surface[1]
        surface.blit(card, place)

    def _fade(self, old: Any, new: Any, duration: float) -> None:
        import pygame

        surface = self.screen.surface
        start = time.monotonic()
        clock = pygame.time.Clock()
        shade = self._dim_overlay(surface.get_size())
        try:  # ``new`` is the frame itself: it must not keep the alpha
            while True:
                progress = (time.monotonic() - start) / duration
                if progress >= 1:
                    break
                new.set_alpha(round(255 * progress))
                surface.blit(old, (0, 0))
                surface.blit(new, (0, 0))
                self._blit_card(surface)
                if self._touch_hint is not None:
                    surface.blit(*self._touch_hint)
                if shade is not None:
                    surface.blit(shade, (0, 0))
                pygame.display.flip()
                self._events()
                if self._touched is not None:  # a touch does not wait for the fade
                    break
                clock.tick(30)
        finally:
            new.set_alpha(None)

    def _record(self, image_id: int) -> None:
        session = self.adhoc_session_id if self.adhoc_mode is not None else None
        self.conn.execute(
            "INSERT INTO history (image_id, shown_at, adhoc_session) VALUES (?, ?, ?)",
            (image_id, self.shown_wall, session))
        self.history_inserts += 1
        if self.history_inserts % 200 == 0:
            self.conn.execute("DELETE FROM history WHERE id < (SELECT MAX(id) FROM history) - ?",
                              (HISTORY_KEEP,))

    def _corner(self, ov: Any, size: tuple[int, int], row: Any
                ) -> tuple[Image.Image, tuple[int, int], int] | None:
        """Worker thread: the map of the country or the QR code for the bottom-right
        corner (RGBA, its opacity as alpha), its place in the visible area and the room
        the picture info keeps free at the right edge (ADR 0056)."""
        from .render import QR_LABEL, boxed, corner, margins, qr_image, qr_tile

        side = round(min(size) * ov.corner_size_pct / 100)
        if ov.corner == "map":
            from pishow import geomap

            lat, lon = row["gps_lat"], row["gps_lon"]
            if lat is None or lon is None:
                return None
            keys = row.keys()
            hint = row["geo_country"] if "geo_country" in keys else ""
            tile = geomap.country_map(float(lat), float(lon), side, hint or "")
            if tile is None:
                return None
        else:
            text = ov.qr_text.strip() or self._web_url()
            if not text:
                return None
            qr = qr_image(text, side)
            if qr is None:
                return None
            # the address of the web interface: "Live-Info" above it says what it opens
            tile = qr_tile(qr, "" if ov.qr_text.strip() else QR_LABEL)
        # below 100 % the picture shines through; the dark box behind it is set apart
        tile = boxed(tile, ov.corner_background_pct, ov.corner_opacity_pct)
        margin_px = margins(size, ov.corner_margin_pct)
        where = corner(size, tile.size, "bottom-right", margin_px)
        return tile, where, margin_px[0] + tile.width + round(tile.width * 0.1)

    def _web_url(self) -> str:
        """The address of the live view for the QR code, looked up at most once a minute.
        Plain HTTP with the IP address: guests meet no certificate warning (ADR 0053)."""
        now = time.monotonic()
        if now - self._web_url_at > 60:
            port = os.environ.get("PISHOW_PORT", "80")
            suffix = "" if port == "80" else f":{port}"
            addrs = system.ip_addresses()[:1]
            self._web_url_cache = web_url(
                "http", addrs[0] if addrs else socket.gethostname() + ".local", suffix)
            self._web_url_at = now
        return self._web_url_cache

    # ------------------------------------------------------------------ info screen
    def _web_base(self) -> tuple[str, str, bool]:
        """(scheme, port suffix, https) of the web interface (ADR 0019: HTTPS when the
        server has it)."""
        https = os.environ.get("PISHOW_HTTPS_PORT", "0") not in ("", "0") and (
            self.paths.tls_dir / "cert.pem").exists()
        port = os.environ.get("PISHOW_HTTPS_PORT" if https else "PISHOW_PORT",
                              "443" if https else "80")
        suffix = "" if port == ("443" if https else "80") else f":{port}"
        return ("https" if https else "http"), suffix, https

    def _urls(self) -> list[str]:
        """Addresses of the web interface, the first with the IP address."""
        scheme, suffix, https = self._web_base()
        urls = [web_url(scheme, addr, suffix) for addr in system.ip_addresses()[:2]]
        name = ""
        if https:  # the name in an uploaded certificate opens without a warning
            from pishow.server import tls

            with contextlib.suppress(Exception):
                name = tls.public_name(self.paths)
        urls.append(web_url(scheme, name or socket.gethostname() + ".local", suffix))
        return urls

    def _check_setup(self) -> None:
        """Show the WLAN setup screen while the setup network runs (ADR 0016)."""
        ap = wifi.ap_state()
        ap = ap if ap.get("active") and ap.get("ssid") else {}
        if ap != self.setup_ap:
            self.setup_ap = ap
            self.needs_redraw = True
            if not ap:
                self._web_url_at = -1e9  # the address changes with the network

    def _draw_setup(self) -> None:
        from .render import oriented, setup_image, to_surface

        lang, ap = self.lang, self.setup_ap
        scheme, suffix, _ = self._web_base()
        url = f"{scheme}://{ap.get('address', '10.42.0.1')}{suffix}/"
        steps = [
            (wifi.qr_text(ap["ssid"], ap.get("password", "")),
             [i18n.t(lang, "display_setup_step1"),
              i18n.t(lang, "display_setup_network", ssid=ap["ssid"]),
              i18n.t(lang, "display_setup_password", password=ap.get("password", ""))]),
            (url, [i18n.t(lang, "display_setup_step2"), url]),
        ]
        footer = [i18n.t(lang, "display_password_reset")]
        canvas = self._framed(
            lambda size: setup_image(size, i18n.t(lang, "display_setup_title"), steps, footer))
        self._blit(oriented(to_surface(canvas), self.cfg.display.rotation))
        self.needs_redraw = False

    def _draw_info(self, empty: bool) -> None:
        from .render import info_image, oriented, setup_image, to_surface

        lang = self.lang
        if empty:  # what to do, with a QR code of the web interface
            urls = self._urls()
            chosen = any(s.enabled for s in self.cfg.sources)
            target = urls[0] + ("settings/sources" if chosen else "settings/slideshow")
            steps = [(self.cfg.overlay.qr_text or target,
                      [i18n.t(lang, "display_add_source" if chosen else "display_choose_source"),
                       *urls])]
            title = i18n.t(lang, "display_no_images" if chosen else "display_no_source")
            footer = [i18n.t(lang, "display_password_reset")]
            canvas = self._framed(lambda size: setup_image(size, title, steps, footer))
            self._blit(oriented(to_surface(canvas), self.cfg.display.rotation))
            self.info_drawn_at = time.monotonic()
            return
        lines = [i18n.t(lang, "display_image_count", n=len(self.playlist)), ""]
        lines += self._urls()
        canvas = self._framed(lambda size: info_image(size, "pishow", lines))
        self._blit(oriented(to_surface(canvas), self.cfg.display.rotation))
        self.info_drawn_at = time.monotonic()

    def _draw_edges(self) -> None:
        from .render import edges_image, oriented, to_surface

        assert self.edge_preview is not None
        lines = [i18n.t(self.lang, "display_edges_1"), i18n.t(self.lang, "display_edges_2")]
        canvas = edges_image(self._logical_size(), self.edge_preview[0], lines)
        self._blit(oriented(to_surface(canvas), self.cfg.display.rotation))

    # ------------------------------------------------------------------ power and hotplug
    def _power_target(self) -> bool:
        wanted = self.schedule_wanted if self.schedule_wanted is not None else True
        return self.manual_on if self.manual_on is not None else wanted

    def _update_dim(self) -> None:
        d = self.cfg.display
        now = datetime.now().time()
        dimmed = bool(d.dim_enabled and d.dim_pct > 0
                      and schedule.wanted_on(now, d.dim_from, d.dim_to))
        if dimmed != self.dimmed:
            self.dimmed = dimmed
            self.needs_redraw = True

    def _update_power(self) -> None:
        d = self.cfg.display
        self._update_dim()
        if d.schedule_enabled and system.time_synchronized():
            try:
                wanted = schedule.wanted_on_week(datetime.now(), d.schedule)
            except ValueError:  # cannot happen after config.load; stay on
                wanted = True
            if self.schedule_wanted is not None and wanted != self.schedule_wanted:
                self.manual_on = None  # a schedule switch ends a manual override
            self.schedule_wanted = wanted
        else:
            self.schedule_wanted = None
        target = self._power_target()
        if target == self.is_on:
            self._maybe_suspend()
            return
        if time.monotonic() - self.power_switched < POWER_SETTLE_S:
            return  # the screen is still switching; step() tries again
        self.power_switched = time.monotonic()
        self.is_on = target
        log.info("display %s", "on" if target else "off")
        if target:
            system.fb_blank(False)
            if d.cec:
                system.cec(True)
            self.needs_redraw = True
            self.next_change = time.monotonic() + 2  # a fresh picture shortly after waking
        else:
            self.screen.close()
            system.fb_blank(True)
            if d.cec:
                system.cec(False)
        self._maybe_suspend()

    def _maybe_suspend(self) -> None:
        """Suspend the Pi while the schedule has the display off (ADR 0011): not after a
        manual switch, not within the grace time after a command or a wake-up, not in the
        update window, and only where the Pi can wake itself by its RTC."""
        d = self.cfg.display
        if not (d.sleep and d.schedule_enabled and self.schedule_wanted is False
                and self.manual_on is None and not self.is_on):
            return
        if time.time() < self.awake_until or not system.time_synchronized():
            return
        s = self.cfg.system
        window = (s.update_from, s.update_until) if s.auto_update and s.update_check else None
        seconds = schedule.sleep_seconds_week(datetime.now(), d.schedule, window)
        if seconds is None or not system.suspend_available():
            return
        log.info("suspending for %d s", seconds)
        # no second try while the suspend is under way; a wake-up sets the grace time
        self.awake_until = time.time() + 120
        if not system.suspend_for(seconds):
            self.awake_until = time.time() + AWAKE_GRACE_S

    def _check_resume(self) -> None:
        """A suspend (ours or another) shows as a jump between the boot clock, which
        counts suspended time, and the monotonic clock, which does not."""
        offset = _suspend_offset()
        if offset - self.suspend_offset > 5:
            log.info("resumed after %d s", offset - self.suspend_offset)
            self.awake_until = time.time() + AWAKE_GRACE_S
            self.needs_redraw = True
        self.suspend_offset = offset

    def _check_outputs(self) -> None:
        if screen_mod.windowed():
            return
        outputs = screen_mod.output_signature()
        if outputs != self.outputs:
            log.info("display outputs changed: %s", [f"{o.connector} {o.mode}" for o in outputs])
            self.outputs = outputs
            if self.screen.is_open:
                self.screen.close()  # reopened with the new mode by the main loop

    def _ensure_screen(self) -> bool:
        if self.screen.is_open:
            return True
        now = time.monotonic()
        if now - self.last_open_try < OPEN_RETRY_S:
            return False
        self.last_open_try = now
        old_size = self.screen.size
        try:
            self.screen.open()
        except Exception as exc:
            # once per cause, not every 10 s for days without a connected screen
            if str(exc) != self._open_error:
                log.warning("cannot open the screen: %s (retry every %d s)", exc, OPEN_RETRY_S)
                self._open_error = str(exc)
            self.screen.close()
            return False
        if self._open_error:
            log.info("screen open again")
        self._open_error = ""
        self._cache_size()  # the server loads for this screen from now on
        if self.screen.size != old_size:
            self._drop_prefetch()
        if self.current:
            self._rerender_current()
        self._check_card(force=True)  # another screen: another size and place
        self.gestures.reset()
        self._reset_touch()
        self.needs_redraw = True
        return True

    def _check_index(self) -> None:
        row = self.conn.execute(
            # meta_rev: a remote picture's rating and size are known after its first load
            "SELECT COUNT(*), MAX(id), MAX(indexed_at), TOTAL(hidden), TOTAL(favorite), "
            "TOTAL(meta_rev) "
            "FROM images WHERE status = 'ok'"
        ).fetchone()
        signature = tuple(row)
        if signature != self.index_signature:
            self.index_signature = signature
            self.playlist.refresh()
            self._drop_prefetch()
            if self.current and not self.playlist.known(self.current.image_id):
                self.next_change = 0  # the shown image was removed

    def _step_pending_adhoc(self) -> bool:
        """While the first picture of a new mode loads, keep the loop running. Returns
        True while it is still loading (the slideshow must not advance meanwhile)."""
        target = self._pending_adhoc
        if target is None:
            return False
        if self.adhoc_mode is None:
            self._pending_adhoc = None
            return False
        ahead = self.playlist.peek_ahead(1)
        if not ahead:
            self._pending_adhoc = None
            self._finish_adhoc("exhausted")
            return False
        if ahead[0] != target:
            # the plan changed while it loaded (settings saved, index changed, source
            # offline): wait for the picture that comes next now
            target = self._pending_adhoc = ahead[0]
        future = self.prefetched.get(target)
        if future is None:
            self._prefetch_next()
            future = self.prefetched.get(target)
            if future is None:  # a picture address waits for its turn: load it now
                future = self.prefetched[target] = self.executor.submit(
                    self._prepare, target, self._logical_size())
        if not future.done():
            if time.monotonic() < self._pending_until:
                return True
            # a slow source: keep the current picture and try again at the next turn
            log.warning("image %s not ready after %d s", target, PREPARE_TIMEOUT_S)
            self._pending_adhoc = None
            self.next_change = time.monotonic() + self.cfg.slideshow.interval_s
            return False
        self.prefetched.pop(target, None)
        try:
            prepared = future.result()
        except Exception as exc:
            log.exception("preparing image %s failed", target)
            prepared = Prepared(target, None, error=f"internal: {exc}")
        if prepared.picture is not None:
            self._pending_adhoc = None
            self.info_until = 0
            # take the picture on screen into the history, also if the plan changed
            if self.playlist.peek_ahead(1)[:1] == [target]:
                self.playlist.next()
            else:
                self.playlist.show(target)
            self._show(prepared)
            if self.adhoc_mode is not None and self.playlist.adhoc_remaining() == 0:
                self._finish_adhoc("exhausted")
            self._prefetch_next()
            return False
        # a spotlight shows every picture once: it drops this one too; its end reloads
        # the plan (set_adhoc), so a missing folder costs nothing afterwards
        self._skip(target, prepared)
        if self.adhoc_mode is None or self.playlist.adhoc_remaining() == 0:
            self._pending_adhoc = None
            self._finish_adhoc("exhausted")
            return False
        return True  # the next step loads the picture that comes next now

    # ------------------------------------------------------------------ main loop
    def _events(self) -> None:
        import pygame

        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                self.running = False
            elif event.type == pygame.KEYDOWN:
                key = {pygame.K_RIGHT: "next", pygame.K_LEFT: "previous",
                       pygame.K_SPACE: "toggle_pause"}.get(event.key)
                if key:
                    self.commands.put({"cmd": key})
                elif event.key in (pygame.K_ESCAPE, pygame.K_q) and screen_mod.windowed():
                    self.running = False
            elif event.type in (pygame.FINGERDOWN, pygame.FINGERMOTION, pygame.FINGERUP):
                self._finger(event)

    # ------------------------------------------------------------------ touchscreen
    def _finger(self, event: Any) -> None:
        import pygame

        now = time.monotonic()
        size = self._logical_size()
        finger = (event.touch_id, event.finger_id)
        x, y = upright(event.x, event.y, self.cfg.display.rotation)
        if event.type == pygame.FINGERDOWN:
            if not self._touch_dead(now):
                self.gestures.down(finger, x, y, now)
            return
        done = (self.gestures.move if event.type == pygame.FINGERMOTION
                else self.gestures.up)(finger, x, y, now, size)
        if done is not None and not self._touch_dead(now):
            self._touched = done

    def _touch_dead(self, now: float) -> bool:
        """The picture of the last touch is not on the screen yet: touches do not count."""
        return self._touched is not None or (
            self._touch_at is not None and now - self._touch_at < TOUCH_DEAD_MAX_S)

    def _step_touch(self) -> None:
        """Do the last gesture: first the arrow on the screen, then the move, which may
        have to wait for its picture (ADR 0085)."""
        side, self._touched = self._touched, None
        now = time.monotonic()
        if side is None:
            # the picture changed, or there is none to change to (no older one): the
            # arrow was visible long enough
            if self._touch_at is not None and self._nav is None and (
                    self._touch_hint is None or now - self._touch_at >= TOUCH_FADE_S):
                self._reset_touch()
            return
        self._touch_at = now
        if self.current is not None:
            self._touch_hint = self._draw_hint(side)
            self._blit(self._visible_frame(), card=True)
        back = (side == "left") != self.cfg.display.touch_reverse
        self._apply({"cmd": "previous" if back else "next"})

    def _reset_touch(self) -> None:
        self._touch_at = self._touched = None
        if self._touch_hint is not None:
            self._touch_hint = None
            self.needs_redraw = True

    def _draw_hint(self, side: str) -> tuple[Any, Any]:
        from .render import inner_area, oriented, rotate_rect, to_surface, touch_hint

        size = self._logical_size()
        inner, offset = inner_area(size, self.cfg.display.edges())
        img, (x, y) = touch_hint(inner, side)
        rotation = self.cfg.display.rotation
        place = rotate_rect((x + offset[0], y + offset[1], img.width, img.height), size, rotation)
        return oriented(to_surface(img), rotation), place[:2]

    def step(self) -> None:
        system.sd_notify("WATCHDOG=1")
        while True:
            try:
                self._apply(self.commands.get_nowait())
            except queue.Empty:
                break
        self._check_resume()
        if self.adhoc_mode is not None and time.monotonic() >= self.adhoc_until:
            self._finish_adhoc("time")
        if self._every("hotplug", HOTPLUG_EVERY_S):
            self._check_outputs()
        if self._every("schedule", SCHEDULE_EVERY_S) or self._power_target() != self.is_on:
            self._update_power()
        if self._every("index", INDEX_EVERY_S):
            self._check_index()
            if self._offline_sources() != self._offline_seen:
                self.playlist.refresh()  # a source may answer again
        if not self.is_on:
            time.sleep(0.5)
            return
        if not self._ensure_screen():
            time.sleep(0.5)
            return
        self._events()
        if self._every("setup", SETUP_EVERY_S):
            self._check_setup()
        if self.setup_ap:
            self._touched = None
            if self.needs_redraw:
                self._draw_setup()
            return
        if self.edge_preview is not None:
            self._touched = None
            if time.monotonic() < self.edge_preview[1]:
                if self.needs_redraw:
                    self._draw_edges()
                    self.needs_redraw = False
                return
            self.edge_preview = None
            self.needs_redraw = True
        now = time.monotonic()
        if len(self.playlist) == 0 and self.current is None:
            self._touched = None
            if self.needs_redraw or now - self.info_drawn_at > 30:
                self._draw_info(empty=True)
            return
        self._step_touch()
        now = time.monotonic()
        if now < self.info_until:
            if self.needs_redraw:
                self._draw_info(empty=False)
                self._prefetch_next()
            return
        # while the first picture of a mode loads, the screen still updates (picture info,
        # dimming, badge), but the slideshow does not advance
        self._step_rerender()
        loading = self._step_nav()
        loading = self._step_pending_adhoc() or loading
        if not loading and now >= self.retry_at and (
                self.current is None or (not self.paused and now >= self.next_change)):
            self._advance("next")
            return
        if not loading and self._address_pending is not None and not self.paused and (
                now >= self.next_change - ADDRESS_LEAD_S):
            self._prefetch_next()
        if self.overlay_visible and now >= self.overlay_until:
            self.overlay_visible = False
            self.needs_redraw = True
        if self._every("card", CARD_EVERY_S):
            self._check_card()
        if self.needs_redraw:
            self._blit(self._visible_frame(), card=True)

    def run(self) -> None:
        self.server = ipc.serve(self.paths.display_socket, self.handle)
        self._check_index()
        self._update_power()
        system.sd_notify("READY=1")
        try:
            while self.running:
                started = time.monotonic()
                try:
                    self.step()
                except Exception:
                    log.exception("display loop")
                    time.sleep(1)
                self._publish_status()
                now = time.monotonic()
                turn = TOUCH_POLL_S if self.gestures.active(now) else 0.1
                time.sleep(max(0.0, turn - (now - started)))
        finally:
            self.server.shutdown()
            self.paths.display_socket.unlink(missing_ok=True)
            self.screen.close()
            self.executor.shutdown(wait=False, cancel_futures=True)
            self.urgent.shutdown(wait=False, cancel_futures=True)
            self.warmer.shutdown(wait=False, cancel_futures=True)
            self.snapshots.shutdown(wait=False, cancel_futures=True)


def _suspend_offset() -> float:
    """Seconds the system has been suspended since boot (0 where unknown)."""
    boottime = getattr(time, "CLOCK_BOOTTIME", None)
    if boottime is None:
        return 0.0
    return time.clock_gettime(boottime) - time.monotonic()


def main(paths: Paths) -> None:
    app = DisplayApp(paths)

    def stop(*_: Any) -> None:
        app.running = False

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    app.run()
