# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""HTML pages: companion view, image details, sign-in and settings."""

from __future__ import annotations

import asyncio
import os
import re
import time
import unicodedata
from dataclasses import fields, replace
from pathlib import Path
from typing import Any

from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response
from starlette.routing import Route

from pishow import config as config_mod
from pishow import examples, i18n, overlay, selfupdate, system, updatecheck, wifi
from pishow.config import Source
from pishow.credentials import hash_password, new_token, verify_password
from pishow.playlist import load_candidates, shares
from pishow.server import forms, tls
from pishow.server.api import MAX_UPLOAD_FILES, receive_uploads, status_data
from pishow.server.common import (
    LANG_COOKIE,
    LEVELS,
    access,
    allowed,
    core,
    https_url,
    language,
    render,
    require,
)
from pishow.sources import rclone
from pishow.version import VERSION

SECTIONS = {
    "slideshow": config_mod.Slideshow,
    "overlay": config_mod.Overlay,
    "display": config_mod.Display,
}
LOGIN_WINDOW_S, LOGIN_MAX_FAILURES = 300, 10


def _redirect(url: str) -> Response:
    return RedirectResponse(url, status_code=303)


def _is_fetch(request: Request) -> bool:
    return request.headers.get("x-requested-with") == "fetch"


def _need(request: Request, level: str) -> Response | None:
    """For pages: redirect to the sign-in page instead of answering 401."""
    if allowed(request, level):
        return None
    if LEVELS[access(request)] == 0 or level == "admin":
        return _redirect(f"/login?next={request.url.path}")
    raise HTTPException(403)


# ---------------------------------------------------------------------------- companion
async def home(request: Request) -> Response:
    if (r := _need(request, "view")) is not None:
        return r
    c = core(request)
    cfg = c.config()
    status = await status_data(request)
    recent = [_summary(request, row) for row in c.recent(cfg.companion.recent_count)]
    display = status["display"]
    screen = display.get("screen") or {}
    portrait = (screen.get("width") or 16) < (screen.get("height") or 9)
    if cfg.display.rotation in (90, 270):
        portrait = not portrait
    next_id = display.get("next_image_id")
    template = "_live.html" if request.query_params.get("part") == "live" else "home.html"
    return render(request, template, status=status, recent=recent, portrait=portrait,
                  current=_summary(request, status["image"]) if status["image"] else None,
                  next_url=f"/api/v1/images/{next_id}/preview" if next_id else "")


def _summary(request: Request, image: dict[str, Any] | Any) -> dict[str, Any]:
    """Title and the same four facts for every picture, so that the layout keeps still."""
    lang = language(request)
    row = dict(image)
    if isinstance(row.get("keywords"), list):
        row["keywords"] = ", ".join(row["keywords"])
    src = core(request).config().source(row.get("source_id", ""))
    vals = overlay.values(row, lang, src.name if src else row.get("source_id", ""))
    taken = " ".join(v for v in (vals["date"], vals["time"]) if v)
    facts = [("meta_date_taken", taken), ("meta_place", vals["place"]),
             ("meta_camera", vals["camera"]), ("meta_source", vals["source"])]
    return {"id": row["id"], "title": vals["title"] or vals["filename"],
            "facts": [(i18n.t(lang, key), value) for key, value in facts]}


def _meta_rows(request: Request, image: dict[str, Any] | Any) -> list[tuple[str, str]]:
    """Label/value pairs for an image, in the viewer's language."""
    lang = language(request)
    row = dict(image)
    if isinstance(row.get("keywords"), list):
        row["keywords"] = ", ".join(row["keywords"])
    src = core(request).config().source(row.get("source_id", ""))
    vals = overlay.values(row, lang, src.name if src else row.get("source_id", ""))
    out = []
    for key in ("title", "description", "date", "time", "place", "camera", "lens", "exposure",
                "keywords", "rating", "folder", "filename", "source"):
        if vals.get(key):
            out.append((i18n.t(lang, f"meta_{key}"), vals[key]))
    if row.get("width") and row.get("height"):
        out.append((i18n.t(lang, "meta_size"), f"{row['width']} × {row['height']}"))
    return out


async def image_page(request: Request) -> Response:
    if (r := _need(request, "view")) is not None:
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
    return render(request, "image.html", image=row, meta=_meta_rows(request, row), osm=osm)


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
    elif action == "show":
        form = await request.form()
        try:
            await run_in_threadpool(c.display, "show", id=int(str(form.get("id", ""))))
        except ValueError as exc:
            raise HTTPException(400) from exc
    else:
        raise HTTPException(404)
    if _is_fetch(request):
        return Response(status_code=204)
    return _redirect("/")


# ---------------------------------------------------------------------------- sign-in
def _client(request: Request) -> str:
    return request.client.host if request.client else "?"


async def login(request: Request) -> Response:
    c = core(request)
    if not c.credentials.load().admin_password:
        return _redirect("/setup")
    nxt = request.query_params.get("next", "/settings")
    if not nxt.startswith("/") or nxt.startswith("//"):
        nxt = "/settings"
    error = ""
    if request.method == "POST":
        form = await request.form()
        ip = _client(request)
        now = time.monotonic()
        recent = [t for t in c.login_failures.get(ip, []) if now - t < LOGIN_WINDOW_S]
        if len(recent) >= LOGIN_MAX_FAILURES:
            error = "login_locked"
        elif verify_password(str(form.get("password", "")), c.credentials.load().admin_password):
            c.login_failures.pop(ip, None)
            request.session.clear()
            request.session["admin"] = True
            return _redirect(nxt)
        else:
            recent.append(now)
            c.login_failures[ip] = recent
            await asyncio.sleep(1)
            error = "login_failed"
    return render(request, "login.html", error=error, next=nxt,
                  status_code=200 if not error else 401)


async def logout(request: Request) -> Response:
    request.session.clear()
    return _redirect("/")


async def setup(request: Request) -> Response:
    """First start without an admin password (installation without install.sh)."""
    c = core(request)
    if c.credentials.load().admin_password:
        return _redirect("/login")
    error = ""
    if request.method == "POST":
        form = await request.form()
        pw, pw2 = str(form.get("password", "")), str(form.get("password2", ""))
        if len(pw) < 8:
            error = "password_short"
        elif pw != pw2:
            error = "password_mismatch"
        else:
            c.credentials.update(admin_password=hash_password(pw))
            request.session["admin"] = True
            return _redirect("/settings")
    return render(request, "setup.html", error=error)


# ---------------------------------------------------------------------------- settings
async def settings(request: Request) -> Response:
    if (r := _need(request, "admin")) is not None:
        return r
    return render(request, "settings.html")


async def help_page(request: Request) -> Response:
    """Help for everyone: it holds nothing about this frame (texts in the locales)."""
    return render(request, "help.html")


async def set_language(request: Request) -> Response:
    form = await request.form()
    value = str(form.get("lang", ""))
    response = _redirect(str(form.get("back", "/settings")) if str(
        form.get("back", "")).startswith("/") else "/settings")
    if value in ("de", "en"):
        response.set_cookie(LANG_COOKIE, value, max_age=365 * 86400, samesite="strict")
    else:
        response.delete_cookie(LANG_COOKIE)
    return response


async def section(request: Request) -> Response:
    if (r := _need(request, "admin")) is not None:
        return r
    name = request.path_params["section"]
    if name not in SECTIONS:
        raise HTTPException(404)
    c = core(request)
    cfg = c.config()
    current = getattr(cfg, name)
    errors: dict[str, str] = {}
    saved = False
    names = [f.name for f in fields(SECTIONS[name])]
    if name == "display" and not await run_in_threadpool(system.suspend_available):
        names.remove("sleep")  # only where the Pi can suspend and wake by itself (ADR 0011)
    if request.method == "POST":
        form = await request.form()
        obj, errors = forms.parse(form, SECTIONS[name], names, current)
        new_sources = cfg.sources
        if name == "slideshow":
            new_sources, mix_errors = _parse_mix(form, cfg.sources)
            errors.update(mix_errors)
        if not errors:
            if name == "slideshow":
                known = {s.id for s in cfg.sources}
                obj.sources = [s for s in obj.sources if s in known]
            cfg = replace(cfg, **{name: obj}, sources=new_sources)
            c.save_config(cfg)
            saved = True
            current = obj
        else:
            current = obj
    fields_ = forms.section_fields(current, names)
    for f in fields_:
        f.error = errors.get(f.name, "")
    extra: dict[str, Any] = {}
    if name == "overlay":
        extra["placeholders"] = overlay.PLACEHOLDERS
    if name == "slideshow":
        extra.update(mix_rows=_mix_rows(c, cfg, current), weights=config_mod.WEIGHTS,
                     weight_values=config_mod.WEIGHT_VALUES)
    return render(request, "section.html", section=name, fields=fields_, saved=saved,
                  errors=errors, sources=cfg.sources, status_code=422 if errors else 200,
                  **extra)


def _parse_mix(form: Any, sources: list[Source]) -> tuple[list[Source], dict[str, str]]:
    """Weight and every-N of each source from the slideshow form (ADR 0017)."""
    out, errors = [], {}
    for src in sources:
        weight = str(form.get(f"weight_{src.id}", src.weight))
        every = str(form.get(f"every_n_{src.id}", src.every_n)).strip() or "0"
        if weight not in config_mod.WEIGHTS:
            weight = src.weight
        if not every.isdigit() or int(every) > 1000:
            errors["sources"] = "invalid_number"
            every = str(src.every_n)
        out.append(replace(src, weight=weight, every_n=int(every)))
    return out, errors


def _mix_rows(c: Any, cfg: Any, show: Any) -> list[dict[str, Any]]:
    """The sources with their pictures and share as the slideshow would mix them."""
    counts: dict[str, int] = {}
    for cand in load_candidates(c.conn, {s.id: s.min_rating for s in cfg.sources}):
        counts[cand.source_id] = counts.get(cand.source_id, 0) + 1
    chosen = set(show.sources)
    active = {s.id: counts.get(s.id, 0) for s in cfg.sources
              if (s.id in chosen if chosen else s.enabled)}
    share = shares(active, {s.id: config_mod.WEIGHT_VALUES[s.weight] for s in cfg.sources},
                   {s.id: s.every_n for s in cfg.sources},
                   weighted=show.order == "shuffle" and show.mix == "weights")

    def pct(value: float | None) -> str:
        if value is None:
            return "–"
        return "< 1 %" if 0 < value < 0.01 else f"{round(value * 100)} %"

    return [{"src": s, "count": counts.get(s.id, 0), "chosen": s.id in chosen,
             "share": pct(share.get(s.id))} for s in cfg.sources]


def _slug(text: str, taken: set[str]) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    base = re.sub(r"[^a-z0-9]+", "-", text).strip("-")[:24] or "source"
    candidate, n = base, 2
    while candidate in taken:
        candidate, n = f"{base}-{n}", n + 1
    return candidate


async def sources(request: Request) -> Response:
    if (r := _need(request, "admin")) is not None:
        return r
    c = core(request)
    saved: list[str] = []
    rejected: list[dict[str, str]] = []
    if request.method == "POST":
        saved, rejected = await receive_uploads(request)
    counts = c.counts()
    rows = []
    for src in c.config().sources:
        rows.append({"src": src, "images": counts.get(src.id, 0),
                     "broken": counts.get(f"{src.id}:broken", 0),
                     "last": c.sync.last_run(src.id), "syncing": c.sync.current == src.id})
    return render(request, "sources.html", rows=rows, types=config_mod.SOURCE_TYPES,
                  chosen=c.config().slideshow.sources,
                  saved=saved, rejected=rejected, max_files=MAX_UPLOAD_FILES,
                  status_code=422 if rejected and not saved else 200)


# where the pictures of a source come from; a change makes the local copy obsolete
LOCATION_FIELDS = ("type", "url", "vendor", "host", "port", "user", "share", "domain", "path")


async def source_edit(request: Request) -> Response:
    if (r := _need(request, "admin")) is not None:
        return r
    c = core(request)
    cfg = c.config()
    source_id = request.path_params.get("source_id")
    if source_id:
        existing = cfg.source(source_id)
        if existing is None:
            raise HTTPException(404)
        src = existing
    else:
        kind = request.query_params.get("type", "local")
        if kind not in config_mod.SOURCE_TYPES:
            raise HTTPException(404)
        src = Source(type=kind)
        if kind == "image_url":
            src.interval_min = 10
        elif kind in config_mod.DOWNLOAD_TYPES:
            src.interval_min = 360  # the whole folder is downloaded every time
    names = forms.SOURCE_FIELDS[src.type]
    errors: dict[str, str] = {}
    message = ""
    if request.method == "POST":
        form = await request.form()
        updated, errors = forms.parse(form, Source, names, src)
        if not updated.name:
            errors["name"] = "required"
        if not errors:
            others = {s.id for s in cfg.sources if s.id != src.id}
            if not source_id:
                updated.id = _slug(updated.name, others)
            try:
                config_mod.validate_source(updated, others)
            except config_mod.ConfigError as exc:
                errors[exc.field] = exc.message
        if not errors:
            password = str(form.get("password", ""))
            if password:
                c.credentials.set_source_password(updated.id, password)
            new_sources = [updated if s.id == src.id else s for s in cfg.sources]
            new_cfg = replace(cfg, sources=new_sources)
            if not source_id:
                new_cfg = examples.retire(replace(cfg, sources=[*new_sources, updated]))
            await run_in_threadpool(c.save_config, new_cfg, True)
            if source_id and any(getattr(src, f) != getattr(updated, f)
                                 for f in LOCATION_FIELDS):
                c.sync.reset(updated.id)  # another server or folder: start a fresh copy
            elif c.sync.current == updated.id:
                c.sync.cancel()  # restarts below with the new settings
            if updated.remote and updated.enabled:
                c.sync.request(updated.id)
            return _redirect(f"/settings/sources/{updated.id}?saved=1")
        src = updated
    fields_ = forms.section_fields(src, names)
    for f in fields_:
        f.error = errors.get(f.name, "")
    has_password = src.id in c.credentials.load().source_passwords if src.id else False
    runs = c.sync.runs(src.id) if source_id else []
    return render(request, "source.html", src=src, fields=fields_, is_new=not source_id,
                  saved=request.query_params.get("saved") == "1", has_password=has_password,
                  runs=runs, message=message, log=c.sync.log_text(src.id) if source_id else "",
                  syncing=c.sync.current == src.id, status_code=422 if errors else 200)


async def source_action(request: Request) -> Response:
    require(request, "admin")
    c = core(request)
    cfg = c.config()
    src = cfg.source(request.path_params["source_id"])
    if src is None:
        raise HTTPException(404)
    action = request.path_params["action"]
    if action == "sync":
        if src.remote:
            c.sync.request(src.id)
        else:
            c.sync.request_rescan()
        return _redirect(f"/settings/sources/{src.id}")
    if action == "test":
        if not src.remote:
            folder = Path(src.path)
            if not folder.is_dir():
                result = (False, i18n.t(language(request), "folder_missing"))
            elif not os.access(folder, os.R_OK | os.X_OK):
                result = (False, i18n.t(language(request), "folder_unreadable"))
            else:
                result = (True, "")
        else:
            await run_in_threadpool(c.sync.write_rclone_config)
            result = await run_in_threadpool(rclone.run_test, src, c.paths.rclone_config)
        names = forms.SOURCE_FIELDS[src.type]
        return render(request, "source.html", src=src, fields=forms.section_fields(src, names),
                      is_new=False, saved=False, test=result, runs=c.sync.runs(src.id),
                      has_password=src.id in c.credentials.load().source_passwords,
                      log=c.sync.log_text(src.id), syncing=c.sync.current == src.id,
                      message="")
    if action == "delete":
        if c.sync.current == src.id:
            c.sync.cancel()
        await run_in_threadpool(
            c.save_config, replace(cfg, sources=[s for s in cfg.sources if s.id != src.id]), True)
        c.credentials.set_source_password(src.id, None)
        form = await request.form()
        if c.sync.current == src.id:
            c.sync.cancel()
        if src.remote and form.get("delete_files") == "on":
            await run_in_threadpool(c.sync.remove_source_files, src.id)
        return _redirect("/settings/sources")
    raise HTTPException(404)


UPDATE_FIELDS = ["update_check", "auto_update", "update_from", "update_until"]


async def system_page(request: Request) -> Response:
    if (r := _need(request, "admin")) is not None:
        return r
    c = core(request)
    cfg = c.config()
    message, errors = "", {}
    if request.method == "POST":
        form = await request.form()
        what = form.get("form")
        if what == "access":
            companion, errors = forms.parse(form, config_mod.Companion,
                                            ["public", "recent_count"], cfg.companion)
            system_cfg, errors2 = forms.parse(form, config_mod.System,
                                              ["max_library_gb"], cfg.system)
            errors.update(errors2)
            if not errors:
                cfg = replace(cfg, companion=companion, system=system_cfg)
                c.save_config(cfg)
                message = "saved"
        elif what == "password":
            current = str(form.get("current", ""))
            pw, pw2 = str(form.get("password", "")), str(form.get("password2", ""))
            if not verify_password(current, c.credentials.load().admin_password):
                errors["current"] = "login_failed"
            elif len(pw) < 8:
                errors["password"] = "password_short"
            elif pw != pw2:
                errors["password2"] = "password_mismatch"
            else:
                c.credentials.update(admin_password=hash_password(pw))
                message = "password_changed"
        elif what == "token":
            c.credentials.update(api_token=new_token())
            message = "token_renewed"
        elif what == "updates":
            system_cfg, errors = forms.parse(form, config_mod.System, UPDATE_FIELDS, cfg.system)
            if not errors:
                cfg = replace(cfg, system=system_cfg)
                c.save_config(cfg)
                message = "saved"
        elif what == "self_update":
            outcome = await run_in_threadpool(c.updater.install_now)
            message = "self_update_" + ("failed" if outcome == "unavailable" else outcome)
        elif what == "check_update":
            await run_in_threadpool(updatecheck.check_now, VERSION)
            message = "update_checked"
        elif what in ("poweroff", "reboot"):
            ok = await run_in_threadpool(system.power, what)
            message = f"{what}_started" if ok else "power_failed"
        elif what == "auto_updates":
            on = form.get("state") == "on"
            ok = await run_in_threadpool(system.set_auto_updates, on)
            message = ("auto_updates_on" if on else "auto_updates_off") if ok else \
                "auto_updates_failed"
    fields_ = forms.section_fields(cfg.companion, ["public", "recent_count"]) + \
        forms.section_fields(cfg.system, ["max_library_gb"])
    update_fields = forms.section_fields(cfg.system, UPDATE_FIELDS)
    for f in fields_ + update_fields:
        f.error = errors.get(f.name, "")
    info = await run_in_threadpool(system.info, c.paths.data_dir)
    display = await run_in_threadpool(c.display, "status")
    auto_updates = await run_in_threadpool(system.auto_updates)
    self_update = await run_in_threadpool(selfupdate.state)
    return render(request, "system.html", fields=fields_, message=message, errors=errors,
                  info=info, display=display, token=c.credentials.load().api_token,
                  auto_updates=auto_updates, self_update=self_update,
                  update_fields=update_fields,
                  update_available=updatecheck.available(VERSION),
                  update_command=updatecheck.UPDATE_COMMAND,
                  tls_fingerprint=tls.fingerprint(c.paths) if request.app.state.https_port else "",
                  status_code=422 if errors else 200)


async def wifi_page(request: Request) -> Response:
    if (r := _need(request, "admin")) is not None:
        return r
    lang = language(request)
    ok, message = True, ""
    if request.method == "POST":
        form = await request.form()
        kind = str(form.get("form", ""))
        if kind == "scan":
            ok, message = await run_in_threadpool(wifi.scan)
            message = "" if ok else message
        elif kind == "connect":
            ssid = str(form.get("ssid_other", "")).strip() or str(form.get("ssid", ""))
            ok, message = await run_in_threadpool(
                wifi.connect, ssid, str(form.get("password", "")), form.get("hidden") == "on")
            if ok:
                message = i18n.t(lang, "wifi_connecting", ssid=ssid)
        elif kind == "forget":
            ok, message = await run_in_threadpool(wifi.forget, str(form.get("name", "")))
            message = i18n.t(lang, "wifi_forgotten") if ok else message
        elif kind == "fallback":
            ok, message = await run_in_threadpool(wifi.set_fallback, form.get("fallback") == "on")
            message = i18n.t(lang, "saved") if ok else message
    st = await run_in_threadpool(wifi.state)
    return render(request, "wifi.html", st=st, ok=ok, message=message,
                  status_code=200 if ok else 422)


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


async def api_page(request: Request) -> Response:
    if (r := _need(request, "admin")) is not None:
        return r
    cfg = core(request).config()
    host = request.url.hostname or "pishow.local"
    if ":" in host:
        host = f"[{host}]"
    http_port = int(os.environ.get("PISHOW_PORT", "80"))
    http_base = f"http://{host}{'' if http_port == 80 else f':{http_port}'}/api/v1"
    has_https = request.app.state.https_port is not None
    https_base = https_url(request, "/api/v1") if has_https else http_base
    level = cfg.companion.public  # what works over HTTP without the token
    rows = []
    for key, method, path, admin in API_COMMANDS:
        open_level = "view" if method == "GET" else "control"
        anonymous = not admin and LEVELS[level] >= LEVELS[open_level]
        verb = "" if method == "GET" else "-X POST "
        if anonymous:
            cmd = f"curl {verb}{http_base}{path}"
        else:
            insecure = "-k " if has_https else ""
            cmd = f'curl {insecure}{verb}-H "Authorization: Bearer $TOKEN" {https_base}{path}'
        rows.append((key, cmd, anonymous))
    return render(request, "api.html", rows=rows, level=level, has_https=has_https)


routes = [
    Route("/", home),
    Route("/image/{image_id}", image_page),
    Route("/control/{action}", control, methods=["POST"]),
    Route("/login", login, methods=["GET", "POST"]),
    Route("/logout", logout, methods=["POST"]),
    Route("/setup", setup, methods=["GET", "POST"]),
    Route("/language", set_language, methods=["POST"]),
    Route("/settings", settings),
    Route("/help", help_page),
    Route("/settings/sources", sources, methods=["GET", "POST"]),
    Route("/settings/sources/new", source_edit, methods=["GET", "POST"]),
    Route("/settings/sources/{source_id}", source_edit, methods=["GET", "POST"]),
    Route("/settings/sources/{source_id}/{action}", source_action, methods=["POST"]),
    Route("/settings/system", system_page, methods=["GET", "POST"]),
    Route("/settings/api", api_page),
    Route("/settings/wifi", wifi_page, methods=["GET", "POST"]),
    Route("/settings/{section}", section, methods=["GET", "POST"]),
]
