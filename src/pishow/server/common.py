# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""Access levels, language and template rendering shared by pages and API."""

from __future__ import annotations

import hmac
import re
import socket
import unicodedata
from typing import Any
from urllib.parse import urlsplit

from markupsafe import Markup
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response
from starlette.templating import Jinja2Templates

from pishow import i18n, updatecheck
from pishow.config import EXPERIMENTAL_TYPES
from pishow.paths import PACKAGE_DIR
from pishow.server import tls
from pishow.server.core import Core
from pishow.server.icons import icon
from pishow.version import VERSION

LEVELS = {"none": 0, "off": 0, "view": 1, "control": 2, "admin": 3}

templates = Jinja2Templates(
    directory=str(PACKAGE_DIR / "server" / "templates")
)
templates.env.globals["icon"] = icon
templates.env.globals["version"] = VERSION
templates.env.globals["experimental_types"] = EXPERIMENTAL_TYPES
# password managers react only to the sign-in fields (standard DESIGN.md, section 1):
# autocomplete="off" (browsers), data-lpignore (LastPass), data-1p-ignore (1Password),
# data-bwignore (Bitwarden), data-protonpass-ignore (Proton Pass), data-form-type="other"
# (Dashlane) and the CSS class keeper-ignore (Keeper) on every other field
templates.env.globals["no_pm"] = Markup(
    'autocomplete="off" data-lpignore="true" data-1p-ignore="true" data-bwignore="true" '
    'data-protonpass-ignore="true" data-form-type="other"')
templates.env.globals["no_pm_input"] = Markup(
    'autocomplete="off" class="keeper-ignore" data-lpignore="true" data-1p-ignore="true" '
    'data-bwignore="true" data-protonpass-ignore="true" data-form-type="other"')
# Secrets that are not the sign-in (passwords of picture sources and WLANs, the Telegram
# token): password managers ignore the attributes above for any type="password" field
# (Firefox always does) and treat its form as a sign-in. So these are text fields that CSS
# masks (class "secret keeper-ignore"); type="password" exists only in /login, /setup and
# the password change.
templates.env.globals["secret_input"] = Markup(
    'autocomplete="off" autocapitalize="off" spellcheck="false" data-lpignore="true" '
    'data-1p-ignore="true" data-bwignore="true" data-protonpass-ignore="true" '
    'data-form-type="other"')


def core(request: Request) -> Core:
    return request.app.state.core


def bearer(request: Request) -> str | None:
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        return header[7:].strip()
    return None


def is_secure(request: Request) -> bool:
    """HTTPS, or a frame without HTTPS (then plain HTTP has to do)."""
    return request.url.scheme == "https" or getattr(request.app.state, "https_port", None) is None


def https_url(request: Request, path: str, query: str = "") -> str:
    """The same host over HTTPS (the HTTPS port of this frame)."""
    port = getattr(request.app.state, "https_port", None) or 443
    host = request.url.hostname or "localhost"
    if ":" in host:
        host = f"[{host}]"
    netloc = host if port == 443 else f"{host}:{port}"
    return f"https://{netloc}{path}" + (f"?{query}" if query else "")


def access(request: Request) -> str:
    """admin (signed in or API token, only over HTTPS when the frame has it), else what the
    companion setting allows."""
    token = bearer(request)
    if token is not None:
        if not is_secure(request):
            raise HTTPException(403, "use HTTPS with the API token")
        expected = core(request).credentials.load().api_token
        if expected and hmac.compare_digest(token, expected):
            return "admin"
        raise HTTPException(401, "invalid token")
    session = request.session.get("admin")
    if isinstance(session, str) and session and is_secure(request):
        creds = core(request).credentials.load()
        if creds.admin_password and session == creds.admin_session:
            return "admin"
    return core(request).config().companion.level


def allowed(request: Request, level: str) -> bool:
    return LEVELS[access(request)] >= LEVELS[level]


def require(request: Request, level: str) -> None:
    if not allowed(request, level):
        # admin rights come from signing in: 401 tells the client to authenticate
        raise HTTPException(401 if level == "admin" or LEVELS[access(request)] == 0 else 403)


def same_origin(request: Request) -> bool:
    """Browsers send Origin with every cross-site POST; requests from scripts (curl, Home
    Assistant) send none and authenticate with the token."""
    origin = request.headers.get("origin") or request.headers.get("referer")
    if origin == "null":
        # a sandboxed frame or a cross-site redirect: a browser, but its page is unknown
        return False
    if not origin:
        return bearer(request) is not None or not request.cookies
    return urlsplit(origin).netloc == request.headers.get("host", "")


def language(request: Request) -> str:
    """The language of the settings (System), else the browser's."""
    chosen = core(request).config().system.language
    if chosen in i18n.LANGS:
        return chosen
    return i18n.pick_language(request.headers.get("accept-language"))


def frame_name(cfg: Any) -> str:
    """The name of this frame: set in the settings, else the host name."""
    return cfg.system.name.strip() or socket.gethostname()


def service_worker(request: Request) -> bool:
    """The web app's service worker only with a certificate the phone trusts (ADR 0068):
    with the self-signed one, iOS lets the page load after a warning, but the worker's
    own requests fail and it would show the offline page. Plain HTTP registers it only
    on localhost (the browser's rule)."""
    if request.url.scheme != "https":
        return True
    return tls.is_custom(core(request).paths)


def render(request: Request, name: str, status_code: int = 200, **context: Any) -> Response:
    lang = language(request)
    cfg = core(request).config()
    level = access(request)  # once per page: it reads the credentials
    is_admin = level == "admin"
    update = None
    if cfg.system.update_check and is_admin:
        update = updatecheck.available(VERSION)

    def t(key: str, **kwargs: Any) -> str:
        return i18n.t(lang, key, **kwargs)

    ctx = {
        "lang": lang,
        "t": t,
        "num": lambda value, digits=1: i18n.number(lang, float(value), digits),
        "size": lambda value: i18n.size(lang, int(value)),
        "access": level,
        "is_admin": is_admin,
        "can_view": LEVELS[level] >= LEVELS["view"],
        "can_control": LEVELS[level] >= LEVELS["control"],
        "update": update,
        "frame_name": frame_name(cfg),
        "path": request.url.path,
        "password_set": bool(core(request).credentials.load().admin_password),
        "secure": is_secure(request),
        "service_worker": service_worker(request),
        "login_url": (f"/login?next={request.url.path}" if is_secure(request)
                      else https_url(request, "/login", f"next={request.url.path}")),
        **context,
    }
    return templates.TemplateResponse(request, name, ctx, status_code=status_code)


def redirect(url: str) -> Response:
    """303 to ``url``: the answer to a form that changed something."""
    return RedirectResponse(url, status_code=303)


def need(request: Request, level: str) -> Response | None:
    """For pages: redirect to the sign-in page instead of answering 401."""
    if allowed(request, level):
        return None
    if LEVELS[access(request)] == 0 or level == "admin":
        return redirect(f"/login?next={request.url.path}")
    raise HTTPException(403)


def slugify(text: str, taken: set[str]) -> str:
    """An id from a name: ASCII letters, digits and dashes, not one of ``taken``."""
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    base = re.sub(r"[^a-z0-9]+", "-", text).strip("-")[:24] or "source"
    candidate, n = base, 2
    while candidate in taken:
        candidate, n = f"{base}-{n}", n + 1
    return candidate
