# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""HTML pages: companion view, image details, sign-in and settings."""

from __future__ import annotations

import asyncio
import logging
import os
import re
import threading
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, fields, replace
from dataclasses import field as dc_field
from datetime import datetime
from functools import partial
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote

from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Route

from pishow import (
    backup,
    cache,
    db,
    factory,
    i18n,
    logbook,
    notify,
    overlay,
    selfupdate,
    stats,
    system,
    updatecheck,
    uploads,
    usb,
    wifi,
)
from pishow import config as config_mod
from pishow.config import Source
from pishow.credentials import hash_password, new_token, verify_password
from pishow.playlist import excluded, load_candidates, shares
from pishow.server import charts, forms, tls
from pishow.server.api import MAX_UPLOAD_FILES, live_key, receive_uploads, status_data
from pishow.server.common import (
    LEVELS,
    core,
    https_url,
    language,
    need,
    redirect,
    render,
    require,
    slugify,
)
from pishow.sources import hostkeys, rclone
from pishow.version import VERSION

SECTIONS = {
    "slideshow": config_mod.Slideshow,
    "overlay": config_mod.Overlay,
    "display": config_mod.Display,
}
LOGIN_WINDOW_S, LOGIN_MAX_FAILURES = 300, 10
LOGIN_FORM_BYTES = 8192
LOGIN_TRACKED_CLIENTS = 512
log = logging.getLogger(__name__)


def _is_fetch(request: Request) -> bool:
    return request.headers.get("x-requested-with") == "fetch"


# ---------------------------------------------------------------------------- companion
async def home(request: Request) -> Response:
    if (r := need(request, "view")) is not None:
        return r
    c = core(request)
    cfg = c.config()
    status = await status_data(request)
    recent = c.recent_entries(config_mod.RECENT_COUNT)
    for entry in recent:
        if entry["kind"] == "image":
            row = entry["image"]
            entry["image"] = {**_summary(request, row), "not_shown": _not_shown(cfg, row),
                              "adhoc": bool(row["adhoc_session"])}
    display = status["display"]
    next_id = display.get("next_image_id")
    previous_id = display.get("previous_image_id")
    template = "_live.html" if request.query_params.get("part") == "live" else "home.html"
    # sources the frame cannot reach now, by name, with the last error (ADR 0060)
    names = {src.id: src.name for src in cfg.sources}
    details = {o.get("id"): o for o in display.get("offline_details") or []
               if isinstance(o, dict)}
    offline = [{"name": names.get(sid, sid), "error": str(details.get(sid, {}).get("error", "")),
                "since": str(details.get(sid, {}).get("since", ""))}
               for sid in display.get("offline_sources") or []]
    return render(request, template, status=status, recent=recent, offline=offline,
                  shape=_screen_shape(cfg, display),
                  live_key=live_key(c, display),
                  modes=[m for m in config_mod.ADHOC_MODES if m != "webcams" or any(
                      s.type in config_mod.WEBCAM_TYPES for s in cfg.sources)],
                  durations=config_mod.ADHOC_MINUTES,
                  current=_summary(request, status["image"]) if status["image"] else None,
                  next_url=f"/api/v1/images/{next_id}/medium" if next_id else "",
                  previous_url=f"/api/v1/images/{previous_id}/medium" if previous_id else "")


def _overlay_values(request: Request, image: dict[str, Any] | Any
                    ) -> tuple[dict[str, Any], dict[str, str]]:
    """The row of a picture (from the database or the API) and its placeholder values in
    the viewer's language."""
    cfg = core(request).config()
    row = dict(image)
    if isinstance(row.get("keywords"), list):
        row["keywords"] = ", ".join(row["keywords"])
    src = cfg.source(row.get("source_id", ""))
    vals = overlay.values(row, language(request), src.name if src else row.get("source_id", ""),
                          gps_place=cfg.overlay.gps_place)
    return row, vals


def _summary(request: Request, image: dict[str, Any] | Any) -> dict[str, Any]:
    """Title and the facts of the live view, without labels and only when present."""
    cfg = core(request).config()
    row, vals = _overlay_values(request, image)
    people = " · ".join(v for v in (row.get("artist") or "", vals["camera"]) if v)
    facts = [vals["place"], vals["date"], people, vals["source"]]
    recent_facts = [vals["date"], vals["place"], vals["source"]]
    name = vals["title"] or Path(str(row.get("relpath") or "")).name or str(row["id"])
    return {"id": row["id"], "title": vals["title"], "name": name, "source": vals["source"],
            "favorite": bool(row.get("favorite")),
            "hidden": cfg.is_hidden(row["source_id"], row["relpath"]),
            "markable": not cfg.is_live(row["source_id"]),
            "facts": [value for value in facts if value],
            "recent_facts": [value for value in recent_facts if value]}


def _meta_rows(request: Request, image: dict[str, Any] | Any) -> list[tuple[str, str]]:
    """Label/value pairs for an image, in the viewer's language."""
    lang = language(request)
    row, vals = _overlay_values(request, image)
    out = []
    for key in ("title", "description", "date", "time", "place", "camera", "lens", "exposure",
                "keywords", "rating", "folder", "filename", "source"):
        if vals.get(key):
            out.append((i18n.t(lang, f"meta_{key}"), vals[key]))
    if row.get("width") and row.get("height"):
        out.append((i18n.t(lang, "meta_size"), f"{row['width']} × {row['height']}"))
    return out


async def image_page(request: Request) -> Response:
    if (r := need(request, "view")) is not None:
        return r
    try:
        row = core(request).image(int(request.path_params["image_id"]))
    except ValueError:
        row = None
    if row is None:
        raise HTTPException(404)
    osm = None
    if row["gps_lat"] is not None and row["gps_lon"] is not None:
        osm = (f"https://www.openstreetmap.org/?mlat={row['gps_lat']}&mlon={row['gps_lon']}"
               f"#map=15/{row['gps_lat']}/{row['gps_lon']}")
    cfg = core(request).config()
    _, vals = _overlay_values(request, row)
    heading = vals["title"] or Path(str(row["relpath"])).name
    return render(request, "image.html", image=row, heading=heading,
                  meta=_meta_rows(request, row), osm=osm,
                  uploaded=row["source_id"] == uploads.SOURCE_ID,
                  markable=not cfg.is_live(row["source_id"]),
                  not_shown=_not_shown(cfg, row),
                  message=msg if (msg := request.query_params.get("msg", "")) in {
                      f"mark_{k}" for k in MARKS} else "")


def _not_shown(cfg: Any, row: Any) -> str:
    """Why the slideshow does not show this picture ("" if it does): then the frame
    cannot show it on request either."""
    src = cfg.source(row["source_id"])
    if src is None or not src.enabled:
        return "source"
    if row["status"] != "ok":
        return "broken"
    if cfg.is_hidden(row["source_id"], row["relpath"]):
        return "hidden"
    if src.min_rating and (row["rating"] or 0) < src.min_rating and not (
            row["remote"] and row["meta_rev"] == 0):
        return "rating"
    if not src.on_demand and excluded(row, cfg.slideshow.exclude_terms()):
        return "excluded"
    return ""


UPLOADS_URL = "/settings/sources/uploads"
UPLOADS_PER_PAGE = 24


async def uploads_remove(request: Request) -> Response:
    """Delete the uploaded pictures selected in the gallery of the uploads page."""
    if (r := need(request, "admin")) is not None:
        return r
    c = core(request)
    form = await request.form()
    ids = [int(v) for v in form.getlist("id") if str(v).isdigit()]
    page = str(form.get("page", "1"))
    page = page if page.isdigit() and len(page) <= 5 else "1"
    deleted = await run_in_threadpool(uploads.delete, c.paths, c.conn, ids)
    if deleted:
        await run_in_threadpool(c.display, "reload")
        return redirect(f"{UPLOADS_URL}?deleted={deleted}&page={page}#gallery")
    return redirect(f"{UPLOADS_URL}?none=1&page={page}#gallery")


async def _receive_uploads(request: Request) -> Response:
    """Store an upload form and redirect to the result (no new upload on reload; app.js
    sends the form itself for its progress and follows the redirect)."""
    c = core(request)
    saved, rejected = await receive_uploads(request)
    if not saved and not rejected:
        rejected = [{"name": "", "error": "none"}]
    url = f"{UPLOADS_URL}?uploaded={len(saved)}"
    if rejected:
        key = new_token()
        if len(c.upload_feedback) >= 32:
            c.upload_feedback.pop(next(iter(c.upload_feedback)))
        c.upload_feedback[key] = [dict(r, name=r["name"][:200]) for r in rejected]
        request.session["upload_feedback"] = key
        url += f"&feedback={key}"
    return redirect(url)


def _uploads_context(request: Request, rejected: list[dict[str, str]]) -> dict[str, Any]:
    """What the uploads page shows above the settings of the source: the upload form
    and its result, the Telegram hint and one page of the gallery."""
    c = core(request)
    q = request.query_params
    count = q.get("uploaded", "")
    saved = [""] * min(int(count), MAX_UPLOAD_FILES) if count.isascii() \
        and count.isdigit() and len(count) <= 3 else []
    key = q.get("feedback")
    if key and key == request.session.get("upload_feedback"):
        request.session.pop("upload_feedback", None)
        rejected = c.upload_feedback.pop(key, [])
    total = uploads.count(c.conn)
    pages = max(1, -(-total // UPLOADS_PER_PAGE))
    page = q.get("page", "1")
    page_no = min(int(page), pages) if page.isascii() and page.isdigit() \
        and len(page) <= 5 and int(page) >= 1 else 1
    cfg = c.config()
    telegram = cfg.notify.telegram and bool(cfg.notify.chat_id_list()) \
        and bool(c.credentials.load().telegram_token)
    deleted = q.get("deleted", "")
    return {
        "uploaded": saved, "rejected": rejected, "max_files": MAX_UPLOAD_FILES,
        "upload_mb": min(uploads.MAX_FILE_BYTES // 1024**2, cfg.system.max_file_mb),
        "pictures": uploads.pictures(c.conn, UPLOADS_PER_PAGE,
                                     (page_no - 1) * UPLOADS_PER_PAGE),
        "total": total, "page": page_no, "pages": pages, "telegram": telegram,
        "deleted": int(deleted) if deleted.isdigit() and len(deleted) <= 5 else 0,
        "none_selected": q.get("none") == "1"}


async def image_delete(request: Request) -> Response:
    require(request, "admin")
    c = core(request)
    try:
        image_id = int(request.path_params["image_id"])
    except ValueError as exc:
        raise HTTPException(404) from exc
    if not await run_in_threadpool(uploads.delete, c.paths, c.conn, [image_id]):
        raise HTTPException(404)
    await run_in_threadpool(c.display, "reload")
    return redirect(f"{UPLOADS_URL}?deleted=1#gallery")


MARKS = {"favorite": {"favorite": True}, "unfavorite": {"favorite": False},
         "hide": {"hidden": True}, "unhide": {"hidden": False}}


async def image_mark(request: Request) -> Response:
    """Favorite or hide a picture from the live view or its page (ADR 0027)."""
    require(request, "control")
    form = await request.form()
    marks = MARKS.get(str(form.get("mark", "")))
    try:
        image_id = int(request.path_params["image_id"])
    except ValueError as exc:
        raise HTTPException(404) from exc
    if marks is None:
        raise HTTPException(400)
    c = core(request)
    row = c.image(image_id)
    if row is None:
        raise HTTPException(404)
    if c.config().is_live(row["source_id"]):  # webcams, picture addresses (ADR 0086)
        raise HTTPException(409, "webcams and picture addresses take no marks")
    if not await run_in_threadpool(c.mark, image_id, **marks):
        raise HTTPException(404)
    if _is_fetch(request):  # the live view loads its part again itself
        return Response(status_code=204)
    back = str(form.get("back", ""))
    mark = str(form.get("mark", ""))
    return redirect(back if back == "/" else f"/image/{image_id}?msg=mark_{mark}")


async def hidden_page(request: Request) -> Response:
    """Settings › Slideshow › Hide pictures: the word filter on a page of its own for
    many entries, with a list that can be searched (ADR 0035)."""
    if (r := need(request, "admin")) is not None:
        return r
    c = core(request)
    cfg = c.config()
    current = cfg.slideshow
    errors: dict[str, str] = {}
    message = request.query_params.get("msg", "") if request.method == "GET" else ""
    message = message if message in ("saved",) else ""
    if request.method == "POST":
        form = await request.form()
        obj, errors = forms.parse(form, config_mod.Slideshow, ["exclude"], current)
        if not errors:
            await run_in_threadpool(c.save_config, replace(cfg, slideshow=obj), base=cfg)
            return redirect("/settings/hidden?msg=saved")
        current = obj
    field = forms.section_fields(current, ["exclude"])[0]
    field.error = errors.get("exclude", "")
    return render(request, "hidden.html", field=field, message=message, errors=errors,
                  status_code=422 if errors else 200)


async def control(request: Request) -> Response:
    """Form fallback for the buttons; app.js sends the same POST with fetch."""
    require(request, "control")
    action = request.path_params["action"]
    c = core(request)
    if action in ("next", "previous", "toggle"):
        cmd = {"toggle": "toggle_pause"}.get(action, action)
        await run_in_threadpool(c.display, cmd)
    elif action in ("on", "off", "auto"):
        await run_in_threadpool(c.display, "display", state=action)
    elif action == "edges":  # test picture on the screen while the edges are set
        require(request, "admin")
        form = await request.form()
        try:
            edges = {k: round(float(str(form.get(f"edge_{k}_pct", "0")) or 0), 1)
                     for k in ("top", "right", "bottom", "left")}
        except ValueError as exc:
            raise HTTPException(400) from exc
        if not all(0 <= v <= 20 for v in edges.values()):  # also NaN
            raise HTTPException(400)
        await run_in_threadpool(c.display, "edges", **edges)
    elif action == "show":
        form = await request.form()
        try:
            await run_in_threadpool(c.display, "show", id=int(str(form.get("id", ""))))
        except ValueError as exc:
            raise HTTPException(400) from exc
    elif action == "mode":
        form = await request.form()
        if form.get("action") == "off" or form.get("mode") == "off":
            await run_in_threadpool(c.display, "adhoc", mode="")
        else:
            mode = str(form.get("mode", ""))
            minutes = str(form.get("minutes", ""))
            if mode not in config_mod.ADHOC_MODES or minutes not in {
                    str(m) for m in config_mod.ADHOC_MINUTES}:
                raise HTTPException(400)
            await run_in_threadpool(c.display, "adhoc", mode=mode,
                                    seconds=int(minutes) * 60)
    else:
        raise HTTPException(404)
    if _is_fetch(request):
        return Response(status_code=204)
    return redirect("/")


# ---------------------------------------------------------------------------- sign-in
def _client(request: Request) -> str:
    return request.client.host if request.client else "?"


async def _password_form(request: Request) -> dict[str, str]:
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != (
            "application/x-www-form-urlencoded"):
        raise HTTPException(415)
    body = bytearray()
    async for chunk in request.stream():
        if len(chunk) > LOGIN_FORM_BYTES - len(body):
            raise HTTPException(413)
        body.extend(chunk)
    try:
        return {k: values[-1] for k, values in parse_qs(
            body.decode("utf-8"), keep_blank_values=True, max_num_fields=4).items()}
    except ValueError as exc:
        raise HTTPException(400) from exc


async def login(request: Request) -> Response:
    c = core(request)
    creds = c.credentials.load()
    if not creds.admin_password:
        return redirect("/setup")
    nxt = request.query_params.get("next", "/settings")
    if not nxt.startswith("/") or nxt.startswith("//"):
        nxt = "/settings"
    error = ""
    if request.method == "POST":
        ip = _client(request)
        now = time.monotonic()
        for client, attempts in list(c.login_failures.items()):
            if now - attempts[-1] >= LOGIN_WINDOW_S:
                del c.login_failures[client]
        recent = [t for t in c.login_failures.get(ip, []) if now - t < LOGIN_WINDOW_S]
        if len(recent) >= LOGIN_MAX_FAILURES or (
                not recent and len(c.login_failures) >= LOGIN_TRACKED_CLIENTS):
            error = "login_locked"
            for client, at in list(c.login_locked_logged.items()):
                if now - at >= LOGIN_WINDOW_S:
                    del c.login_locked_logged[client]
            if ip not in c.login_locked_logged and (
                    len(c.login_locked_logged) < LOGIN_TRACKED_CLIENTS):
                # a client that keeps trying writes one line, not one per request
                c.login_locked_logged[ip] = now
                logbook.record(c.conn, "login_locked", "warn", ip=ip)
            await asyncio.sleep(1)
        else:
            recent.append(now)
            c.login_failures[ip] = recent
            form = await _password_form(request)
            async with c.password_work:
                valid = await run_in_threadpool(verify_password, form.get("password", ""),
                                                creds.admin_password)
            if valid and c.credentials.load().admin_session == creds.admin_session:
                c.login_failures.pop(ip, None)
                request.session.clear()
                request.session["admin"] = creds.admin_session
                logbook.record(c.conn, "login_ok", "ok", ip=ip)
                return redirect(nxt)
            logbook.record(c.conn, "login_failed", "warn", ip=ip)
            await asyncio.sleep(1)
            error = "login_failed"
    return render(request, "login.html", error=error, next=nxt,
                  status_code=200 if not error else 401)


async def logout(request: Request) -> Response:
    if request.session.get("admin"):
        logbook.record(core(request).conn, "logout", "info", ip=_client(request))
    request.session.clear()
    return redirect("/")


async def setup(request: Request) -> Response:
    """First start without an admin password (installation without install.sh)."""
    c = core(request)
    creds = c.credentials.load()
    if creds.admin_password:
        return redirect("/login")
    error = ""
    if request.method == "POST":
        form = await _password_form(request)
        pw, pw2 = str(form.get("password", "")), str(form.get("password2", ""))
        if len(pw) < 8:
            error = "password_short"
        elif pw != pw2:
            error = "password_mismatch"
        else:
            async with c.password_work:
                password_hash = await run_in_threadpool(hash_password, pw)
            changed = c.credentials.change_password(password_hash, creds)
            if changed is None:
                return redirect("/login")
            request.session["admin"] = changed.admin_session
            logbook.record(c.conn, "password_changed", "info")
            return redirect("/")  # the start pictures play; the live view shows what next
    return render(request, "setup.html", error=error)


# ---------------------------------------------------------------------------- settings
async def settings(request: Request) -> Response:
    if (r := need(request, "admin")) is not None:
        return r
    return render(request, "settings.html")


async def help_page(request: Request) -> Response:
    """Help for everyone: it holds nothing about this frame (texts in the locales)."""
    return render(request, "help.html")


async def section(request: Request) -> Response:
    if (r := need(request, "admin")) is not None:
        return r
    name = request.path_params["section"]
    if name not in SECTIONS:
        raise HTTPException(404)
    c = core(request)
    cfg = c.config()
    current = getattr(cfg, name)
    errors: dict[str, str] = {}
    saved = request.method == "GET" and request.query_params.get("msg") == "saved"
    names = [f.name for f in fields(SECTIONS[name])]
    if name == "display" and not await run_in_threadpool(system.suspend_available):
        names.remove("sleep")  # only where the Pi can suspend and wake by itself (ADR 0011)
    if name == "slideshow":
        names.remove("exclude")  # has a page of its own: /settings/hidden
    qr_default = ""
    counts: dict[str, int] | None = None
    if name == "overlay":  # the QR code's default content, shown in its field
        display = await run_in_threadpool(c.display, "status")
        qr_default = (display or {}).get("web_url") or ""
    if request.method == "POST":
        form = await request.form()
        obj, errors = forms.parse(form, SECTIONS[name], names, current)
        if name == "overlay" and qr_default and obj.qr_text.strip() == qr_default:
            obj.qr_text = ""  # the default stays the default when the address changes
        new_sources = cfg.sources
        if name == "slideshow":  # the check boxes switch the sources on and off (ADR 0032)
            counts = await run_in_threadpool(_source_counts, c, cfg, obj)
            new_sources, mix_errors = _parse_mix(form, cfg.sources, counts)
            errors.update(mix_errors)
            checked = set(form.getlist("sources"))
            new_sources = [replace(s, enabled=s.id in checked) for s in new_sources]
            if cfg.sources and not checked & {s.id for s in cfg.sources}:
                errors["sources"] = "no_source_chosen"
        if not errors:
            switched_on = [s for s, old in zip(new_sources, cfg.sources, strict=True)
                           if s.enabled and not old.enabled]
            changed = any(s.enabled != old.enabled
                          for s, old in zip(new_sources, cfg.sources, strict=True))
            new_cfg = replace(cfg, **{name: obj}, sources=new_sources)
            await run_in_threadpool(c.save_config, new_cfg, sources_changed=changed, base=cfg)
            cfg = new_cfg
            for src in switched_on:  # its pictures may have changed while it was off
                if src.synced:
                    c.sync.request(src.id)
            # a reload of the page must not send the form again
            return redirect(f"/settings/{name}?msg=saved")
        else:
            current = obj
    fields_ = forms.section_fields(current, names)
    for f in fields_:
        f.error = errors.get(f.name, "")
        if f.name == "qr_text" and not f.value and qr_default:
            f.value = qr_default
    extra: dict[str, Any] = {}
    if name == "overlay":
        sample = overlay.sample_values(language(request))
        extra.update(placeholders=[(p, sample[p]) for p in overlay.PLACEHOLDERS],
                     margin_default=config_mod.MARGIN_PCT, text=cfg.display,
                     sample_lines=overlay.render(current.template, sample))
    if name == "slideshow":
        defaults, source_defaults = config_mod.Slideshow(), config_mod.Source()
        if counts is None:  # a few thousand rows: not in the event loop
            counts = await run_in_threadpool(_source_counts, c, cfg, current)
        extra.update(mix_rows=_mix_rows(c, cfg, current, new_sources if errors else None,
                                        counts),
                     weights=config_mod.WEIGHTS,
                     weight_values=config_mod.WEIGHT_VALUES,
                     mix_defaults={
                         "weighted": defaults.weighted, "favorites": defaults.favorites,
                         "new_pictures": defaults.new_pictures,
                         "weight_step": config_mod.WEIGHTS.index(source_defaults.weight),
                         "every_n": source_defaults.every_n})
    return render(request, "section.html", section=name, fields=fields_, saved=saved,
                  errors=errors, sources=cfg.sources,
                  exclude_count=len(cfg.slideshow.exclude_terms()),
                  status_code=422 if errors else 200, **extra)


async def overlay_sample(request: Request) -> Response:
    """The overlay lines of the invented picture for a template (drawing in the settings)."""
    require(request, "admin")
    template = request.query_params.get("template", "")[:2000]
    lines = overlay.render(template, overlay.sample_values(language(request)))
    return JSONResponse({"lines": lines})


# the last counts of _source_counts and what they depend on: counting needs a few
# seconds on a Pi with tens of thousands of pictures, the page opens often
_counts_cache: tuple[Any, dict[str, int]] | None = None


def _source_counts(c: Any, cfg: Any, show: Any) -> dict[str, int]:
    """Pictures the slideshow can show from each source, after rating and word filter."""
    global _counts_cache
    addresses = frozenset(s.id for s in cfg.sources if s.on_demand)
    ratings = {s.id: s.min_rating for s in cfg.sources}
    terms = show.exclude_terms()
    # what can change a count: rows, their state, rating, metadata revision, fingerprint
    signature = tuple(c.conn.execute(
        "SELECT COUNT(*), MAX(id), TOTAL(status = 'ok'), TOTAL(hidden), TOTAL(rating), "
        "TOTAL(meta_rev), TOTAL(remote), COUNT(fingerprint), MAX(indexed_at) "
        "FROM images").fetchone())
    key = (id(c.conn), signature, tuple(sorted(ratings.items())), addresses, tuple(terms),
           show.duplicates)
    cached = _counts_cache
    if cached is not None and cached[0] == key:
        return dict(cached[1])
    counts: dict[str, int] = {}
    for cand in load_candidates(c.conn, ratings, terms, on_demand=addresses,
                                duplicates=show.duplicates, last_shown=False):
        counts[cand.source_id] = counts.get(cand.source_id, 0) + 1
    _counts_cache = (key, counts)
    return dict(counts)


def _parse_mix(form: Any, sources: list[Source],
               counts: dict[str, int]) -> tuple[list[Source], dict[str, str]]:
    """Weight and fetch interval of each source from the slideshow form (ADR 0017, 0040)."""
    out, errors = [], {}
    for src in sources:
        weight = str(form.get(f"weight_{src.id}", src.weight))
        if weight.isdigit() and int(weight) < len(config_mod.WEIGHTS):  # the slider's step
            weight = config_mod.WEIGHTS[int(weight)]
        if counts.get(src.id, 0) > 1:  # no fetch interval for sources with several pictures
            every = "0"
        else:
            every = str(form.get(f"every_n_{src.id}", src.every_n)).strip() or "0"
        if weight not in config_mod.WEIGHTS:
            weight = src.weight
        if not every.isdigit() or int(every) > 1000:
            errors["sources"] = "invalid_number"
            every = "0" if counts.get(src.id, 0) > 1 else str(src.every_n)
        out.append(replace(src, weight=weight, every_n=int(every)))
    return out, errors


def _mix_rows(c: Any, cfg: Any, show: Any,
              sources: list[Source] | None = None,
              counts: dict[str, int] | None = None) -> list[dict[str, Any]]:
    """The sources with their pictures and share as the slideshow would mix them.

    ``sources``: as sent in a form that had errors, so that the check boxes keep them.
    """
    sources = sources or cfg.sources
    if counts is None:
        counts = _source_counts(c, cfg, show)
    active = {s.id: counts.get(s.id, 0) for s in sources if s.enabled}
    share = shares(active, {s.id: config_mod.WEIGHT_VALUES[s.weight] for s in sources},
                   {s.id: s.every_n for s in sources},
                   weighted=show.weighted)

    def pct(value: float | None) -> str:
        if value is None:
            return "–"
        return "< 1 %" if 0 < value < 0.01 else f"{round(value * 100)} %"

    rows = [{"src": s, "count": counts.get(s.id, 0), "chosen": s.enabled,
             "share": pct(share.get(s.id)), "step": config_mod.WEIGHTS.index(s.weight),
             "color": i % 6} for i, s in enumerate(config_mod.sorted_sources(sources))]
    x = 0.0
    for r in rows:  # the segments of the share bar, in percent of its width
        width = round(share.get(r["src"].id, 0.0) * 100, 2)
        r["bar"] = (round(x, 2), width)
        x += width
    return rows


async def sources(request: Request) -> Response:
    if (r := need(request, "admin")) is not None:
        return r
    c = core(request)
    counts = c.counts()
    display = await run_in_threadpool(c.display, "status")
    offline = set((display or {}).get("offline_sources") or [])
    rows = []
    for src in config_mod.sorted_sources(c.config().sources):
        last = c.sync.last_run(src.id)
        # one state only: off, error (last sync failed or the frame cannot reach it) or ok
        state = "off" if not src.enabled else (
            "error" if src.id in offline or (last and last["status"] == "error") else "ok")
        rows.append({"src": src, "images": counts.get(src.id, 0),
                     "broken": counts.get(f"{src.id}:broken", 0), "state": state})
    message = request.query_params.get("msg", "")
    return render(request, "sources.html", rows=rows, types=config_mod.SOURCE_TYPES,
                  message=message if message in ("source_deleted",) else "")


# the webcam list interval in the form, in hours (the configuration keeps minutes)
WEBCAM_MAX_H = 24

# where the pictures of a source come from; a change makes the local copy obsolete
LOCATION_FIELDS = ("type", "url", "vendor", "host", "port", "user", "share", "domain", "path",
                   "directory")


async def source_edit(request: Request) -> Response:
    if (r := need(request, "admin")) is not None:
        return r
    c = core(request)
    cfg = c.config()
    source_id = request.path_params.get("source_id")
    is_uploads = source_id == uploads.SOURCE_ID
    rejected: list[dict[str, str]] = []
    upload_post = is_uploads and request.method == "POST" and request.headers.get(
        "content-type", "").startswith("multipart/form-data")
    if upload_post:
        return await _receive_uploads(request)
    if source_id:
        existing = cfg.source(source_id)
        if existing is None and is_uploads:  # deleted, or nothing uploaded yet
            return render(request, "source.html", uploads_only=True, src=Source(
                id=uploads.SOURCE_ID, name=i18n.t(language(request), "uploads_title")),
                is_new=False, fields=[], **await run_in_threadpool(
                    _uploads_context, request, rejected),
                status_code=422 if rejected else 200)
        if existing is None:
            raise HTTPException(404)
        src = existing
    else:
        kind = request.query_params.get("type", "local")
        if kind not in config_mod.SOURCE_TYPES:
            raise HTTPException(404)
        src = Source(type=kind)
        if kind in config_mod.DOWNLOAD_TYPES:
            src.interval_min = 360  # the whole folder is downloaded every time
        elif kind in config_mod.WEBCAM_TYPES:
            src.interval_min = 1440  # the list of cameras changes rarely (ADR 0081)
    names = forms.SOURCE_FIELDS[src.type]
    errors: dict[str, str] = {}
    hours = src.type in config_mod.WEBCAM_TYPES  # the list interval in hours, not minutes
    if request.method == "POST" and not upload_post:
        form = await request.form()
        updated, errors = forms.parse(
            form, Source, [n for n in names if not (hours and n == "interval_min")], src)
        if hours and "interval_h" in form:
            value = str(form.get("interval_h", "")).strip()
            if value.isdigit() and 1 <= int(value) <= WEBCAM_MAX_H:
                updated.interval_min = int(value) * 60
            else:
                errors["interval_h"] = "out_of_range"
        if not updated.name:
            errors["name"] = "required"
        if not errors:
            others = {s.id for s in cfg.sources if s.id != src.id}
            if not source_id:
                updated.id = slugify(updated.name, others)
            try:
                config_mod.validate_source(updated, others)
            except config_mod.ConfigError as exc:
                field = "interval_h" if hours and exc.field == "interval_min" else exc.field
                errors[field] = exc.message
        if not errors:
            password = str(form.get("password", ""))
            new_sources = [updated if s.id == src.id else s for s in cfg.sources]
            new_cfg = replace(cfg, sources=new_sources)
            if not source_id:
                new_cfg = replace(cfg, sources=[*new_sources, updated])
            save_password = partial(c.credentials.set_source_password, updated.id, password)
            await run_in_threadpool(c.save_config, new_cfg, True, base=cfg,
                                    after_write=save_password if password else None)
            moved = source_id and any(getattr(src, f) != getattr(updated, f)
                                      for f in LOCATION_FIELDS)
            if moved and updated.on_demand:  # another address: another picture
                await run_in_threadpool(c.indexer.forget_source, updated.id)
                c.sync.request_rescan()
            elif moved:
                c.sync.reset(updated.id)  # another server or folder: start a fresh copy
            # sync at once only when the pictures come from somewhere else now or the
            # password changed; another name or interval waits for the schedule or
            # "Sync now". A new source is due at once anyway (never synced).
            if updated.synced and updated.enabled and (moved or password):
                if not moved and c.sync.current == updated.id:
                    c.sync.cancel()  # restarts with the new password (reset cancels itself)
                c.sync.request(updated.id)
            return redirect(f"/settings/sources/{updated.id}?msg=saved")
        src = updated
    fields_ = forms.section_fields(src, names)
    if hours:
        fields_ = [forms.Field("interval_h", "number", max(1, round(src.interval_min / 60)),
                               minimum=1, maximum=WEBCAM_MAX_H, unit="h")
                   if f.name == "interval_min" else f for f in fields_]
    for f in fields_:
        f.error = errors.get(f.name, "")
    has_password = src.id in c.credentials.load().source_passwords if src.id else False
    runs = c.sync.runs(src.id) if source_id else []
    test, test_picture = None, None
    if request.query_params.get("tested") == "1":
        stored = request.session.pop("source_test", None)
        if isinstance(stored, dict) and stored.get("id") == source_id \
                and isinstance(stored.get("result"), list) and len(stored["result"]) == 2:
            test = (bool(stored["result"][0]), str(stored["result"][1]))
            if src.type == "image_url" and test[0]:  # the picture it loaded
                width, _, height = test[1].partition("x")
                test_picture = {"width": width, "height": height,
                                "at": int(time.time())} \
                    if _test_preview(c, src.id).is_file() else None
    return render(request, "source.html", src=src, fields=fields_, is_new=not source_id,
                  drives=cache.drives(),
                  saved=request.query_params.get("msg") == "saved", has_password=has_password,
                  cleared=request.query_params.get("cleared") == "1", test=test,
                  test_picture=test_picture,
                  cached=_source_cache(c, src) if source_id else None, runs=runs,
                  host_keys=hostkeys.fingerprints(src, c.paths.rclone_config)
                  if source_id else [],
                  log=c.sync.log_text(src.id) if source_id else "",
                  syncing=bool(source_id) and c.sync.active(src),
                  **(await run_in_threadpool(_uploads_context, request, rejected)
                     if is_uploads else {}),
                  status_code=422 if errors or rejected else 200)


def _source_cache(c: Any, src: Any) -> dict[str, int] | None:
    """Pictures of a remote folder in the cache and in its last listing."""
    if not cache.is_cached_source(src) or src.live:  # live: kept in memory (ADR 0082)
        return None
    count, used = cache.usage_by_source(c.conn).get(src.id, (0, 0))
    listed = c.conn.execute("SELECT COUNT(*) FROM images WHERE source_id = ?",
                            (src.id,)).fetchone()[0]
    return {"count": count, "used": used, "listed": int(listed)}


async def source_action(request: Request) -> Response:
    require(request, "admin")
    c = core(request)
    cfg = c.config()
    src = cfg.source(request.path_params["source_id"])
    if src is None:
        raise HTTPException(404)
    action = request.path_params["action"]
    if action == "sync":
        if not src.enabled:
            raise HTTPException(409, "picture source is off")
        if src.synced:
            c.sync.request(src.id)
        else:
            c.sync.request_rescan()
        return redirect(f"/settings/sources/{src.id}")
    if action == "host_key":  # trust the server again after its key changed (ADR 0084)
        if src.type != "sftp":
            raise HTTPException(404)
        await run_in_threadpool(hostkeys.forget, src, c.paths.rclone_config)
        action = "test"  # reads and stores the new key
        if src.enabled:
            c.sync.request(src.id)
    if action == "test":
        if src.type in config_mod.GALLERY_TYPES:
            from pishow.sources import gallery

            result = await run_in_threadpool(gallery.test, src, c.paths)
        elif src.type in config_mod.WEBCAM_TYPES:
            from pishow.sources import webcams

            result = await run_in_threadpool(webcams.test, src, c.paths)
        elif not src.remote:
            folder = Path(src.path)
            if not folder.is_dir():
                result = (False, i18n.t(language(request), "folder_missing"))
            elif not os.access(folder, os.R_OK | os.X_OK):
                result = (False, i18n.t(language(request), "folder_unreadable"))
            else:
                result = (True, "")
        elif src.type == "image_url":  # load the picture and show it (test_preview)
            preview = _test_preview(c, src.id)
            preview.unlink(missing_ok=True)
            result = await run_in_threadpool(
                partial(rclone.run_test, src, c.paths.rclone_config, preview=preview,
                        max_file=cfg.system.max_file_mb * 1024**2))
        else:
            await run_in_threadpool(c.sync.write_rclone_config)
            result = await run_in_threadpool(rclone.run_test, src, c.paths.rclone_config)
        request.session["source_test"] = {"id": src.id,
                                          "result": [bool(result[0]), str(result[1])]}
        return redirect(f"/settings/sources/{src.id}?tested=1")
    if action == "delete":
        if src.id == uploads.SOURCE_ID:  # it holds the uploads and the Telegram photos
            raise HTTPException(409, "the uploads source cannot be deleted")
        await run_in_threadpool(
            c.save_config, replace(cfg, sources=[s for s in cfg.sources if s.id != src.id]), True,
            base=cfg, after_write=partial(c.credentials.set_source_password, src.id, None))
        _test_preview(c, src.id).unlink(missing_ok=True)
        return redirect("/settings/sources?msg=source_deleted")
    if action == "clear_cache" and cache.is_cached_source(src):
        await run_in_threadpool(cache.clear, c.conn, src.id)
        await run_in_threadpool(_remove_cache_strays, c, src.id)
        return redirect(f"/settings/sources/{src.id}?cleared=1")
    raise HTTPException(404)


def _test_preview(c: Any, source_id: str) -> Path:
    """The small copy of the picture that the last connection test of a picture address
    loaded; one file per source, replaced by the next test."""
    return c.paths.data_dir / "tests" / f"{source_id}.jpg"


async def source_test_picture(request: Request) -> Response:
    require(request, "admin")
    c = core(request)
    src = c.config().source(request.path_params["source_id"])
    path = _test_preview(c, src.id) if src is not None else None
    if path is None or not path.is_file():
        raise HTTPException(404)
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


def _screen_shape(cfg: Any, display: dict[str, Any]) -> tuple[int, int]:
    """Width and height of the visible screen (turned, without the covered edges): the
    shape of the picture in the live view, the same before and after a picture loads."""
    screen = display.get("screen") or {}
    w, h = screen.get("width") or 0, screen.get("height") or 0
    if not (isinstance(w, int) and isinstance(h, int) and w > 0 and h > 0):
        w, h = 1920, 1080  # the display does not answer: the most common screen
    if cfg.display.rotation in (90, 270):
        w, h = h, w
    top, right, bottom, left = cfg.display.edges()
    return (max(1, round(w * (100 - left - right) / 100)),
            max(1, round(h * (100 - top - bottom) / 100)))


UPDATE_FIELDS = ["update_check", "auto_update", "update_from", "update_until"]
NOTIFY_FIELDS = ["telegram", "chat_ids"]
TELEGRAM_TOKEN = re.compile(r"^\d{5,20}:[A-Za-z0-9_-]{30,60}$")  # as @BotFather gives it
# the card "Storage": the cache and the largest file the frame loads from any source
CACHE_FIELDS = ["cache", "cache_scale", "cache_jpeg_quality", "cache_gb", "max_file_mb"]
WRITE_WARN_PER_DAY = 2 * 1024**3  # more written to the SD card a day: "high" (ADR 0069)
WRITE_MEASURE_S = 6 * 3600  # figures of at least this long before the frame judges


def _cache_info(c: Any) -> dict[str, Any]:
    count, used = cache.usage(c.conn)
    cfg = c.config()
    current = cfg.system.cache_dir
    choices = cache.drives()
    if current and current not in choices:
        choices.append(current)
    auto = replace(cfg, system=replace(cfg.system, cache=True, cache_gb=0))
    by_source = cache.usage_by_source(c.conn)
    return {"count": count, "used": used,
            "sources": [(s.name, *by_source[s.id])
                        for s in config_mod.sorted_sources(cfg.sources) if s.id in by_source],
            "limit": cache.limit_bytes(cfg, c.paths, c.conn),
            "auto_limit": cache.limit_bytes(auto, c.paths, c.conn),
            "remote": any(cache.is_cached_source(s) for s in cfg.sources),
            "dir": current, "drives": choices,
            "problem": cache.drive_problem(cfg, c.paths)}


def _remove_cache_strays(c: Any, only: str | None = None) -> None:
    """After emptying: remove what an earlier cache place left on the drive or the card."""
    place = cache.root(c.config(), c.paths)
    for base in {c.paths.library, place}:
        for src in c.config().sources:
            if cache.is_cached_source(src) and only in (None, src.id):
                cache.remove_strays(c.conn, base / src.id)


# ---------------------------------------------------------------- forms of Settings › System
@dataclass
class SystemPost:
    """What a form of Settings › System gives back to the page."""
    cfg: Any  # the configuration the form was built against (``base`` of save_config)
    message: str = ""
    errors: dict[str, str] = dc_field(default_factory=dict)
    notify_error: str = ""
    usb_error: str = ""
    # after a 422 the forms show the values that were sent, not the saved ones
    shown_companion: Any = None
    shown_system: Any = None
    shown_notify: Any = None


async def _save_system_part(c: Any, post: SystemPost, **parts: Any) -> None:
    await run_in_threadpool(c.save_config, replace(post.cfg, **parts), base=post.cfg)
    post.message = "saved"


async def _sys_access(request: Request, c: Any, form: Any, post: SystemPost) -> None:
    companion, post.errors = forms.parse(form, config_mod.Companion, ["public"],
                                         post.cfg.companion)
    post.shown_companion = companion
    if not post.errors:
        await _save_system_part(c, post, companion=companion)


async def _sys_cache(request: Request, c: Any, form: Any, post: SystemPost) -> None:
    system_cfg, post.errors = forms.parse(form, config_mod.System, CACHE_FIELDS,
                                          post.cfg.system)
    if form.get("cache_size") == "auto":
        system_cfg = replace(system_cfg, cache_gb=0)
    folder = str(form.get("cache_dir", "")).strip()
    if folder and not folder.startswith("/"):
        post.errors["cache_dir"] = "absolute_path"
    elif not post.errors:
        system_cfg = replace(system_cfg, cache_dir=folder)
    post.shown_system = system_cfg
    if not post.errors:
        await _save_system_part(c, post, system=system_cfg)


async def _sys_password(request: Request, c: Any, form: Any,
                        post: SystemPost) -> Response | None:
    creds = c.credentials.load()
    current = str(form.get("current", ""))
    pw, pw2 = str(form.get("password", "")), str(form.get("password2", ""))
    async with c.password_work:
        valid = await run_in_threadpool(verify_password, current, creds.admin_password)
    if not valid:
        post.errors["current"] = "login_failed"
    elif len(pw) < 8:
        post.errors["password"] = "password_short"
    elif pw != pw2:
        post.errors["password2"] = "password_mismatch"
    else:
        async with c.password_work:
            password_hash = await run_in_threadpool(hash_password, pw)
        changed = c.credentials.change_password(password_hash, creds)
        if changed is None:
            return redirect("/login")
        request.session["admin"] = changed.admin_session
        logbook.record(c.conn, "password_changed", "info")
        post.message = "password_changed"
    return None


async def _sys_certificate(request: Request, c: Any, form: Any, post: SystemPost) -> None:
    cert_file, key_file = form.get("cert"), form.get("key")
    cert_data = await cert_file.read(tls.MAX_PEM + 1) if hasattr(cert_file, "read") else b""
    key_data = await key_file.read(tls.MAX_PEM + 1) if hasattr(key_file, "read") else b""
    error = await run_in_threadpool(tls.install_custom, c.paths, cert_data, key_data)
    if error:
        post.errors["cert"] = error
    else:
        _reload_tls(request)
        post.message = "cert_installed"


async def _sys_certificate_reset(request: Request, c: Any, form: Any,
                                 post: SystemPost) -> None:
    await run_in_threadpool(tls.remove_custom, c.paths)
    _reload_tls(request)
    post.message = "cert_reset"


async def _sys_clear_cache(request: Request, c: Any, form: Any, post: SystemPost) -> None:
    await run_in_threadpool(cache.clear, c.conn)
    await run_in_threadpool(_remove_cache_strays, c)
    post.message = "cache_cleared"


async def _sys_notify(request: Request, c: Any, form: Any, post: SystemPost) -> None:
    test = form.get("form") == "notify_test"
    notify_cfg, post.errors = forms.parse(form, config_mod.Notify, NOTIFY_FIELDS,
                                          post.cfg.notify)
    post.shown_notify = notify_cfg
    token = str(form.get("telegram_token", "")).strip()
    if token and not TELEGRAM_TOKEN.match(token):
        post.errors["telegram_token"] = "invalid"
    if not post.errors and test and not notify_cfg.chat_ids:
        saved_token = token or c.credentials.load().telegram_token
        if saved_token:  # the chats that wrote to the bot: no ID to look up
            try:
                found = await run_in_threadpool(notify.find_chats, saved_token)
            except RuntimeError as exc:
                found, post.notify_error = [], str(exc)
            notify_cfg = replace(notify_cfg, chat_ids=", ".join(found))
    if post.errors:
        return
    store_token = partial(c.credentials.update, telegram_token=token) if token else None
    await run_in_threadpool(c.save_config, replace(post.cfg, notify=notify_cfg),
                            base=post.cfg, after_write=store_token)
    post.message = "saved"
    if test and not post.notify_error:
        post.notify_error = await run_in_threadpool(c.notifier.test)
        if post.notify_error == "missing":
            post.notify_error = i18n.t(language(request), "notify_missing")
        post.message = "" if post.notify_error else "notify_test_sent"


async def _sys_usb_format(request: Request, c: Any, form: Any, post: SystemPost) -> None:
    name = str(form.get("disk", ""))
    if form.get("erase") != "on":
        post.usb_error = "not_confirmed"
    elif not any(d.name == name for d in await run_in_threadpool(usb.drives)):
        post.usb_error = "invalid"
    else:
        post.usb_error = await run_in_threadpool(usb.format_drive, name) or ""
    if not post.usb_error:  # from now on the cache lives there
        usb.ejected_flag(c.paths.data_dir).unlink(missing_ok=True)
        base = c.config()  # formatting has already happened; keep intervening edits
        cfg = replace(base, system=replace(base.system, cache=True,
                                          cache_dir=str(usb.MOUNT_POINT)))
        await run_in_threadpool(c.save_config, cfg, base=base)
        post.message = "usb_formatted"


async def _sys_usb_eject(request: Request, c: Any, form: Any, post: SystemPost) -> None:
    post.usb_error = await run_in_threadpool(usb.eject) or ""
    if not post.usb_error:  # the frame leaves it alone until it is pulled out
        usb.ejected_flag(c.paths.data_dir).touch()
        post.message = "usb_ejected"


async def _sys_usb_mount(request: Request, c: Any, form: Any, post: SystemPost) -> None:
    usb.ejected_flag(c.paths.data_dir).unlink(missing_ok=True)
    post.usb_error = await run_in_threadpool(usb.mount) or ""
    if not post.usb_error:
        post.message = "usb_mounted"


async def _sys_language(request: Request, c: Any, form: Any, post: SystemPost) -> None:
    chosen = str(form.get("language", ""))
    if chosen in config_mod.LANGUAGES:
        await _save_system_part(c, post, system=replace(post.cfg.system, language=chosen))


async def _sys_name(request: Request, c: Any, form: Any, post: SystemPost) -> None:
    system_cfg, post.errors = forms.parse(form, config_mod.System, ["name"], post.cfg.system)
    post.shown_system = system_cfg
    if not post.errors:
        await _save_system_part(c, post, system=system_cfg)


async def _sys_updates(request: Request, c: Any, form: Any, post: SystemPost) -> None:
    system_cfg, post.errors = forms.parse(form, config_mod.System, UPDATE_FIELDS,
                                          post.cfg.system)
    post.shown_system = system_cfg
    if post.errors:
        return
    await _save_system_part(c, post, system=system_cfg)
    # the security updates: a switch in this form, their state lives in apt
    if form.get("auto_updates_shown"):
        on = form.get("auto_updates") == "on"
        state = await run_in_threadpool(system.auto_updates)
        if state["available"] and on != state["enabled"]:
            ok = await run_in_threadpool(system.set_auto_updates, on)
            post.message = ("auto_updates_on" if on else "auto_updates_off") if ok \
                else "auto_updates_failed"


async def _sys_self_update(request: Request, c: Any, form: Any, post: SystemPost) -> None:
    outcome = await run_in_threadpool(c.updater.install_now)
    post.message = "self_update_" + ("failed" if outcome == "unavailable" else outcome)


async def _sys_check_update(request: Request, c: Any, form: Any, post: SystemPost) -> None:
    await run_in_threadpool(updatecheck.check_now, VERSION)
    post.message = "update_checked"
    if await run_in_threadpool(c.updater.due, datetime.now()) is not None:
        # in the time window: the page starts the 10 s countdown; the update
        # starts only when the countdown ends without "Cancel update"
        post.message = "self_update_due"


async def _sys_power(request: Request, c: Any, form: Any, post: SystemPost) -> None:
    what = str(form.get("form"))
    ok = await run_in_threadpool(system.power, what)
    post.message = f"{what}_started" if ok else "power_failed"


async def _sys_token(request: Request, c: Any, form: Any, post: SystemPost) -> None:
    await run_in_threadpool(c.credentials.update, api_token=new_token())
    logbook.record(c.conn, "token_renewed", "info")
    post.message = "token_renewed"


async def _sys_factory_reset(request: Request, c: Any, form: Any, post: SystemPost) -> None:
    if not _backup_ready(request):  # only after a settings backup (ADR 0074)
        post.message = "factory_reset_failed"
        return
    await run_in_threadpool(factory.request, c.paths)
    c.sync.cancel()
    threading.Thread(target=_factory_restart, name="factory-reset", daemon=True).start()
    post.message = "factory_reset_started"


HTTPS_FORMS = {"certificate", "certificate_reset"}  # only when the server has HTTPS
SystemForm = Callable[[Request, Any, Any, SystemPost], Awaitable[Response | None]]
# the value of the hidden field "form" -> its handler
SYSTEM_FORMS: dict[str, SystemForm] = {
    "access": _sys_access, "cache": _sys_cache, "password": _sys_password,
    "certificate": _sys_certificate, "certificate_reset": _sys_certificate_reset,
    "clear_cache": _sys_clear_cache, "notify": _sys_notify, "notify_test": _sys_notify,
    "usb_format": _sys_usb_format, "usb_eject": _sys_usb_eject, "usb_mount": _sys_usb_mount,
    "language": _sys_language, "name": _sys_name, "updates": _sys_updates,
    "self_update": _sys_self_update, "check_update": _sys_check_update,
    "poweroff": _sys_power, "reboot": _sys_power, "token": _sys_token,
    "factory_reset": _sys_factory_reset,
}


async def system_page(request: Request) -> Response:
    if (r := need(request, "admin")) is not None:
        return r
    c = core(request)
    cfg = c.config()
    message, errors, notify_error, usb_error = "", {}, "", ""
    message_at = ""  # the card that shows the message: the page comes back to it
    backup_error = ""
    if request.method == "GET":  # the result of an action, after its redirect
        message = request.query_params.get("msg", "")
        message = message if message in SYSTEM_MESSAGES else ""
        message_at = request.query_params.get("at", "")
        message_at = message_at if message_at in MESSAGE_AT.values() else ""
        backup_error = request.query_params.get("backup_error", "")
        backup_error = backup_error if backup_error in BACKUP_ERRORS else ""
    # what the forms show: after a 422 the values that were sent, not the saved ones
    shown_companion, shown_system, shown_notify = cfg.companion, cfg.system, cfg.notify
    if request.method == "POST":
        form = await request.form()
        what = str(form.get("form"))
        message_at = MESSAGE_AT.get(what, "")
        post = SystemPost(cfg)
        handler = SYSTEM_FORMS.get(what)
        if what in HTTPS_FORMS and not request.app.state.https_port:
            handler = None
        if handler is not None and (answer := await handler(request, c, form, post)):
            return answer
        message, errors = post.message, post.errors
        notify_error, usb_error = post.notify_error, post.usb_error
        shown_companion = post.shown_companion or shown_companion
        shown_system = post.shown_system or shown_system
        shown_notify = post.shown_notify or shown_notify
        if not errors and not usb_error and not notify_error and message in SYSTEM_MESSAGES:
            # a reload or Back must not send the action again (reboot, token, format …)
            at = f"&at={message_at}#{message_at}" if message_at else ""
            return redirect(f"/settings/system?msg={message}{at}")
    fields_ = forms.section_fields(shown_companion, ["public"])
    cache_fields = forms.section_fields(shown_system, CACHE_FIELDS)
    update_fields = forms.section_fields(shown_system, UPDATE_FIELDS)
    name_fields = forms.section_fields(shown_system, ["name"])
    notify_fields = forms.section_fields(shown_notify, NOTIFY_FIELDS)
    for f in fields_ + update_fields + cache_fields + name_fields + notify_fields:
        f.error = errors.get(f.name, "")
    span = request.query_params.get("range", "24h")
    span = span if span in stats.RANGES else "24h"
    # independent probes (subprocesses, IPC, their own database connection) run side by
    # side: one after the other they made the page take seconds on a small Pi
    has_usb = usb.available()
    info, perf, display, auto_updates, self_update, drives, due, day = await asyncio.gather(
        run_in_threadpool(system.info, c.paths.data_dir),
        run_in_threadpool(_perf, c, span, language(request)),
        run_in_threadpool(c.display, "status"),
        run_in_threadpool(system.auto_updates),
        run_in_threadpool(selfupdate.state),
        run_in_threadpool(usb.drives) if has_usb else _nothing([]),
        run_in_threadpool(c.updater.due, datetime.now()),
        run_in_threadpool(_written_day, c))
    cache_info = _cache_info(c)
    if day is None and info.get("disk_written") is not None and (
            info.get("uptime_s") or 0) >= WRITE_MEASURE_S:  # no figures yet: since the start
        day = info["disk_written"] * 86400 / info["uptime_s"]
    lang = language(request)
    events = [{**e, **dict(zip(("text", "detail"), _event_text(lang, e), strict=True)),
               "icon": EVENT_ICONS.get(e["kind"], "info")} for e in logbook.recent(c.conn)]
    return render(request, "system.html", fields=fields_, message=message, errors=errors,
                  log_days=logbook.EVENT_DAYS,
                  system_language=cfg.system.language, system_name=cfg.system.name,
                  info=info, display=display, cache_info=cache_info, cache_fields=cache_fields,
                  perf=perf, span=span, message_at=message_at, usage=_usage(info, cache_info, perf),
                  auto_updates=auto_updates, self_update=self_update,
                  update_fields=update_fields, name_fields=name_fields,
                  notify_fields=notify_fields, notify_error=notify_error,
                  usb={"available": has_usb, "drives": drives},
                  usb_error=usb_error, usb_mount=str(usb.MOUNT_POINT),
                  telegram_token_set=bool(c.credentials.load().telegram_token),
                  disk_low=system.disk_low(info.get("disk")),
                  update_available=updatecheck.available(VERSION),
                  update_due=not self_update["running"] and due is not None,
                  update_command=updatecheck.UPDATE_COMMAND,
                  tls_info=tls.info(c.paths) if request.app.state.https_port else {},
                  backup_error=backup_error, events=events,
                  sd_wear={"day": day, "limit": WRITE_WARN_PER_DAY,
                           "state": "measuring" if day is None else (
                               "high" if day > WRITE_WARN_PER_DAY else "ok")},
                  backup_ready=_backup_ready(request), **_api_context(request, cfg),
                  status_code=422 if errors else 200)


def _written_day(c: Any) -> float | None:
    """Bytes written to the SD card in a day, without the cache filling (ADR 0077)."""
    on_card = cache.root(c.config(), c.paths) == c.paths.library
    conn = db.connect(c.paths.database)
    try:
        return stats.written_day(conn, time.time(), on_card, WRITE_MEASURE_S)
    finally:
        conn.close()


def _backup_ready(request: Request) -> bool:
    """A settings backup was downloaded in this session within the last hour."""
    at = request.session.get("backup_at")
    return isinstance(at, int) and 0 <= time.time() - at < factory.BACKUP_VALID_S


def _factory_restart() -> None:
    """After the answer reached the browser: forget the WLANs and restart the Pi; the
    reset itself runs at the next start (ADR 0074)."""
    time.sleep(3)
    try:
        st = wifi.state()
        if st.available:
            for name in st.saved:
                wifi.forget(name)
            if not st.fallback:
                wifi.set_fallback(True)
    except Exception:  # the reset of the frame matters more than the WLAN
        log.exception("factory reset: WLAN")
    if not system.power("reboot"):
        log.error("factory reset: restart failed; it happens at the next start")



BACKUP_ERRORS = {"no_file", "too_large", "invalid_file", "unsupported_version", "invalid_config",
                 "password_required", "wrong_password", "password_short", "password_mismatch"}


def _backup_response(data: bytes, encrypted: bool) -> Response:
    day = datetime.now().strftime("%Y-%m-%d")
    name = f"pishow-settings-{day}{'-with-secrets' if encrypted else ''}.json"
    return Response(data, media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="{name}"',
                             "Cache-Control": "no-store"})


def _restore_backup(c: Any, cfg: Any, secrets: dict[str, Any] | None) -> str:
    """Apply a loaded backup: credentials (if included), config, then resync sources."""
    session = ""
    if secrets is not None:
        known = {s.id for s in cfg.sources}
        creds = c.credentials.update(
            admin_password=secrets["admin_password"], api_token=secrets["api_token"],
            telegram_token=secrets["telegram_token"],
            source_passwords={k: v for k, v in secrets["source_passwords"].items()
                              if k in known},
            query_secrets={k: v for k, v in secrets["query_secrets"].items()
                           if cfg.query(k) is not None})
        c.credentials.ensure()
        session = creds.admin_session
    old_sources = {s.id: s for s in c.config().sources}
    c.save_config(cfg, sources_changed=True)
    for src in cfg.sources:
        prev = old_sources.get(src.id)
        moved = prev is None or any(getattr(prev, field) != getattr(src, field)
                                    for field in LOCATION_FIELDS)
        if moved and src.on_demand:  # another address: another picture (ADR 0033)
            c.indexer.forget_source(src.id)
        elif moved and src.synced:
            c.sync.reset(src.id)
        if src.synced and src.enabled:
            c.sync.request(src.id)
    return session


async def system_backup(request: Request) -> Response:
    """Settings › System: download a settings backup or restore one (ADR 0037)."""
    if (r := need(request, "admin")) is not None:
        return r
    c = core(request)
    form = await request.form()
    action = str(form.get("action", ""))
    if action == "export_plain":
        request.session["backup_at"] = int(time.time())  # allows the factory reset
        return _backup_response(backup.export(c.config()), False)
    if action == "export_secrets":
        password, password2 = str(form.get("password", "")), str(form.get("password2", ""))
        error = "password_short" if len(password) < 8 else (
            "password_mismatch" if password != password2 else "")
        if error:
            return redirect(f"/settings/system?backup_error={error}&at=backup#backup")
        data = backup.export(c.config(), c.credentials.load(), password)
        request.session["backup_at"] = int(time.time())  # allows the factory reset
        return _backup_response(data, True)
    if action != "restore":
        raise HTTPException(400)
    upload = form.get("file")
    if not hasattr(upload, "read"):
        return redirect("/settings/system?backup_error=no_file&at=backup#backup")
    data = await upload.read(backup.MAX_BYTES + 1)
    error = "too_large" if len(data) > backup.MAX_BYTES else ""
    if not error:
        try:
            cfg, secrets = backup.load(data, str(form.get("password", "")))
        except backup.BackupError as exc:
            error = exc.code
        else:
            session = await run_in_threadpool(_restore_backup, c, cfg, secrets)
            if session and request.session.get("admin"):
                request.session["admin"] = session
            logbook.record(c.conn, "backup_restored", "info")
            return redirect("/settings/system?msg=backup_restored&at=backup#backup")
    return redirect(f"/settings/system?backup_error={error}&at=backup#backup")


async def _nothing(value: Any) -> Any:
    return value


# results of the forms of Settings › System, shown after the redirect (?msg=)
SYSTEM_MESSAGES = {
    "saved", "password_changed", "cert_installed", "cert_reset", "cache_cleared",
    "notify_test_sent", "usb_formatted", "usb_ejected", "usb_mounted",
    "self_update_started", "self_update_running", "self_update_failed", "self_update_none",
    "self_update_disk_full",
    "update_checked", "self_update_due", "poweroff_started", "reboot_started",
    "power_failed", "auto_updates_on", "auto_updates_off", "auto_updates_failed",
    "backup_restored", "token_renewed", "factory_reset_started", "factory_reset_failed"}
# form of Settings › System -> the card (id) it belongs to; its forms post to that anchor
MESSAGE_AT = {"language": "appearance", "name": "appearance", "check_update": "update",
              "self_update": "update", "updates": "update",
              "cache": "cache", "clear_cache": "cache",
              "notify": "notify", "notify_test": "notify", "usb_format": "usb",
              "usb_eject": "usb", "usb_mount": "usb", "backup": "backup",
              "access": "security", "password": "security", "certificate": "certificate",
              "certificate_reset": "certificate", "token": "api", "poweroff": "power",
              "reboot": "power", "factory_reset": "power"}
TEMP_LIMIT_C = 85  # the Pi slows down at 80–85 °C


def _usage(info: dict[str, Any], cache_info: dict[str, Any],
           perf: dict[str, Any]) -> list[tuple[str, dict[str, Any], str, bool]]:
    """The usage bars of the status card: (label key, bar, value text key args, high)."""
    out: list[tuple[str, dict[str, Any], str, bool]] = []
    disk, mem = info.get("disk") or {}, info.get("memory") or {}
    if bar := charts.usage(disk.get("used"), disk.get("total")):
        out.append(("disk", bar, "", bar["share"] >= 0.9 or system.disk_low(disk)))
    if mem and (bar := charts.usage(mem["MemTotal"] - mem["MemAvailable"], mem["MemTotal"])):
        out.append(("memory", bar, "", bar["share"] >= 0.9))
    if cache_info.get("limit") and (bar := charts.usage(cache_info.get("used"),
                                                        cache_info["limit"])):
        out.append(("cache_title", bar, "", False))
    if perf.get("cpu_now") is not None and (bar := charts.usage(perf["cpu_now"], 100)):
        out.append(("cpu_use", bar, "", bar["share"] >= 0.9))
    if info.get("cpu_temp_c") is not None and (bar := charts.usage(info["cpu_temp_c"],
                                                                    TEMP_LIMIT_C)):
        out.append(("cpu_temp", bar, "", info["cpu_temp_c"] >= 75))
    return out


def _perf(c: Any, span: str, lang: str) -> dict[str, Any]:
    """The performance charts of Settings › System (ADR 0028)."""
    conn = db.connect(c.paths.database)
    try:
        data = stats.summary(conn, span)
        last = conn.execute("SELECT cpu_pct FROM stats ORDER BY ts DESC LIMIT 1").fetchone()
    finally:
        conn.close()
    t = partial(i18n.t, lang)
    start, end, step, bucket = data["start"], data["end"], data["step"], data["bucket"]
    when, slot = charts.when_label(span), charts.day_label(span)

    def pct(v: float) -> str:
        return f"{i18n.number(lang, v, 0)} %"

    def secs(v: float) -> str:
        return f"{i18n.number(lang, v, 1)} s"

    def secs_tick(v: float) -> str:  # short loads: up to 3 decimals, else all read 0.0 s
        if v >= 1 or not v:
            return f"{i18n.number(lang, v, 1)} s"
        return f"{i18n.number(lang, v, 3).rstrip('0')} s"

    written = [(b, v) for b, v in data["written"] if v is not None]
    div, unit, top = charts.bytes_axis(max((v for _, v in written), default=0))

    def size(v: float) -> str:  # a bar in the unit of the axis, as MB or GB
        return i18n.size(lang, int(v * div))

    def tick(v: float) -> str:  # one unit on the whole axis, at most 1 decimal
        return f"{i18n.number(lang, v, 0 if v == int(v) else 1)} {unit}"

    total = data["total"]
    loads = [(b, avg, t("perf_loads_tip", n=n, max=secs(mx), scale=secs(sc or 0)))
             for b, n, avg, mx, sc, _failed in data["loads"]]
    out = {
        "loads": charts.bars(t("perf_load_time"), "s", loads, start, end, bucket, span, secs,
                             slot, tick=secs_tick),
        "written": charts.bars(t("perf_written"), unit,
                               [(b, v / div, "") for b, v in written],
                               start, end, bucket, span, size, slot, top=top, tick=tick),
        "cpu": charts.line(t("cpu_use"), "%", data["cpu"], start, end, step, span, pct, when,
                           top=100),
        "mem": charts.line(t("memory"), "%", data["mem"], start, end, step, span, pct, when,
                           top=100),
    }
    # the average of every chart as "Ø value" (the written bytes per hour or day of the bars)
    if total["load_avg"] is not None:
        out["loads"].summary = t("perf_average", value=secs(total["load_avg"]))
    if total["written_avg"] is not None:
        per = "perf_average_hour" if bucket <= 3600 else "perf_average_day"
        out["written"].summary = " · ".join((
            t(per, value=i18n.size(lang, int(total["written_avg"]))),
            t("perf_total", value=i18n.size(lang, int(total["written"] or 0)))))
    for key, avg in (("cpu", "cpu_avg"), ("mem", "mem_avg")):
        if total[avg] is not None:
            out[key].summary = t("perf_average", value=pct(total[avg]))
    return {"charts": [out[k] for k in ("loads", "written", "cpu", "mem")],
            "empty": not total["samples"] and not total["loads"],
            "cpu_now": last[0] if last else None}


def _reload_tls(request: Request) -> None:
    reload = request.app.state.reload_tls
    if reload is not None:
        try:
            reload()
        except Exception:  # the old certificate stays until the next start
            log.exception("tls reload")


async def wifi_page(request: Request) -> Response:
    if (r := need(request, "admin")) is not None:
        return r
    lang = language(request)
    ok, message, entered = True, "", {"ssid": "", "ssid_other": ""}
    if request.method == "GET" and request.query_params.get("msg") in WIFI_MESSAGES:
        message = i18n.t(lang, WIFI_MESSAGES[request.query_params["msg"]],
                         ssid=request.query_params.get("ssid", "")[:32])
    if request.method == "POST":
        form = await request.form()
        kind = str(form.get("form", ""))
        entered = {"ssid": str(form.get("ssid", "")), "ssid_other": str(form.get("ssid_other", ""))}
        done = ""
        if kind == "scan":
            ok, message = await run_in_threadpool(wifi.scan)
            if ok:
                done = "wifi_scanned"
                entered = {"ssid": "", "ssid_other": ""}
        elif kind in ("connect", "add"):
            selected = str(form.get("ssid", ""))
            ssid = selected or str(form.get("ssid_other", "")).strip()
            how = wifi.connect if kind == "connect" else wifi.add
            hidden = not selected and form.get("hidden") == "on"
            if not ssid:
                ok, message = False, i18n.t(lang, "wifi_name_invalid")
            else:
                ok, message = await run_in_threadpool(
                    how, ssid, str(form.get("password", "")), hidden)
            if ok:
                done = "wifi_connecting" if kind == "connect" else "wifi_added"
            elif message.startswith("already"):
                message = i18n.t(lang, "wifi_full", n=wifi.MAX_NETWORKS)
            elif message == "invalid network name":
                message = i18n.t(lang, "wifi_name_invalid")
            elif message.startswith("invalid password:"):
                message = i18n.t(lang, "wifi_password_invalid")
        elif kind == "up":
            st = await run_in_threadpool(wifi.state)
            ok, message = await run_in_threadpool(
                wifi.order, wifi.move_up(st.saved, str(form.get("name", ""))))
            done = "order_saved" if ok else ""
        elif kind == "forget":
            ok, message = await run_in_threadpool(wifi.forget, str(form.get("name", "")))
            done = "wifi_forgotten" if ok else ""
        elif kind == "fallback":
            ok, message = await run_in_threadpool(wifi.set_fallback, form.get("fallback") == "on")
            done = "saved" if ok else ""
        if done:  # a reload or Back must not send it again
            ssid = entered["ssid"] or entered["ssid_other"].strip()
            return redirect(f"/settings/wifi?msg={done}&ssid={quote(ssid)}")
    st = await run_in_threadpool(wifi.state)
    return render(request, "wifi.html", st=st, ok=ok, message=message, entered=entered,
                  max_networks=wifi.MAX_NETWORKS,
                  status_code=200 if ok else 422)


# ?msg= of the WLAN page -> its text
WIFI_MESSAGES = {"wifi_connecting": "wifi_connecting", "wifi_added": "wifi_added",
                 "order_saved": "msg_order_saved", "wifi_forgotten": "wifi_forgotten",
                 "wifi_scanned": "wifi_scanned", "saved": "msg_saved"}


# the commands shown in Settings › API: (label key, method, path, needs the token)
API_COMMANDS = [
    ("api_status", "GET", "/status", False),
    ("api_next", "POST", "/slideshow/next", False),
    ("api_previous", "POST", "/slideshow/previous", False),
    ("api_toggle", "POST", "/slideshow/toggle", False),
    ("api_display_off", "POST", "/display/off", False),
    ("api_display_on", "POST", "/display/on", False),
    ("api_display_auto", "POST", "/display/auto", False),
    ("api_recent", "GET", "/images/recent?limit=5", False),
    ("api_rescan", "POST", "/index/rescan", True),
    ("api_reboot", "POST", "/system/reboot", True),
    ("api_poweroff", "POST", "/system/poweroff", True),
]


def _api_context(request: Request, cfg: Any) -> dict[str, Any]:
    """The card API of Settings › System: the token and example commands."""
    host = request.url.hostname or "pishow.local"
    if ":" in host:
        host = f"[{host}]"
    http_port = int(os.environ.get("PISHOW_PORT", "80"))
    has_https = request.app.state.https_port is not None
    plain = f"http://{host}{'' if http_port == 80 else f':{http_port}'}/api/v1"
    base = https_url(request, "/api/v1") if has_https else plain
    insecure = "-k " if has_https and not tls.is_custom(core(request).paths) else ""
    level = cfg.companion.level  # what works over HTTP without the token (ADR 0053)
    rows = []
    for key, method, path, admin in API_COMMANDS:
        open_level = "view" if method == "GET" else "control"
        anonymous = not admin and LEVELS[level] >= LEVELS[open_level]
        verb = "" if method == "GET" else "-X POST "
        if anonymous:
            cmd = f"curl {verb}{plain}{path}"
        else:
            cmd = f'curl {insecure}{verb}-H "Authorization: Bearer $TOKEN" {base}{path}'
        rows.append((key, cmd, anonymous))
    return {"api_rows": rows, "api_level": level, "has_https": has_https,
            "token": core(request).credentials.load().api_token}


EVENT_ICONS = {
    "source_error": "folder", "source_ok": "folder",
    "update_started": "download", "update_ok": "download",
    "update_rolled_back": "download", "update_failed": "download",
    "login_ok": "login", "login_failed": "login", "login_locked": "login",
    "logout": "logout",
    "mode_started": "adhoc", "mode_ended": "adhoc",
    "disk_low": "server", "disk_ok": "server",
    "display_down": "display_on", "display_ok": "display_on",
    "password_changed": "lock", "token_renewed": "key",
    "backup_restored": "storage",
    "query_error": "cards", "query_ok": "cards",
}


def _event_text(lang: str, event: dict[str, Any]) -> tuple[str, str]:
    """The line of an event in the log, and its detail (an error text)."""
    kind, data = event["kind"], event["data"]

    def tr(key: str, **kw: Any) -> str:
        return i18n.t(lang, key, **kw)

    if kind not in EVENT_ICONS:
        return kind, ""
    detail = str(data.get("message") or "") if kind.endswith("_error") else ""
    values = {k: data.get(k, "") for k in ("name", "version", "ip", "mb", "minutes")}
    if kind.startswith("mode_"):
        values["mode"] = tr("mode_" + str(data.get("mode", "")))
        values["reason"] = tr("event_reason_" + str(data.get("reason", "")))
    return tr("event_" + kind, **values), detail


routes = [
    Route("/", home),
    Route("/image/{image_id}", image_page),
    Route("/image/{image_id}/delete", image_delete, methods=["POST"]),
    Route("/image/{image_id}/mark", image_mark, methods=["POST"]),
    Route("/settings/hidden", hidden_page, methods=["GET", "POST"]),
    Route("/control/{action}", control, methods=["POST"]),
    Route("/login", login, methods=["GET", "POST"]),
    Route("/logout", logout, methods=["POST"]),
    Route("/setup", setup, methods=["GET", "POST"]),
    Route("/settings", settings),
    Route("/help", help_page),
    Route("/settings/sources", sources),
    Route("/settings/sources/new", source_edit, methods=["GET", "POST"]),
    Route("/settings/sources/uploads/remove", uploads_remove, methods=["POST"]),
    Route("/settings/sources/{source_id}", source_edit, methods=["GET", "POST"]),
    Route("/settings/sources/{source_id}/test.jpg", source_test_picture),
    Route("/settings/sources/{source_id}/{action}", source_action, methods=["POST"]),
    Route("/settings/system", system_page, methods=["GET", "POST"]),
    Route("/settings/system/backup", system_backup, methods=["POST"]),
    Route("/settings/wifi", wifi_page, methods=["GET", "POST"]),
    Route("/settings/overlay/sample", overlay_sample),
    Route("/settings/{section}", section, methods=["GET", "POST"]),
]
