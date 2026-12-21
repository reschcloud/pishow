# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""The server process: web pages, REST API, synchronization and indexing."""

from __future__ import annotations

import contextlib
import logging
import os
import socket
from collections.abc import AsyncIterator

from starlette.applications import Starlette
from starlette.exceptions import HTTPException
from starlette.middleware import Middleware
from starlette.middleware.gzip import GZipMiddleware
from starlette.middleware.sessions import SessionMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse, RedirectResponse, Response
from starlette.routing import Mount
from starlette.staticfiles import StaticFiles
from starlette.types import ASGIApp, Receive, Scope, Send

from pishow import factory, system, updatecheck
from pishow.paths import PACKAGE_DIR, Paths
from pishow.server import api, cards_web, pwa, tls, web
from pishow.server.common import https_url, is_secure, render, same_origin
from pishow.server.core import ConfigConflict, Core
from pishow.version import VERSION

log = logging.getLogger(__name__)

# text answers (pages, CSS, JS, JSON) shrink to about a quarter with gzip; pictures and
# downloads are compressed already and the live events must not be buffered. Compressed
# pages that hold a secret (the API token on Settings › System) stay safe from BREACH-like
# attacks because the session cookie is SameSite=strict: keep it so.
GZIP_EXCLUDE = ("image/*", "video/*", "audio/*", "application/octet-stream",
                "application/zip", "application/gzip", "text/event-stream")

CSP = (
    "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
    "connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
)
UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}


# answered over plain HTTP too; everything else moves to HTTPS (ADR 0019)
# Admin pages: only over HTTPS when the frame has it (ADR 0053). Everything else (live
# view, picture pages, help, static files, the API without a token) also answers on HTTP,
# so that people who only look at the pictures meet no certificate warning.
SECURE_PATHS = ("/settings", "/login", "/logout", "/setup")


# routes open at the "control" level (everyone, by default) take only small bodies: a
# client on the network must not fill the memory or the card (/tmp) with one request.
# Uploads, restores and certificates go to admin routes, which check before they read.
SMALL_BODY_PATHS = ("/control/", "/image/", "/api/v1/slideshow/", "/api/v1/display/",
                    "/api/v1/images/")
SMALL_BODY_BYTES = 16 * 1024


def body_too_large(request: Request) -> bool:
    if not request.url.path.startswith(SMALL_BODY_PATHS):
        return False
    length = request.headers.get("content-length")
    if length is None:  # chunked: the size is not known before reading it
        return request.headers.get("transfer-encoding") is not None
    try:
        return not 0 <= int(length) <= SMALL_BODY_BYTES
    except ValueError:
        return True


def needs_https(path: str) -> bool:
    return any(path == p or path.startswith(p + "/") for p in SECURE_PATHS)


class Guard:
    """Security headers on every answer; refuses cross-site writes; sends the admin pages
    to HTTPS when the frame has it (GET and HEAD by a redirect, the rest gets 403)."""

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
        if request.method in UNSAFE and body_too_large(request):
            await PlainTextResponse("request too large", 413)(scope, receive, send)
            return
        if not is_secure(request) and needs_https(request.url.path):
            if request.method in ("GET", "HEAD"):
                await RedirectResponse(https_url(request, request.url.path, request.url.query),
                                       308)(scope, receive, send)
            else:
                await PlainTextResponse("use HTTPS", 403)(scope, receive, send)
            return

        async def send_with_headers(message: dict) -> None:
            if message["type"] == "http.response.start":
                headers = message.setdefault("headers", [])
                for key, value in (
                    (b"content-security-policy", CSP.encode()),
                    (b"x-content-type-options", b"nosniff"),
                    (b"referrer-policy", b"same-origin"),
                    (b"x-frame-options", b"DENY"),
                    # HTTP stays usable (ADR 0053): clear the HSTS entry of earlier versions
                    *([(b"strict-transport-security", b"max-age=0")]
                      if request.url.scheme == "https" else []),
                ):
                    headers.append((key, value))
            await send(message)

        await self.app(scope, receive, send_with_headers)


async def http_error(request: Request, exc: Exception) -> Response:
    assert isinstance(exc, HTTPException)
    if request.url.path.startswith("/api/") or request.headers.get("x-requested-with"):
        return JSONResponse({"ok": False, "error": exc.detail}, status_code=exc.status_code)
    return render(request, "error.html", status_code=exc.status_code, code=exc.status_code)


async def config_conflict(request: Request, exc: Exception) -> Response:
    return await http_error(request, HTTPException(409, "settings changed; reload and try again"))


class CachedStatic(StaticFiles):
    """Static files that the browser keeps for a week; the pages link CSS and JS with
    ?v=<version>, so an update loads them again."""

    async def get_response(self, path: str, scope: Scope) -> Response:
        response = await super().get_response(path, scope)
        if response.status_code == 200:
            response.headers["Cache-Control"] = "public, max-age=604800"
        return response


def create_app(paths: Paths, https_port: int | None = None) -> Starlette:
    """``https_port``: the frame also listens with TLS there; admin rights then only count
    over HTTPS (ADR 0014). None: plain HTTP only (development, tests, no openssl)."""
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
        core.notifier.start()
        core.telegram_uploads.start()
        core.watcher.start()
        core.sampler.start()
        core.usb_keeper.start()
        core.queries.start()
        system.sd_notify("READY=1")
        log.info("pishow %s server ready", VERSION)
        yield
        core.updater.stop()
        core.watcher.stop()
        core.sampler.stop()
        core.usb_keeper.stop()
        core.queries.stop()
        core.telegram_uploads.stop()
        core.sync.stop()

    static = CachedStatic(directory=str(PACKAGE_DIR / "server" / "static"))
    app = Starlette(
        routes=[*api.routes, *cards_web.routes, *web.routes, *pwa.routes,
                Mount("/static", static, name="static")],
        middleware=[
            Middleware(Guard),
            Middleware(GZipMiddleware, minimum_size=1024, compresslevel=6,
                       exclude_content_types=GZIP_EXCLUDE),
            Middleware(SessionMiddleware, secret_key=core.credentials.load().session_key,
                       session_cookie="pishow_session", max_age=30 * 86400,
                       same_site="strict", https_only=https_port is not None),
        ],
        exception_handlers={HTTPException: http_error, ConfigConflict: config_conflict},
        lifespan=lifespan,
    )
    app.state.core = core
    app.state.https_port = https_port
    app.state.reload_tls = None  # set by main() when the HTTPS listener runs
    return app


ANY_HOST = ("", "0.0.0.0", "::", "*")


def listen(host: str, port: int) -> socket.socket:
    """A listening socket. All addresses (the default): one IPv6 socket that also takes
    IPv4 (dual stack, whatever net.ipv6.bindv6only says); without IPv6 on this system,
    IPv4 only. A given address: that address."""
    if host in ANY_HOST:
        try:
            sock = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
        except OSError:  # IPv6 switched off in the kernel
            sock, host = socket.socket(socket.AF_INET, socket.SOCK_STREAM), "0.0.0.0"
        else:
            host = "::"
            sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
    else:
        family = socket.AF_INET6 if ":" in host else socket.AF_INET
        sock = socket.socket(family, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.bind((host.strip("[]"), port))
        sock.listen(2048)
    except OSError:
        sock.close()
        raise
    sock.set_inheritable(True)
    return sock


def main(paths: Paths) -> None:
    import asyncio
    import signal

    import uvicorn

    class Server(uvicorn.Server):
        # both servers stop together on SIGTERM/SIGINT (see below), not each on its own
        @contextlib.contextmanager
        def capture_signals(self):  # type: ignore[no-untyped-def]
            yield

    host = os.environ.get("PISHOW_BIND", "::")
    http_port = int(os.environ.get("PISHOW_PORT", "80"))
    https_port = int(os.environ.get("PISHOW_HTTPS_PORT", "443"))
    factory.apply_pending(paths)  # a reset deletes the certificate too (ADR 0074)
    certs = tls.ensure(paths) if https_port else None
    app = create_app(paths, https_port if certs else None)
    common = {"log_level": "info", "access_log": False, "proxy_headers": False,
              "timeout_graceful_shutdown": 3}
    servers = [Server(uvicorn.Config(app, host=host, port=http_port, **common))]
    sockets = [listen(host, http_port)]
    if certs:
        sockets.append(listen(host, https_port))
        servers.append(Server(uvicorn.Config(
            app, host=host, port=https_port, lifespan="off", ssl_certfile=str(certs[0]),
            ssl_keyfile=str(certs[1]), **common)))

        def reload_tls() -> None:
            """A new certificate (uploaded or the frame's own): new connections use it."""
            config = servers[1].config
            cert, key = tls.files(paths)
            if config.loaded and config.ssl is not None:
                config.ssl.load_cert_chain(str(cert), str(key))

        app.state.reload_tls = reload_tls
    else:
        log.warning("HTTPS is off: every page works over plain HTTP")

    async def serve() -> None:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, lambda: [setattr(s, "should_exit", True) for s in servers])
        # the HTTPS listener starts after the app is up (lifespan runs in the first one)
        first = asyncio.create_task(servers[0].serve(sockets=[sockets[0]]))
        while not servers[0].started and not first.done():
            await asyncio.sleep(0.05)
        rest = [asyncio.create_task(s.serve(sockets=[sock]))
                for s, sock in zip(servers[1:], sockets[1:], strict=True)]
        done, _ = await asyncio.wait([first, *rest], return_when=asyncio.FIRST_COMPLETED)
        for s in servers:
            s.should_exit = True
        await asyncio.gather(first, *rest, return_exceptions=True)
        for task in done:
            task.result()  # a server that could not start (port in use) fails the service

    asyncio.run(serve())
