# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""The web interface as an installable web app (PWA, ADR 0066).

- ``/manifest.webmanifest``: name (with the frame's name, so that several frames can be
  told apart on one phone), language, colors and the PNG icons of ``static/icons``.
- ``/sw.js``: the service worker. It serves at the root so that its scope is the whole
  site. It keeps only the static files of this version and an offline page; pages,
  pictures and the API always come from the frame, nothing private is stored.
- ``/offline``: what an installed app shows when the frame cannot be reached.
- ``/apple-touch-icon.png``, ``/apple-touch-icon-precomposed.png``, ``/favicon.ico``: the
  places where iOS and home screen shortcuts look for an icon without reading the page.

All three answer without sign-in, also over plain HTTP: like the static files they hold
nothing but the frame's name, which the sign-in page shows as well.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable

from starlette.requests import Request
from starlette.responses import FileResponse, Response
from starlette.routing import Route

from pishow import i18n
from pishow.paths import PACKAGE_DIR
from pishow.server import common
from pishow.server.common import core, frame_name, language, render
from pishow.version import VERSION

ACCENT = "#004225"  # theme_color = the accent (DESIGN.md 2.1, ADR 0012)
BACKGROUND = "#111214"  # the dark theme's --bg: the splash screen before the first page
# with the version: a phone that kept an older (or blank) icon loads it again
ICONS = [
    {"src": f"/static/icons/icon-192.png?v={VERSION}", "sizes": "192x192",
     "type": "image/png", "purpose": "any"},
    {"src": f"/static/icons/icon-512.png?v={VERSION}", "sizes": "512x512",
     "type": "image/png", "purpose": "any"},
    {"src": f"/static/icons/icon-maskable-512.png?v={VERSION}", "sizes": "512x512",
     "type": "image/png", "purpose": "maskable"},
]
# no SVG here: iOS may pick it for the home screen and cannot draw it (blank icon)


async def manifest(request: Request) -> Response:
    lang = language(request)
    name = frame_name(core(request).config())
    data = {
        "id": "/",
        "name": f"pishow · {name}" if name else "pishow",
        "short_name": (name or "pishow")[:12],
        "description": i18n.t(lang, "pwa_description"),
        "lang": lang,
        "start_url": "/",
        "scope": "/",
        "display": "standalone",
        "background_color": BACKGROUND,
        "theme_color": ACCENT,
        "icons": ICONS,
    }
    return Response(json.dumps(data, ensure_ascii=False), media_type="application/manifest+json",
                    headers={"Cache-Control": "no-cache"})


async def service_worker(request: Request) -> Response:
    # the browser fetches the worker itself, past an old worker: where the certificate
    # is not trusted, a worker that removes itself replaces it (ADR 0070)
    name = "sw.js" if common.service_worker(request) else "sw-off.js"
    script = (PACKAGE_DIR / "server" / "static" / name).read_text(encoding="utf-8")
    # the version names the cache: an update replaces the cached files at once
    return Response(script.replace("__VERSION__", VERSION), media_type="text/javascript",
                    headers={"Cache-Control": "no-cache"})


async def offline(request: Request) -> Response:
    return render(request, "offline.html")


def _icon(name: str) -> Callable[[Request], Awaitable[Response]]:
    async def answer(request: Request) -> Response:
        return FileResponse(PACKAGE_DIR / "server" / "static" / "icons" / name,
                            media_type="image/png",
                            headers={"Cache-Control": "public, max-age=86400"})
    return answer


routes = [
    Route("/manifest.webmanifest", manifest),
    Route("/sw.js", service_worker),
    Route("/offline", offline),
    Route("/apple-touch-icon.png", _icon("apple-touch-icon.png")),
    Route("/apple-touch-icon-precomposed.png", _icon("apple-touch-icon.png")),
    Route("/favicon.ico", _icon("icon-192.png")),
]
