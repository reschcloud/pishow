# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""REST API /api/v1 (documented in docs/api.md)."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import mimetypes
import sqlite3
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any
from urllib.parse import quote

from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response, StreamingResponse
from starlette.routing import Route

from pishow import cache, db, geo, infocards, screenshot, selfupdate, system, updatecheck, uploads
from pishow import config as config_mod
from pishow.indexer import PREVIEW_FROM, preview_path
from pishow.server.common import core, frame_name, require
from pishow.version import VERSION

log = logging.getLogger(__name__)

IMAGE_FIELDS = (
    "id", "source_id", "relpath", "taken_at", "width", "height", "camera", "artist", "lens",
    "exposure_time", "f_number", "iso", "focal_length", "gps_lat", "gps_lon", "title",
    "description", "keywords", "rating", "place",
)
SYNC_LOG_LINES = 200  # of a running sync; the page has the whole log
MARKS = ("favorite", "hidden")  # set with PATCH (ADR 0027)
# /api/v1/images/{id}/{kind}: small and medium for the live view (72 px list, ~900 px picture)
PREVIEW_KINDS = {"thumb": "t", "preview": "l", "small": "s", "medium": "m"}


def image_json(row: sqlite3.Row, cfg: Any) -> dict[str, Any]:
    """A picture as JSON (``hidden``: Config.is_hidden)."""
    data = {k: row[k] for k in IMAGE_FIELDS}
    if not data["place"] and row["geo_place"]:  # from the GPS position (ADR 0025)
        data["place"] = geo.label("en", row["geo_place"], row["geo_country"])
    data["favorite"] = bool(row["favorite"])
    data["hidden"] = cfg.is_hidden(row["source_id"], row["relpath"])
    data["keywords"] = [k.strip() for k in (row["keywords"] or "").split(",") if k.strip()]
    if "shown_at" in row.keys():  # noqa: SIM118 – sqlite3.Row has no __contains__ for keys
        data["shown_at"] = row["shown_at"]
    if "adhoc_session" in row.keys():  # noqa: SIM118
        data["adhoc"] = bool(row["adhoc_session"])
    base = f"/api/v1/images/{row['id']}"
    data["urls"] = {"thumb": f"{base}/thumb", "preview": f"{base}/preview",
                    "original": f"{base}/original"}
    return data


def _status_from(c: Any, display: dict[str, Any] | None) -> dict[str, Any]:
    current = None
    if display and display.get("image_id"):
        row = c.image(display["image_id"])
        current = image_json(row, c.config()) if row else None
    if display:
        display = {k: v for k, v in display.items() if k != "seq"}  # IPC detail only
    return {
        "version": VERSION,
        "name": frame_name(c.config()),
        "display": display or {"ok": False},
        "image": current,
        "sync": {"running": c.sync.current},
        "index": {"running": c.indexer.running, "finished": c.indexer.last_finished},
    }


async def status_data(request: Request) -> dict[str, Any]:
    c = core(request)
    return _status_from(c, await run_in_threadpool(c.display, "status"))


async def status(request: Request) -> Response:
    require(request, "view")
    return JSONResponse(await status_data(request))


async def active_card(request: Request) -> Response:
    """The info card the frame shows now (ADR 0059): its Markdown with the values in it."""
    require(request, "view")
    c = core(request)
    cfg = c.config()
    text = infocards.shown_text(cfg, infocards.read(c.paths.data_dir))
    card = infocards.active_card(cfg) if text else None
    return JSONResponse({"id": card.id if card else None, "name": card.name if card else None,
                         "text": text, "html": str(infocards.to_html(text))})


async def control(request: Request) -> Response:
    require(request, "control")
    action = request.path_params["action"]
    commands = {"next": "next", "previous": "previous", "pause": "pause", "resume": "resume",
                "toggle": "toggle_pause"}
    if action not in commands:
        raise HTTPException(404)
    answer = await run_in_threadpool(core(request).display, commands[action])
    if answer is None:
        return JSONResponse({"ok": False, "error": "display not running"}, status_code=503)
    return JSONResponse({"ok": True})


async def show(request: Request) -> Response:
    require(request, "control")
    try:
        body = await request.json()
        image_id = int(body["id"])
    except (ValueError, KeyError, TypeError) as exc:
        raise HTTPException(400, "expected {\"id\": <image id>}") from exc
    if core(request).image(image_id) is None:
        raise HTTPException(404)
    answer = await run_in_threadpool(core(request).display, "show", id=image_id)
    return JSONResponse({"ok": bool(answer)}, status_code=200 if answer else 503)


async def display_power(request: Request) -> Response:
    require(request, "control")
    state = request.path_params["state"]
    if state not in ("on", "off", "auto"):
        raise HTTPException(404)
    answer = await run_in_threadpool(core(request).display, "display", state=state)
    return JSONResponse({"ok": bool(answer)}, status_code=200 if answer else 503)


async def recent(request: Request) -> Response:
    require(request, "view")
    c = core(request)
    try:
        limit = int(request.query_params.get("limit", config_mod.RECENT_COUNT))
    except ValueError as exc:
        raise HTTPException(400, "limit must be a number") from exc
    rows = c.recent(max(1, min(limit, 500)))
    cfg = c.config()
    return JSONResponse({"images": [image_json(r, cfg) for r in rows]})


def _row_or_404(request: Request) -> sqlite3.Row:
    try:
        image_id = int(request.path_params["image_id"])
    except ValueError as exc:
        raise HTTPException(404) from exc
    row = core(request).image(image_id)
    if row is None:
        raise HTTPException(404)
    return row


async def image(request: Request) -> Response:
    if request.method == "DELETE":  # only uploaded pictures; the others belong to a source
        require(request, "admin")
        c = core(request)
        row = _row_or_404(request)
        if row["source_id"] != uploads.SOURCE_ID:
            return JSONResponse({"ok": False, "error": "not_uploaded"}, status_code=409)
        await run_in_threadpool(uploads.delete, c.paths, c.conn, [row["id"]])
        await run_in_threadpool(c.display, "reload")
        return JSONResponse({"ok": True})
    if request.method == "PATCH":  # favorite / hidden, like the buttons in the live view
        require(request, "control")
        c = core(request)
        row = _row_or_404(request)
        try:
            body = await request.json()
            marks = {k: body[k] for k in MARKS if k in body}
        except (ValueError, TypeError) as exc:
            raise HTTPException(400, "expected a JSON object") from exc
        if not marks or not all(isinstance(v, bool) for v in marks.values()):
            raise HTTPException(400, 'expected {"favorite": true|false, "hidden": true|false}')
        if c.config().is_live(row["source_id"]):  # webcams, picture addresses (ADR 0086)
            return JSONResponse({"ok": False, "error": "not_markable"}, status_code=409)
        await run_in_threadpool(c.mark, row["id"], **marks)
        return JSONResponse(image_json(c.image(row["id"]), c.config()))
    require(request, "view")
    return JSONResponse(image_json(_row_or_404(request), core(request).config()))


SCREEN_WAIT_S = 3.0  # the display writes its copy right after the picture appears


async def image_file(request: Request) -> Response:
    require(request, "view")
    row = _row_or_404(request)
    kind = request.path_params["kind"]
    c = core(request)
    if kind == "screen":  # what the screen shows, with its overlays (ADR 0061)
        deadline = time.monotonic() + SCREEN_WAIT_S
        while (found := screenshot.path_for(c.paths.data_dir, row["id"])) is None \
                and time.monotonic() < deadline:
            await asyncio.sleep(0.2)
        if found is not None:
            return FileResponse(found, media_type="image/jpeg",
                                headers={"Cache-Control": "private, no-cache"})
        kind = "medium"  # another picture by now: the picture without them
    headers = {"Cache-Control": "private, max-age=86400"}
    path = Path(row["path"])
    cfg = c.config()
    max_bytes = cfg.system.max_file_mb * 1024**2
    src = cfg.source(row["source_id"])
    if src is not None and src.live:  # a picture that changes (ADR 0033, 0081)
        headers = {"Cache-Control": "private, no-cache"}
    elif kind == "original" and row["remote"]:
        # the cache holds a copy in screen size (ADR 0021): the original comes from its source
        if not cache.is_cached_source(src):
            raise HTTPException(404)
        if row["size"] > max_bytes:
            raise HTTPException(413, "larger than the limit")
        return StreamingResponse(
            cache.stream_original(c.paths, src, row["relpath"], max_bytes=max_bytes),
            media_type=mimetypes.guess_type(row["relpath"])[0] or "application/octet-stream",
            headers={**headers, "Content-Disposition":
                     f"inline; filename*=UTF-8''{quote(Path(row['relpath']).name)}"})
    code = PREVIEW_KINDS.get(kind, "")
    usable = (code, *PREVIEW_FROM.get(code, ())) if code else ()

    def look() -> tuple[bool, int, bool]:
        """File checks in the thread pool: a slow network or USB folder must not stop
        the event loop."""
        is_file = path.is_file()
        size = path.stat().st_size if is_file and not row["remote"] else 0
        previews = any(preview_path(c.paths, row["id"], k).exists() for k in usable)
        return is_file, size, previews

    is_file, size, previews = await run_in_threadpool(look)
    if size > max_bytes:
        raise HTTPException(413, "larger than the limit")
    if row["remote"] and not is_file and not previews:
        async with c.load_work:  # waits here, not in a thread of the pool (ADR 0088)
            path = await run_in_threadpool(_load, c, row["id"])  # not in the cache (ADR 0018)
        is_file = True
    if kind == "original":
        if not is_file:
            raise HTTPException(404)
        return FileResponse(path, headers=headers, filename=path.name,
                            content_disposition_type="inline")
    if not code:
        raise HTTPException(404)
    dest = preview_path(c.paths, row["id"], code)
    if not await run_in_threadpool(dest.exists):
        async with c.preview_work:
            dest = await run_in_threadpool(c.indexer.ensure_preview, row["id"], path, code)
        if dest is None:
            raise HTTPException(404)
    return FileResponse(dest, headers=headers, media_type="image/jpeg")


def _load(c: Any, image_id: int) -> Path:
    """Load a picture of a remote folder into the cache (thread pool: own connection)."""
    conn = db.connect(c.paths.database)
    try:
        row = conn.execute("SELECT * FROM images WHERE id = ?", (image_id,)).fetchone()
        if row is None:
            raise HTTPException(404)
        return cache.fetch(conn, c.paths, c.config(), row)
    except cache.FetchError as exc:
        raise HTTPException(404 if not exc.offline else 503, str(exc)) from exc
    finally:
        conn.close()


EVENT_POLL_S = 0.4  # server-side state (sync) and displays without long polling
STATUS_WAIT_S = 15.0  # one waiting status request to the display (ADR 0031)
KEEPALIVE_S = 15.0


def _status_key(c: Any, disp: dict[str, Any]) -> tuple:
    """What the live view shows: a new event only when one of these changes."""
    return (disp.get("image_id"), disp.get("shown_at"), disp.get("paused"), disp.get("display_on"),
            disp.get("ok", True), c.sync.current, disp.get("can_go_back"),
            disp.get("image_count"), disp.get("next_image_id"),
            bool(disp.get("power_ready_in")), disp.get("power_pending"),
            tuple(disp.get("offline_sources") or ()), disp.get("adhoc"),
            disp.get("adhoc_seq"))


def live_key(c: Any, disp: dict[str, Any]) -> str:
    """Short name of a live state: the SSE event id, and data-key of the live view, so a
    page that already shows this state does not load it again."""
    return hashlib.sha1(repr(_status_key(c, disp)).encode()).hexdigest()[:12]


class StatusHub:
    """One source of live events for all open live views (ADR 0031).

    While at least one stream listens, it keeps one waiting "status" request open to the
    display: the display answers when its live state changes (or after STATUS_WAIT_S), and
    the hub asks again at once. The sync state lives in this process and is checked every
    EVENT_POLL_S. An event (with its database lookup) is built only when the state changed.
    A display without long polling (no "seq" in its answer) is asked every EVENT_POLL_S."""

    def __init__(self, c: Any) -> None:
        self.core = c
        self.listeners = 0
        self.version = 0
        self.data: dict[str, Any] | None = None
        self.key = ""
        self._key: tuple | None = None
        self._display: dict[str, Any] | None = None
        self._changed = asyncio.Event()
        self._task: asyncio.Task | None = None

    def join(self) -> None:
        self.listeners += 1
        if self._task is None or self._task.done():
            # the last state may be old: streams wait for the first new answer
            self._key, self.data = None, None
            self._task = asyncio.create_task(self._run())

    def leave(self) -> None:
        self.listeners = max(0, self.listeners - 1)

    def _ask(self, seq: int | None) -> dict[str, Any] | None:
        if seq is None:
            return self.core.display("status")
        return self.core.display("status", timeout=STATUS_WAIT_S + 3, wait=seq,
                                 wait_s=STATUS_WAIT_S)

    def _publish(self, display: dict[str, Any] | None) -> None:
        disp = display or {"ok": False}
        key = _status_key(self.core, disp)
        if key == self._key:
            return
        self._key = key
        self.key = live_key(self.core, disp)
        self.data = _status_from(self.core, display)  # c.conn: event loop only
        self.version += 1
        changed, self._changed = self._changed, asyncio.Event()
        changed.set()

    async def _run(self) -> None:
        loop = asyncio.get_running_loop()
        pending: asyncio.Future | None = None
        seq: int | None = None
        ask_at = 0.0
        received = False
        while self.listeners > 0:
            if pending is None and loop.time() >= ask_at:
                pending = asyncio.ensure_future(run_in_threadpool(self._ask, seq))
            waiting = {pending} if pending is not None else set()
            if waiting:
                await asyncio.wait(waiting, timeout=EVENT_POLL_S)
            else:
                await asyncio.sleep(EVENT_POLL_S)
            try:
                if pending is not None and pending.done():
                    display, pending = pending.result(), None
                    received = True
                    self._display = display
                    if display and isinstance(display.get("seq"), int):
                        seq = display["seq"]  # the next request waits for a change
                    else:
                        seq, ask_at = None, loop.time() + EVENT_POLL_S
                if received:
                    self._publish(self._display)  # also notices a new sync state
            except Exception as exc:  # the next round tries again; a stream must not die
                log.debug("status: %s", exc)
                pending, seq, ask_at = None, None, loop.time() + EVENT_POLL_S
        # a request may still wait in its thread; it ends by itself within STATUS_WAIT_S

    async def wait(self, seen: int, timeout: float) -> bool:
        """True when there is an event newer than ``seen``."""
        if self.version != seen and self.data is not None:
            return True
        try:
            await asyncio.wait_for(self._changed.wait(), timeout)
        except TimeoutError:
            return False
        return self.version != seen


def status_hub(request: Request) -> StatusHub:
    hub = getattr(request.app.state, "status_hub", None)
    if hub is None:
        hub = request.app.state.status_hub = StatusHub(core(request))
    return hub


async def events(request: Request) -> Response:
    """Server-sent events: ``status`` whenever the picture, pause or power state changes."""
    require(request, "view")
    hub = status_hub(request)

    async def stream() -> AsyncIterator[str]:
        hub.join()
        try:
            seen, idle = -1, 0.0
            yield "retry: 2000\n\n"  # the browser connects again after 2 s
            while not await request.is_disconnected():
                if await hub.wait(seen, 1.0):  # short: a closed tab is noticed soon
                    seen, idle = hub.version, 0.0
                    yield f"event: status\nid: {hub.key}\ndata: {json.dumps(hub.data)}\n\n"
                else:
                    idle += 1.0
                    if idle >= KEEPALIVE_S:
                        idle = 0.0
                        yield ": keepalive\n\n"
        finally:
            hub.leave()

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


async def sources(request: Request) -> Response:
    require(request, "admin")
    c = core(request)
    counts = c.counts()
    out = []
    for src in config_mod.sorted_sources(c.config().sources):
        last = c.sync.last_run(src.id)
        out.append({
            "id": src.id, "name": src.name, "type": src.type, "enabled": src.enabled,
            "images": counts.get(src.id, 0), "broken": counts.get(f"{src.id}:broken", 0),
            "syncing": c.sync.current == src.id,
            "last_sync": dict(last) if last else None,
        })
    return JSONResponse({"sources": out})


async def source_sync(request: Request) -> Response:
    """GET: the state and the log of the sync; POST: start it."""
    require(request, "admin")
    c = core(request)
    src = c.config().source(request.path_params["source_id"])
    if src is None:
        raise HTTPException(404)
    if request.method != "POST":
        syncing = c.sync.active(src)  # before the result: "ended" comes with it
        last = c.sync.last_run(src.id)
        return JSONResponse({"syncing": syncing, "last_sync": dict(last) if last else None,
                             "log": c.sync.log_text(src.id).splitlines()[-SYNC_LOG_LINES:]},
                            headers={"Cache-Control": "no-store"})
    if src.synced:
        c.sync.request(src.id)
    else:
        c.sync.request_rescan()
    return JSONResponse({"ok": True}, status_code=202)


async def rescan(request: Request) -> Response:
    require(request, "admin")
    core(request).sync.request_rescan()
    return JSONResponse({"ok": True}, status_code=202)


async def get_config(request: Request) -> Response:
    require(request, "admin")
    return JSONResponse(core(request).config().to_dict())


async def put_config(request: Request) -> Response:
    """Replace sections; sections missing in the body stay as they are."""
    require(request, "admin")
    c = core(request)
    try:
        body = await request.json()
    except ValueError as exc:
        raise HTTPException(400, "invalid JSON") from exc
    if not isinstance(body, dict):
        raise HTTPException(400, "expected an object")
    base = c.config()
    merged = base.to_dict()
    for key, value in body.items():
        if key not in merged:
            raise HTTPException(400, f"unknown section {key}")
        if isinstance(merged[key], dict) and isinstance(value, dict):
            merged[key] = {**merged[key], **value}
        else:
            merged[key] = value
    try:
        cfg = config_mod.from_dict(merged, strict=True)
    except config_mod.ConfigError as exc:
        return JSONResponse({"ok": False, "field": exc.field, "error": exc.message},
                            status_code=422)
    await run_in_threadpool(c.save_config, cfg, sources_changed="sources" in body, base=base)
    return JSONResponse(cfg.to_dict())


async def system_info(request: Request) -> Response:
    require(request, "admin")
    c = core(request)
    info = await run_in_threadpool(system.info, c.paths.data_dir)
    auto_updates = await run_in_threadpool(system.auto_updates)
    return JSONResponse({"version": VERSION, **info, "auto_updates": auto_updates,
                         "self_update": await run_in_threadpool(_self_update_state, c)})


def _self_update_state(c: Any) -> dict[str, Any]:
    release = updatecheck.available(VERSION)
    return {"version": VERSION, "latest": release.version if release else None,
            **selfupdate.state(), "last_attempt": c.updater.last_attempt()}


async def self_update(request: Request) -> Response:
    """GET: state of pishow's own update (also for polling while it runs).
    POST: install the newer release now (ADR 0010)."""
    require(request, "admin")
    c = core(request)
    if request.method == "GET":
        return JSONResponse(await run_in_threadpool(_self_update_state, c))
    outcome = await run_in_threadpool(c.updater.install_now)
    codes = {"started": 202, "none": 409, "running": 409, "unavailable": 503, "failed": 503,
             "disk_full": 507}
    return JSONResponse({"ok": outcome == "started", "result": outcome},
                        status_code=codes[outcome])


async def auto_updates(request: Request) -> Response:
    """Switch the automatic security updates of the OS (unattended-upgrades)."""
    require(request, "admin")
    state = request.path_params["state"]
    if state not in ("on", "off"):
        raise HTTPException(404)
    ok = await run_in_threadpool(system.set_auto_updates, state == "on")
    if not ok:
        return JSONResponse({"ok": False, "error": "not allowed or not installed"},
                            status_code=503)
    return JSONResponse({"ok": True, **await run_in_threadpool(system.auto_updates)})


async def system_power(request: Request) -> Response:
    require(request, "admin")
    action = request.path_params["action"]
    if action not in ("poweroff", "reboot"):
        raise HTTPException(404)

    def later() -> None:
        time.sleep(1)  # answer first
        system.power(action)

    asyncio.get_running_loop().run_in_executor(None, later)
    return JSONResponse({"ok": True}, status_code=202)


MAX_UPLOAD_FILES = 200


async def receive_uploads(request: Request) -> tuple[list[str], list[dict[str, str]]]:
    """Store the files of a multipart request (field ``files``) as uploads, then add the
    uploads source and index it. Returns (stored names, rejected [{name, error}])."""
    c = core(request)
    max_bytes = c.config().system.max_file_mb * 1024**2
    # the length is checked before anything is read; without it (chunked) the free
    # space could not be checked, and the server (h11) keeps the body to this length
    try:
        length = int(request.headers.get("content-length", ""))
    except ValueError:
        raise HTTPException(411) from None
    if length < 0:
        raise HTTPException(400)
    if length > MAX_UPLOAD_FILES * (max_bytes + 64 * 1024):
        raise HTTPException(413)
    if not await run_in_threadpool(uploads.room_for, c.paths, length):
        return [], [{"name": "", "error": "disk_full"}]
    saved: list[str] = []
    rejected: list[dict[str, str]] = []
    async with request.form(max_files=MAX_UPLOAD_FILES, max_fields=20) as form:
        for item in form.getlist("files"):
            if isinstance(item, str) or not item.filename:
                continue
            name, error = await run_in_threadpool(
                uploads.store, c.paths, item.filename, item.file, item.size or 0, max_bytes)
            if error:
                rejected.append({"name": name, "error": error})
            else:
                saved.append(name)
    if saved:
        cfg = c.config()
        new = uploads.with_source(cfg, c.paths)
        if new != cfg:
            await run_in_threadpool(c.save_config, new, True, base=cfg)
        await run_in_threadpool(c.indexer.scan, c.config(), uploads.SOURCE_ID)
    return saved, rejected


async def upload(request: Request) -> Response:
    require(request, "admin")
    saved, rejected = await receive_uploads(request)
    return JSONResponse({"ok": bool(saved), "saved": saved, "rejected": rejected},
                        status_code=200 if saved or not rejected else 422)


async def healthz(request: Request) -> Response:
    return JSONResponse({"ok": True})


routes = [
    Route("/healthz", healthz),
    Route("/api/v1/status", status),
    Route("/api/v1/cards/active", active_card),
    Route("/api/v1/events", events),
    Route("/api/v1/slideshow/show", show, methods=["POST"]),
    Route("/api/v1/slideshow/{action}", control, methods=["POST"]),
    Route("/api/v1/display/{state}", display_power, methods=["POST"]),
    Route("/api/v1/images", upload, methods=["POST"]),
    Route("/api/v1/images/recent", recent),
    Route("/api/v1/images/{image_id}", image, methods=["GET", "DELETE", "PATCH"]),
    Route("/api/v1/images/{image_id}/{kind}", image_file),
    Route("/api/v1/sources", sources),
    Route("/api/v1/sources/{source_id}/sync", source_sync, methods=["GET", "POST"]),
    Route("/api/v1/index/rescan", rescan, methods=["POST"]),
    Route("/api/v1/config", get_config),
    Route("/api/v1/config", put_config, methods=["PUT"]),
    Route("/api/v1/system", system_info),
    Route("/api/v1/system/auto-updates/{state}", auto_updates, methods=["POST"]),
    Route("/api/v1/system/update", self_update, methods=["GET", "POST"]),
    Route("/api/v1/system/{action}", system_power, methods=["POST"]),
]
