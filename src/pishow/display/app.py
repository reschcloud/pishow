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
from typing import Any

from PIL import Image

from pishow import cache, db, examples, i18n, imaging, ipc, overlay, schedule, system, wifi
from pishow import config as config_mod
from pishow.paths import Paths
from pishow.playlist import Playlist, load_candidates

from . import screen as screen_mod
from .render import overlay_box

log = logging.getLogger(__name__)

PREPARE_TIMEOUT_S = 60
HOTPLUG_EVERY_S = 5
SCHEDULE_EVERY_S = 15
INDEX_EVERY_S = 30
SETUP_EVERY_S = 5  # how often the display looks whether the WLAN setup network runs
OPEN_RETRY_S = 10
POWER_SETTLE_S = 8  # a TV needs this long to switch; later switches wait for it
EDGE_PREVIEW_S = 120  # the test picture for the covered edges stays this long
AHEAD = 3
MOTION_ZOOM = 1.15  # Ken Burns: the picture is this much larger than the screen
MOTION_FPS = 25  # pictures planned ahead: the next is prepared, the others loaded into the cache
OFFLINE_S = 5 * 60  # a source that did not answer: only cached pictures for this long
AWAKE_GRACE_S = 10 * 60  # after start, a wake-up by hand or a command: no suspend
HISTORY_KEEP = 5000


@dataclass
class Prepared:
    image_id: int
    picture: Image.Image | None  # laid out at the logical screen size; None: unreadable
    overlay: tuple[Image.Image, tuple[int, int]] | None = None  # RGBA box and its position
    error: str = ""
    # Ken Burns: picture is larger than the visible area and moves from the first to the
    # second top-left corner (in its own pixels); the QR code then stays apart from it
    motion: tuple[tuple[int, int], tuple[int, int]] | None = None
    area: tuple[int, int, int, int] = (0, 0, 0, 0)  # visible area: x, y, w, h (logical)
    qr: tuple[Image.Image, tuple[int, int]] | None = None


class DisplayApp:
    def __init__(self, paths: Paths) -> None:
        self.paths = paths
        paths.ensure()
        examples.seed(paths)
        self.cfg = config_mod.load(paths.config_file)
        self.conn = db.open_db(paths.database)
        self.reader = db.connect(paths.database)  # for the worker thread
        self.commands: queue.Queue[dict[str, Any]] = queue.Queue()
        self.screen = screen_mod.Screen()
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="prepare")
        # loads pictures from the network into the cache, beside the preparing thread
        self.warmer = ThreadPoolExecutor(max_workers=1, thread_name_prefix="cache")
        self._warm_conn: Any = None  # the warmer thread's own connection
        self._warming: set[int] = set()
        self.prefetched: dict[int, Future[Prepared]] = {}
        self.offline: dict[str, float] = {}  # source id -> monotonic time it may answer again
        self._offline_seen: frozenset[str] = frozenset()
        self.playlist = Playlist(self._candidates, self.cfg.slideshow.order, **self._mix(),
                                 **self._boost())
        self.running = True
        self.paused = False
        self.manual_on: bool | None = None  # set by the API; reset at the next schedule switch
        self.schedule_wanted: bool | None = None
        self.is_on = True
        self.current: Prepared | None = None
        self.shown_at = 0.0  # monotonic
        self.shown_wall = ""
        self.next_change = 0.0
        self.overlay_until = 0.0
        self.overlay_visible = False
        self.frame_plain = None
        self.frame_overlay = None
        self.moving: dict[str, Any] | None = None  # Ken Burns of the current picture
        self._motion_at: tuple[int, int] | None = None
        self.info_until = time.monotonic() + self.cfg.display.startup_info_s
        self.info_drawn_at = 0.0
        self.needs_redraw = True
        self.last_open_try = 0.0
        self.outputs = screen_mod.output_signature()
        self.index_signature: tuple[Any, ...] = ()
        self.history_inserts = 0
        self._status_lock = threading.Lock()
        self._status: dict[str, Any] = {}
        self._timers: dict[str, float] = {}
        self.awake_until = time.time() + AWAKE_GRACE_S  # wall clock
        self.suspend_offset = _suspend_offset()
        self._web_url_cache = ""
        self._web_url_at = -1e9
        self.setup_ap: dict[str, Any] = {}  # the WLAN setup network while it runs
        self.power_switched = -1e9  # monotonic time of the last switch of the screen
        self.edge_preview: tuple[tuple[int, int, int, int], float] | None = None

    # ------------------------------------------------------------------ helpers
    @property
    def lang(self) -> str:
        return self.cfg.display.language or i18n.system_language()

    def _sources(self) -> dict[str, int]:
        """Source id -> minimum rating, for the enabled sources the slideshow shows."""
        chosen = self.cfg.slideshow.sources
        return {s.id: s.min_rating for s in self.cfg.sources
                if s.enabled and (not chosen or s.id in chosen)}

    def _mix(self) -> dict[str, Any]:
        """How the playlist mixes the sources (ADR 0017)."""
        return {"mix": self.cfg.slideshow.mix,
                "weights": {s.id: config_mod.WEIGHT_VALUES[s.weight] for s in self.cfg.sources},
                "every": {s.id: s.every_n for s in self.cfg.sources if s.every_n > 0}}

    def _boost(self) -> dict[str, Any]:
        """How much more often favorites and new pictures come (ADR 0027)."""
        show = self.cfg.slideshow
        return {"favorite": config_mod.BOOST_VALUES[show.favorites],
                "new": config_mod.BOOST_VALUES[show.new_pictures],
                "new_days": config_mod.NEW_DAYS}

    def _offline_sources(self) -> frozenset[str]:
        now = time.monotonic()
        return frozenset(s for s, until in self.offline.items() if until > now)

    def _candidates(self) -> list[Any]:
        self._offline_seen = self._offline_sources()
        return load_candidates(self.conn, self._sources(), self.cfg.slideshow.exclude_terms(),
                               self._offline_seen)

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
        if self.cfg.slideshow.motion:  # room to move without scaling up (sharp)
            size = (round(size[0] * MOTION_ZOOM), round(size[1] * MOTION_ZOOM))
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
            with self._status_lock:
                return {"ok": True, **self._status}
        if cmd in ("next", "previous", "pause", "resume", "toggle_pause", "reload", "show",
                   "display", "edges"):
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
            # the screen takes another on/off command after this many seconds
            "power_ready_in": max(0, round(self.power_switched + POWER_SETTLE_S
                                           - time.monotonic())),
            "power_pending": self._power_target() != self.is_on,
            "offline_sources": sorted(self._offline_sources()),
            "can_go_back": self.playlist.cursor > 0,
            "web_url": self._web_url(),  # what the QR code holds by default
            # prepared already: the web interface loads its preview ahead of the change
            "next_image_id": next(iter(self.prefetched), None),
            "screen": {
                "width": self.screen.size[0], "height": self.screen.size[1],
                "driver": self.screen.driver,
                "output": self.screen.output.connector if self.screen.output else None,
                "open": self.screen.is_open,
            },
        }
        with self._status_lock:
            self._status = status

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
                edges = tuple(max(0, min(20, int(message.get(k, 0))))
                              for k in ("top", "right", "bottom", "left"))
            except (TypeError, ValueError):
                return
            self.edge_preview = (edges, time.monotonic() + EDGE_PREVIEW_S)  # type: ignore[assignment]
            self.needs_redraw = True

    def _reload(self) -> None:
        old = self.cfg
        self.cfg = config_mod.load(self.paths.config_file)
        self.playlist.set_order(self.cfg.slideshow.order)
        self.playlist.set_mix(**self._mix())
        self.playlist.set_boost(**self._boost())
        self.playlist.refresh()
        self._drop_prefetch()
        if old.display.rotation != self.cfg.display.rotation:
            self.screen.close()  # reopen with the new orientation
        if self.current:
            self._rerender_current()
        self.next_change = self.shown_at + self.cfg.slideshow.interval_s
        self._update_power()
        self.needs_redraw = True

    # ------------------------------------------------------------------ preparing images
    def _prepare(self, image_id: int, size: tuple[int, int]) -> Prepared:
        """Worker thread: decode, lay out, format the overlay text."""
        from .render import framed, inner_area

        row = self.reader.execute("SELECT * FROM images WHERE id = ?", (image_id,)).fetchone()
        if row is None:
            return Prepared(image_id, None, error="gone")
        if row["remote"] and row["cached_at"] is None and (
                self.offline.get(row["source_id"], 0) > time.monotonic()):
            return Prepared(image_id, None, error="offline")
        full, offset = size, (0, 0)
        size, offset = inner_area(full, self.cfg.display.edges())
        try:
            path = cache.fetch(self.reader, self.paths, self.cfg, row,
                               screen=self._motion_size(full))
        except cache.FetchError as exc:
            if exc.offline:  # leave the source alone for a while; cached pictures still come
                self.offline[row["source_id"]] = time.monotonic() + OFFLINE_S
                log.warning("source %s does not answer: %s", row["source_id"], exc)
                return Prepared(image_id, None, error=f"offline: {exc}")
            return Prepared(image_id, None, error=f"gone: {exc}")
        motion = None
        try:
            fit = self.cfg.slideshow.fit
            if self.cfg.slideshow.motion:
                img = imaging.open_image(path, self._motion_size(size))
                if fit == "cover" or (fit == "auto" and img.width != img.height and (
                        (img.width > img.height) == (size[0] > size[1]))):
                    big = self._motion_size(size)
                    picture = imaging.cover(img, big)
                    motion = _motion_path(big, size)
                else:  # on a blurred background or with bars: nothing to move
                    picture = imaging.compose(img, size, fit)
            else:
                img = imaging.open_image(path, size)
                picture = imaging.compose(img, size, fit)
            img.close()
        except (FileNotFoundError, PermissionError) as exc:
            # unmounted disk, file removed since the last scan: not the image's fault
            return Prepared(image_id, None, error=f"gone: {exc}")
        except Exception as exc:
            return Prepared(image_id, None, error=str(exc) or exc.__class__.__name__)
        box = None
        ov = self.cfg.overlay
        qr_width = 0
        qr = None
        if ov.qr_position != "off":
            try:
                code = self._qr(ov, size)
                if code is not None:
                    qr_img, where, qr_width = code
                    if motion is None:
                        picture.paste(qr_img, where, qr_img)
                    else:  # stays in its corner while the picture moves
                        qr = (qr_img, (where[0] + offset[0], where[1] + offset[1]))
            except Exception:  # the picture is fine; show it without the code
                log.exception("QR code")
        if ov.enabled:
            try:
                source = self.cfg.source(row["source_id"])
                values = overlay.values(dict(row), self.lang, source.name if source else "",
                                        gps_place=ov.gps_place)
                lines = overlay.render(ov.template, values)
                reserve = qr_width if ov.qr_position == ov.position else 0
                box = overlay_box(lines, size, ov.position, ov.size_pct, ov.background_pct,
                                  (ov.margin_x_pct, ov.margin_y_pct), reserve)
            except Exception:  # the picture is fine; show it without text
                log.exception("overlay of image %s", image_id)
        if box is not None:
            box = (box[0], (box[1][0] + offset[0], box[1][1] + offset[1]))
        if motion is not None:
            return Prepared(image_id, picture, box, motion=motion,
                            area=(offset[0], offset[1], size[0], size[1]), qr=qr)
        return Prepared(image_id, framed(picture, full, offset), box)

    def _motion_size(self, size: tuple[int, int]) -> tuple[int, int]:
        if not self.cfg.slideshow.motion:
            return size
        return round(size[0] * MOTION_ZOOM), round(size[1] * MOTION_ZOOM)

    def _future(self, image_id: int) -> Future[Prepared]:
        future = self.prefetched.pop(image_id, None)
        if future is None:
            future = self.executor.submit(self._prepare, image_id, self._logical_size())
        return future

    def _prefetch_next(self) -> None:
        ahead = self.playlist.peek_ahead(AHEAD)
        upcoming = ahead[0] if ahead else None
        for image_id in ahead[1:]:
            if image_id not in self._warming:
                self._warming.add(image_id)
                self.warmer.submit(self._warm, image_id)
        for stale in [k for k in self.prefetched if k != upcoming]:
            self.prefetched.pop(stale).cancel()
        if upcoming is not None and upcoming not in self.prefetched:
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
            if self.offline.get(row["source_id"], 0) > time.monotonic():
                return
            cache.fetch(self._warm_conn, self.paths, self.cfg, row,
                        screen=self._cache_size())
        except cache.FetchError as exc:
            if exc.offline:
                self.offline[row["source_id"]] = time.monotonic() + OFFLINE_S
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
    def _advance(self, how: str, image_id: int | None = None) -> None:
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
        for _attempt in range(20):
            if how == "next":
                target = self.playlist.next()
            elif how == "previous":
                target = self.playlist.previous()
                if self.current and target == self.current.image_id:
                    return  # already at the start of the history
            else:
                target = self.playlist.show(image_id) if image_id is not None else None
            if target is None:
                return
            prepared = self._wait(self._future(target))
            if prepared and prepared.picture is not None:
                self._show(prepared)
                self._prefetch_next()
                return
            if prepared is None:
                # a slow source: keep the current picture and try again at the next turn,
                # instead of queueing more pictures behind the same hanging download
                log.warning("image %s not ready after %d s", target, PREPARE_TIMEOUT_S)
                return
            reason = prepared.error
            log.warning("image %s skipped: %s", target, reason)
            if not prepared.error.startswith(("gone", "internal", "offline")):
                self.conn.execute("UPDATE images SET status = 'broken' WHERE id = ?", (target,))
            self.playlist.drop(target)
            how = "next"
            if prepared.error.startswith("offline") and (
                    self._offline_sources() != self._offline_seen):
                self.playlist.refresh()  # from now on only its cached pictures

    def _frames(self, prepared: Prepared) -> None:
        from .render import oriented, to_surface

        assert prepared.picture is not None
        rotation = self.cfg.display.rotation
        self.moving = None
        if prepared.motion is not None:
            self._motion_frames(prepared)
            return
        base = to_surface(prepared.picture)
        self.frame_plain = oriented(base, rotation)
        if prepared.overlay:
            box, position = prepared.overlay
            with_text = base.copy()
            with_text.blit(to_surface(box), position)
            self.frame_overlay = oriented(with_text, rotation)
        else:
            self.frame_overlay = None

    def _motion_frames(self, prepared: Prepared) -> None:
        """Ken Burns: the turned picture and the parts that stay put (text, QR code), each
        with its place on the physical screen."""
        from .render import oriented, rotate_rect, to_surface

        assert prepared.picture is not None
        rotation = self.cfg.display.rotation
        full = self._logical_size()

        def fixed(item: tuple[Image.Image, tuple[int, int]] | None) -> Any:
            if item is None:
                return None
            img, (x, y) = item
            place = rotate_rect((x, y, img.width, img.height), full, rotation)
            return oriented(to_surface(img), rotation), place[:2]

        self.moving = {
            "picture": oriented(to_surface(prepared.picture), rotation),
            "size": prepared.picture.size, "area": prepared.area, "path": prepared.motion,
            "rotation": rotation, "full": full, "qr": fixed(prepared.qr),
            "text": fixed(prepared.overlay),
        }
        self.frame_plain = self.frame_overlay = None
        self._motion_at = None

    def _motion_offset(self) -> tuple[int, int]:
        assert self.moving is not None
        (x0, y0), (x1, y1) = self.moving["path"]
        span = self.cfg.slideshow.interval_s + self.cfg.slideshow.transition_s
        t = min(1.0, max(0.0, (time.monotonic() - self.shown_at) / span))
        t = t * t * (3 - 2 * t)  # starts and ends gently
        return round(x0 + (x1 - x0) * t), round(y0 + (y1 - y0) * t)

    def _motion_frame(self, offset: tuple[int, int], copy: bool = False) -> Any:
        """The current picture moved to ``offset``: drawn straight onto the screen (one
        copy per frame, also fast enough on a Pi Zero), or into a new surface (``copy``,
        for the cross-fade)."""
        import pygame

        from .render import rotate_rect

        m = self.moving
        assert m is not None and self.screen.surface is not None
        buffer = self.screen.surface
        if copy:
            buffer = pygame.Surface(buffer.get_size()).convert()
        buffer.fill((0, 0, 0))
        ax, ay, aw, ah = m["area"]
        src = rotate_rect((offset[0], offset[1], aw, ah), m["size"], m["rotation"])
        dest = rotate_rect((ax, ay, aw, ah), m["full"], m["rotation"])
        buffer.blit(m["picture"], dest[:2], pygame.Rect(src))
        for key in ("qr", "text"):
            if m[key] is not None and (key == "qr" or self.overlay_visible):
                buffer.blit(*m[key])
        return buffer

    def _show(self, prepared: Prepared) -> None:
        old = self._visible_frame(copy=True)
        self.current = prepared
        self._frames(prepared)
        now = time.monotonic()
        self.shown_at = now
        self.shown_wall = datetime.now(UTC).isoformat(timespec="seconds")
        self.next_change = now + self.cfg.slideshow.interval_s
        duration = self.cfg.overlay.duration_s
        self.overlay_visible = self.frame_overlay is not None or bool(
            self.moving and self.moving["text"] is not None)
        self.overlay_until = now + duration if duration else float("inf")
        if old is not None and self.cfg.slideshow.transition == "fade":
            new = self._visible_frame(copy=True)
            if new is not None:
                self._fade(old, new)
        self._blit(self._visible_frame())
        self._record(prepared.image_id)

    def _rerender_current(self) -> None:
        if self.current is None or not self.screen.is_open:
            return  # _ensure_screen calls this again once the screen is open
        prepared = self._wait(self.executor.submit(
            self._prepare, self.current.image_id, self._logical_size()))
        if prepared and prepared.picture is not None:
            self.current = prepared
            self._frames(prepared)
            self.overlay_visible = (self.frame_overlay is not None or bool(
                self.moving and self.moving["text"] is not None)) and (
                time.monotonic() < self.overlay_until)
            self.needs_redraw = True

    def _visible_frame(self, copy: bool = False) -> Any:
        """The picture as it is on the screen now; ``copy``: a surface of its own (a
        moving picture is otherwise drawn straight onto the screen)."""
        if self.current is None:
            return None
        if self.moving is not None:
            if self.screen.surface is None:
                return None
            self._motion_at = self._motion_offset()
            return self._motion_frame(self._motion_at, copy=copy)
        if self.overlay_visible and self.frame_overlay is not None:
            return self.frame_overlay
        return self.frame_plain

    def _blit(self, frame: Any) -> None:
        import pygame

        if frame is None or self.screen.surface is None:
            return
        if frame is not self.screen.surface:  # a moving picture is drawn there already
            self.screen.surface.fill((0, 0, 0))
            self.screen.surface.blit(frame, (0, 0))
        pygame.display.flip()
        self.needs_redraw = False

    def _fade(self, old: Any, new: Any) -> None:
        import pygame

        surface = self.screen.surface
        duration = self.cfg.slideshow.transition_s
        start = time.monotonic()
        clock = pygame.time.Clock()
        while True:
            progress = (time.monotonic() - start) / duration
            if progress >= 1:
                break
            new.set_alpha(round(255 * progress))
            surface.blit(old, (0, 0))
            surface.blit(new, (0, 0))
            pygame.display.flip()
            pygame.event.pump()
            clock.tick(30)
        new.set_alpha(None)

    def _record(self, image_id: int) -> None:
        self.conn.execute("INSERT INTO history (image_id, shown_at) VALUES (?, ?)",
                          (image_id, self.shown_wall))
        self.history_inserts += 1
        if self.history_inserts % 200 == 0:
            self.conn.execute("DELETE FROM history WHERE id < (SELECT MAX(id) FROM history) - ?",
                              (HISTORY_KEEP,))

    def _qr(self, ov: Any, size: tuple[int, int]
            ) -> tuple[Image.Image, tuple[int, int], int] | None:
        """Worker thread: the QR code of the web address (RGBA, its opacity as alpha), its
        corner in the visible area and the room it takes at the side edge."""
        from .render import corner, margins, qr_image

        text = ov.qr_text.strip() or self._web_url()
        if not text:
            return None
        qr = qr_image(text, round(min(size) * 0.14))
        if qr is None:
            return None
        margin_px = margins(size, (ov.margin_x_pct, ov.margin_y_pct))
        where = corner(size, qr.size, ov.qr_position, margin_px)
        # below 100 % the picture shines through; dark modules stay darker than light ones
        qr = qr.convert("RGBA")
        qr.putalpha(round(255 * min(100, ov.qr_opacity_pct) / 100))
        return qr, where, qr.width + round(qr.width * 0.1)

    def _web_url(self) -> str:
        """The address of the web interface, looked up at most once a minute."""
        now = time.monotonic()
        if now - self._web_url_at > 60:
            urls = self._urls()
            self._web_url_cache = urls[0] if urls else ""  # an IP address if there is one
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
        urls = [f"{scheme}://{addr}{suffix}/" for addr in system.ip_addresses()[:2]]
        name = ""
        if https:  # the name in an uploaded certificate opens without a warning
            from pishow.server import tls

            with contextlib.suppress(Exception):
                name = tls.public_name(self.paths)
        urls.append(f"{scheme}://{name or socket.gethostname() + '.local'}{suffix}/")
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
        canvas = self._framed(
            lambda size: setup_image(size, i18n.t(lang, "display_setup_title"), steps))
        self._blit(oriented(to_surface(canvas), self.cfg.display.rotation))
        self.needs_redraw = False

    def _draw_info(self, empty: bool) -> None:
        from .render import info_image, oriented, to_surface

        lang = self.lang
        if empty:
            lines = [i18n.t(lang, "display_no_images"), i18n.t(lang, "display_add_source"), ""]
        else:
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

    def _update_power(self) -> None:
        d = self.cfg.display
        if d.schedule_enabled and system.time_synchronized():
            wanted = schedule.wanted_on(datetime.now().time(), d.on_time, d.off_time)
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
        seconds = schedule.sleep_seconds(datetime.now(), d.on_time, d.off_time, window)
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
            log.warning("cannot open the screen: %s (retry in %d s)", exc, OPEN_RETRY_S)
            self.screen.close()
            return False
        self._cache_size()  # the server loads for this screen from now on
        if self.screen.size != old_size:
            self._drop_prefetch()
        if self.current:
            self._rerender_current()
        self.needs_redraw = True
        return True

    def _check_index(self) -> None:
        row = self.conn.execute(
            "SELECT COUNT(*), MAX(id), MAX(indexed_at), TOTAL(hidden), TOTAL(favorite) "
            "FROM images WHERE status = 'ok'"
        ).fetchone()
        signature = tuple(row)
        if signature != self.index_signature:
            self.index_signature = signature
            self.playlist.refresh()
            self._drop_prefetch()
            if self.current and self.current.image_id not in {
                c.id for c in self._candidates()
            }:
                self.next_change = 0  # the shown image was removed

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

    def step(self) -> None:
        system.sd_notify("WATCHDOG=1")
        while True:
            try:
                self._apply(self.commands.get_nowait())
            except queue.Empty:
                break
        self._check_resume()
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
            if self.needs_redraw:
                self._draw_setup()
            return
        if self.edge_preview is not None:
            if time.monotonic() < self.edge_preview[1]:
                if self.needs_redraw:
                    self._draw_edges()
                    self.needs_redraw = False
                return
            self.edge_preview = None
            self.needs_redraw = True
        now = time.monotonic()
        if len(self.playlist) == 0 and self.current is None:
            if self.needs_redraw or now - self.info_drawn_at > 30:
                self._draw_info(empty=True)
            return
        if now < self.info_until:
            if self.needs_redraw:
                self._draw_info(empty=False)
                self._prefetch_next()
            return
        if self.current is None or (not self.paused and now >= self.next_change):
            self._advance("next")
            return
        if self.overlay_visible and now >= self.overlay_until:
            self.overlay_visible = False
            self.needs_redraw = True
        if self.moving is not None and not self.needs_redraw and self.screen.surface is not None \
                and self.is_on and self._motion_offset() != self._motion_at:
            self.needs_redraw = True  # the picture moved by at least one pixel
        if self.needs_redraw:
            self._blit(self._visible_frame())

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
                period = 1 / MOTION_FPS if self.moving is not None else 0.1
                time.sleep(max(0.0, period - (time.monotonic() - started)))
        finally:
            self.server.shutdown()
            self.paths.display_socket.unlink(missing_ok=True)
            self.screen.close()
            self.executor.shutdown(wait=False, cancel_futures=True)
            self.warmer.shutdown(wait=False, cancel_futures=True)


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


def _motion_path(big: tuple[int, int], size: tuple[int, int]
                 ) -> tuple[tuple[int, int], tuple[int, int]]:
    """Ken Burns: from one corner region of the larger picture to the opposite one, so
    that each picture moves in another direction."""
    import random

    room_x, room_y = big[0] - size[0], big[1] - size[1]
    start = (random.randint(0, room_x), random.randint(0, room_y))
    end = (room_x - start[0], room_y - start[1])
    if abs(end[0] - start[0]) + abs(end[1] - start[1]) < (room_x + room_y) // 3:
        start, end = (0, random.randint(0, room_y)), (room_x, random.randint(0, room_y))
    return start, end
