# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""The server process: web pages, REST API, synchronization and indexing."""

from __future__ import annotations

import contextlib
import logging
import os
from collections.abc import AsyncIterator
from importlib import resources

from starlette.applications import Starlette
from starlette.exceptions import HTTPException
from starlette.middleware import Middleware
from starlette.middleware.sessions import SessionMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse, Response
from starlette.routing import Mount
from starlette.staticfiles import StaticFiles
from starlette.types import ASGIApp, Receive, Scope, Send

from pishow import system, updatecheck
from pishow.paths import Paths
from pishow.server import api, web
from pishow.server.common import render, same_origin
from pishow.server.core import Core
from pishow.version import VERSION

log = logging.getLogger(__name__)

CSP = (
    "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
    "connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
)
UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}


class Guard:
    """Security headers on every answer; refuses cross-site writes."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request = Request(scope)
        if request.method in UNSAFE and not same_origin(request):
            await PlainTextResponse("cross-site request refused", 403)(scope, receive, send)
            return

        async def send_with_headers(message: dict) -> None:
            if message["type"] == "http.response.start":
                headers = message.setdefault("headers", [])
                for key, value in (
                    (b"content-security-policy", CSP.encode()),
                    (b"x-content-type-options", b"nosniff"),
                    (b"referrer-policy", b"same-origin"),
                    (b"x-frame-options", b"DENY"),
                ):
                    headers.append((key, value))
            await send(message)

        await self.app(scope, receive, send_with_headers)


async def http_error(request: Request, exc: Exception) -> Response:
    assert isinstance(exc, HTTPException)
    if request.url.path.startswith("/api/") or request.headers.get("x-requested-with"):
        return JSONResponse({"ok": False, "error": exc.detail}, status_code=exc.status_code)
    return render(request, "error.html", status_code=exc.status_code, code=exc.status_code)


def create_app(paths: Paths) -> Starlette:
    core = Core(paths)

    @contextlib.asynccontextmanager
    async def lifespan(app: Starlette) -> AsyncIterator[None]:
        try:
            core.sync.write_rclone_config()
        except Exception as exc:
            log.warning("rclone config: %s", exc)
        core.sync.start()
        updatecheck.start(VERSION, enabled=lambda: (
            updatecheck.env_enabled() and core.config().system.update_check))
        core.updater.start()
        system.sd_notify("READY=1")
        log.info("pishow %s server ready", VERSION)
        yield
        core.updater.stop()
        core.sync.stop()

    static = StaticFiles(directory=str(resources.files("pishow").joinpath("server/static")))
    app = Starlette(
        routes=[*api.routes, *web.routes, Mount("/static", static, name="static")],
        middleware=[
            Middleware(Guard),
            Middleware(SessionMiddleware, secret_key=core.credentials.load().session_key,
                       session_cookie="pishow_session", max_age=30 * 86400,
                       same_site="strict", https_only=False),
        ],
        exception_handlers={HTTPException: http_error},
        lifespan=lifespan,
    )
    app.state.core = core
    return app


def main(paths: Paths) -> None:
    import uvicorn

    app = create_app(paths)
    uvicorn.run(
        app,
        host=os.environ.get("PISHOW_BIND", "0.0.0.0"),
        port=int(os.environ.get("PISHOW_PORT", "80")),
        log_level="info",
        access_log=False,
        proxy_headers=False,
        timeout_graceful_shutdown=3,
    )
