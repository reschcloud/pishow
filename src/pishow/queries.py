# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""Queries for the info cards, like the REST sensors of Home Assistant (ADR 0059).

A query is one GET request. Its answer is ``value`` (the text) and ``value_json`` (the
parsed JSON, if it is JSON); named values are Jinja templates over them. The text of a
card is Markdown with Jinja templates over the queries: ``{{ owm.temp }}`` is the value
``temp`` of the query ``owm``, ``{{ owm.json.main.temp }}`` reads its answer directly.

Templates run in Jinja's sandbox, in the server's thread for the queries: a template can
neither reach Python's insides nor stop the display. Values from an answer are plain
text in the card (``infocards.escape_md``). The secret of a query goes only into its
address and headers; it is never logged or shown.
"""

from __future__ import annotations

import base64
import contextlib
import json
import logging
import ssl
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import lru_cache
from typing import Any
from urllib.parse import urlsplit

from jinja2 import ChainableUndefined, StrictUndefined, TemplateError, Undefined, meta
from jinja2.sandbox import SandboxedEnvironment

from pishow import i18n, infocards

log = logging.getLogger(__name__)

TIMEOUT_S = 10
MAX_BYTES = 256 * 1024  # of an answer
MAX_VALUE = 4096  # characters of one value
MAX_CARD = 16384  # characters of a card's text after the templates
STALE_FACTOR = 3  # values older than 3 intervals count as missing
RETRY_S = 5 * 60  # a query that failed is asked again after this, at the latest
LOOP_S = 15
HEARTBEAT_S = 30 * 60  # card.json is written at least this often (infocards.MAX_AGE_S)
MISSING = "–"


class QueryError(Exception):
    pass


# ------------------------------------------------------------------ templates
def _to_datetime(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.astimezone()
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int | float):
        return datetime.fromtimestamp(value, UTC).astimezone()
    try:
        text = str(value).strip().replace("Z", "+00:00")
        if text.replace(".", "", 1).isdigit():
            return datetime.fromtimestamp(float(text), UTC).astimezone()
        parsed = datetime.fromisoformat(text)
    except (ValueError, OverflowError, OSError):
        return None
    return parsed if parsed.tzinfo else parsed.astimezone()


def as_timestamp(value: Any, default: Any = None) -> Any:
    dt = _to_datetime(value)
    return dt.timestamp() if dt is not None else default


def as_datetime(value: Any, default: Any = None) -> Any:
    dt = _to_datetime(value)
    return dt if dt is not None else default


def timestamp_custom(value: Any, fmt: str = "%Y-%m-%d %H:%M:%S", local: bool = True,
                     default: Any = None) -> Any:
    dt = _to_datetime(value)
    if dt is None:
        return default if default is not None else value
    return (dt if local else dt.astimezone(UTC)).strftime(fmt)


def timestamp_local(value: Any, default: Any = None) -> Any:
    return timestamp_custom(value, "%Y-%m-%dT%H:%M:%S", True, default)


def iif(condition: Any, if_true: Any = True, if_false: Any = False,
        if_none: Any = None) -> Any:
    if condition is None and if_none is not None:
        return if_none
    return if_true if condition else if_false


def b64encode(value: Any) -> str:
    return base64.b64encode(str(value).encode("utf-8")).decode("ascii")


def now() -> datetime:
    return datetime.now().astimezone()


class Missing(ChainableUndefined):
    """In a card, a value that is not there shows as a dash.

    It passes through arithmetic and the number filters (``round``, ``int``, ``float``,
    ``abs``), so that ``{{ weather.min | round | int }}`` shows a dash instead of
    breaking the whole card; a comparison with it is false.
    """

    def __str__(self) -> str:
        return MISSING

    def _self(self, *args: Any, **kwargs: Any) -> Missing:
        return self

    def _false(self, other: Any) -> bool:
        return False

    __add__ = __radd__ = __sub__ = __rsub__ = __mul__ = __rmul__ = _self
    __truediv__ = __rtruediv__ = __floordiv__ = __rfloordiv__ = _self
    __mod__ = __rmod__ = __pow__ = __rpow__ = _self
    __neg__ = __pos__ = __abs__ = __round__ = _self
    __lt__ = __le__ = __gt__ = __ge__ = _false
    __hash__ = ChainableUndefined.__hash__


def _passing(name: str, base: Callable[..., Any]) -> Callable[..., Any]:
    """A filter of Jinja that leaves a missing value missing."""
    def wrapped(value: Any, *args: Any, **kwargs: Any) -> Any:
        if value is None or isinstance(value, Missing):
            return value
        return base(value, *args, **kwargs)
    wrapped.__name__ = name
    return wrapped


@lru_cache(maxsize=8)
def environment(lang: str, strict: bool) -> SandboxedEnvironment:
    """``strict``: values of a query (errors are reported); else the text of a card."""
    env = SandboxedEnvironment(
        undefined=StrictUndefined if strict else Missing, autoescape=False,
        finalize=None if strict else _finalize)  # Jinja's defaults, as in Home Assistant

    def number(value: Any, digits: int = 0, default: Any = MISSING) -> Any:
        if isinstance(value, Undefined):  # float() of it raises UndefinedError
            return default
        try:
            return i18n.number(lang, float(value), int(digits))
        except (TypeError, ValueError, OverflowError):
            return default

    def weekday(value: Any, short: bool = False, default: Any = MISSING) -> Any:
        dt = _to_datetime(value)
        if dt is None:
            return default
        name = i18n.t(lang, "weekdays")[dt.weekday()]
        return name[:2] if short else name

    env.globals.update(now=now, iif=iif, as_timestamp=as_timestamp,
                       as_datetime=as_datetime, lang=lang)
    env.filters.update(as_timestamp=as_timestamp, as_datetime=as_datetime,
                       timestamp_custom=timestamp_custom, timestamp_local=timestamp_local,
                       iif=iif, b64encode=b64encode, number=number, weekday=weekday)
    if not strict:
        for name in ("round", "int", "float", "abs"):
            env.filters[name] = _passing(name, env.filters[name])
    return env


def _finalize(value: Any) -> str:
    if value is None or isinstance(value, Missing):
        return MISSING
    return infocards.escape_md(str(value))


@lru_cache(maxsize=256)
def _template(lang: str, strict: bool, source: str) -> Any:
    return environment(lang, strict).from_string(source)


def render(lang: str, strict: bool, source: str, limit: int, **context: Any) -> str:
    """Render a template; the text stops at ``limit`` characters."""
    out: list[str] = []
    size = 0
    for part in _template(lang, strict, source).generate(**context):
        out.append(part)
        size += len(part)
        if size > limit:
            break
    return "".join(out)[:limit]


def check_template(source: str) -> str:
    """The syntax error of a template, or ""."""
    try:
        environment("en", False).parse(source)
    except TemplateError as exc:
        line = getattr(exc, "lineno", None)
        return f"{exc.message or exc}" + (f" (line {line})" if line else "")
    return ""


def used_names(source: str) -> set[str]:
    """The variables a template reads (the queries of a card)."""
    try:
        tree = environment("en", False).parse(source)
    except TemplateError:
        return set()
    return set(meta.find_undeclared_variables(tree))


def native(text: str) -> Any:
    """A value as Home Assistant has it: numbers and True/False as such, else text."""
    value = text.strip()
    if value in ("True", "False"):
        return value == "True"
    if value in ("None", ""):
        return None
    try:
        return int(value)
    except ValueError:
        pass
    try:
        number = float(value)
    except ValueError:
        return value
    return number if number == number and abs(number) != float("inf") else value


class Bag:
    """The values of a query in a card: ``owm.temp``, ``owm.json``, ``owm.value``."""

    def __init__(self, data: dict[str, Any]) -> None:
        self._data = data

    def __getattr__(self, name: str) -> Any:
        try:
            return self._data[name]
        except KeyError:
            raise AttributeError(name) from None

    def __getitem__(self, name: str) -> Any:
        return self._data[name]


# ------------------------------------------------------------------ requests
@dataclass
class Result:
    at: float  # time.time() of the answer
    ok: bool
    error: str = ""  # HTTP status or the kind of failure: never the address
    status: int | None = None
    text: str = ""
    data: Any = None
    is_json: bool = False
    values: dict[str, Any] = field(default_factory=dict)
    value_errors: dict[str, str] = field(default_factory=dict)


class _Redirects(urllib.request.HTTPRedirectHandler):
    max_redirections = 3

    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any,
                         newurl: str) -> Any:
        old, new = urlsplit(req.full_url), urlsplit(newurl)
        if new.scheme not in ("http", "https") or (old.scheme, new.scheme) == ("https",
                                                                             "http"):
            raise urllib.error.HTTPError(newurl, code, "redirect", headers, fp)
        request = super().redirect_request(req, fp, code, msg, headers, newurl)
        if request is not None and (old.scheme, old.hostname, old.port) != (
                new.scheme, new.hostname, new.port):
            # urllib copies every header; a token in them goes only where it was meant
            # to go (ADR 0059)
            for name in list(request.headers):
                if name.lower() not in ("user-agent", "accept"):
                    del request.headers[name]
        return request


def _open(url: str, headers: dict[str, str], verify_tls: bool) -> tuple[int, str, bytes]:
    context = ssl.create_default_context()
    if not verify_tls:
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
    opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=context),
                                         _Redirects())
    request = urllib.request.Request(url, headers=headers, method="GET")
    deadline = time.monotonic() + 3 * TIMEOUT_S  # the timeout counts per read only
    with opener.open(request, timeout=TIMEOUT_S) as response:
        body = bytearray()
        while chunk := response.read1(64 * 1024):
            body.extend(chunk)
            if len(body) > MAX_BYTES:
                raise QueryError("too_large")
            if time.monotonic() > deadline:
                raise QueryError("too_slow")
        return response.status, response.headers.get("Content-Type", ""), bytes(body)


def fetch(query: Any, secret: str, lang: str = "en",
          opener: Callable[..., tuple[int, str, bytes]] = _open) -> Result:
    """Ask the query once and work out its values."""
    try:
        url = render(lang, True, query.url, MAX_VALUE, secret=secret).strip()
        headers = {"User-Agent": "pishow",  # no version: nothing that tells this frame apart
                   "Accept": "application/json, text/plain;q=0.9, */*;q=0.5"}
        for line in query.headers.splitlines():
            if ":" in line:
                name, value = line.split(":", 1)
                headers[name.strip()] = render(lang, True, value.strip(), MAX_VALUE, secret=secret)
    except Exception as exc:  # TemplateError, but also {{ now() + 3600 }}: TypeError
        return Result(time.time(), False, f"template: {type(exc).__name__}")
    if urlsplit(url).scheme not in ("http", "https"):
        return Result(time.time(), False, "invalid_url")
    try:
        status, content_type, body = opener(url, headers, query.verify_tls)
    except urllib.error.HTTPError as exc:
        return Result(time.time(), False, f"HTTP {exc.code}", status=exc.code)
    except QueryError as exc:
        return Result(time.time(), False, str(exc))
    except Exception as exc:  # timeout, DNS, TLS, refused: the kind only, no address
        reason = getattr(exc, "reason", None)
        kind = type(reason).__name__ if isinstance(reason, BaseException) else type(exc).__name__
        return Result(time.time(), False, kind)
    charset = "utf-8"
    if "charset=" in content_type:
        charset = content_type.split("charset=", 1)[1].split(";")[0].strip() or "utf-8"
    try:
        text = body.decode(charset, errors="replace")
    except LookupError:
        text = body.decode("utf-8", errors="replace")
    result = Result(time.time(), True, status=status, text=text)
    if "json" in content_type or text.lstrip()[:1] in ("{", "["):
        with contextlib.suppress(ValueError):
            result.data, result.is_json = json.loads(text), True
    evaluate(query, result, lang)
    return result


def evaluate(query: Any, result: Result, lang: str = "en") -> None:
    """The named values of a query from its answer (``value_json``, ``value``)."""
    result.values, result.value_errors = {}, {}
    data = result.data if result.is_json else None
    for name, source in query.value_lines():
        try:
            text = render(lang, True, source, MAX_VALUE, value_json=data, value=result.text)
        except Exception as exc:  # the template's fault: shown in the settings
            result.value_errors[name] = f"{type(exc).__name__}: {exc}"[:300]
            continue
        result.values[name] = native(text)


def bag(result: Result) -> Bag:
    data = dict(result.values)
    data.update(json=result.data if result.is_json else None, value=result.text,
                updated=datetime.fromtimestamp(result.at).astimezone())
    return Bag(data)


def card_text(source: str, results: dict[str, Result], lang: str) -> str:
    """The Markdown of a card with its values; raises on an error in the template."""
    context = {qid: bag(r) for qid, r in results.items()}
    return render(lang, False, source, MAX_CARD, **context)


# ------------------------------------------------------------------ the thread
class Queries:
    """Server thread: asks the queries of the card that is on (or comes in 5 min) at
    their intervals and writes the finished card for the display (card.json)."""

    def __init__(self, data_dir: Any, config: Callable[[], Any],
                 secrets: Callable[[], dict[str, str]], language: Callable[[], str],
                 on_event: Callable[[str, str, dict[str, Any]], None] | None = None,
                 opener: Callable[..., tuple[int, str, bytes]] = _open) -> None:
        self.data_dir = data_dir
        self.config = config
        self.secrets = secrets
        self.language = language
        self.on_event = on_event
        self.opener = opener
        self.last: dict[str, Result] = {}  # the last answer of each query, also a failure
        self.good: dict[str, Result] = {}  # the last good answer
        self._failing: set[str] = set()
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None
        self._written: tuple[str | None, str] | None = None
        self._written_at = 0.0
        self.card_error = ""  # the error of the card that is on, for the settings

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="queries", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    def wake(self) -> None:
        """Settings changed: ask again now."""
        self._wake.set()

    def forget(self, query_id: str) -> None:
        with self._lock:
            self.last.pop(query_id, None)
            self.good.pop(query_id, None)
            self._failing.discard(query_id)

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.step()
            except Exception:
                log.exception("info cards")
            self._wake.wait(LOOP_S)
            self._wake.clear()

    def current(self, cfg: Any, wall: float | None = None) -> dict[str, Result]:
        """The answers that are fresh enough to show (older ones count as missing)."""
        wall = time.time() if wall is None else wall
        out = {}
        with self._lock:
            for q in cfg.queries:
                r = self.good.get(q.id)
                if r is not None and r.ok and wall - r.at <= STALE_FACTOR * q.interval_min * 60:
                    out[q.id] = r
        return out

    def ask(self, query: Any) -> Result:
        """Ask a query now (also the "Test" button) and keep its answer."""
        result = fetch(query, self.secrets().get(query.id, ""), self.language(), self.opener)
        with self._lock:
            self.last[query.id] = result
            if result.ok:
                self.good[query.id] = result
        self._state(query, result)
        return result

    def _state(self, query: Any, result: Result) -> None:
        if result.ok and query.id in self._failing:
            self._failing.discard(query.id)
            if self.on_event:
                self.on_event("query_ok", "ok", {"name": query.id})
        elif not result.ok and query.id not in self._failing:
            self._failing.add(query.id)
            if self.on_event:
                self.on_event("query_error", "error",
                              {"name": query.id, "message": result.error})

    def _due(self, query: Any, wall: float) -> bool:
        with self._lock:
            r = self.last.get(query.id)
        if r is None:
            return True
        if not r.ok:
            return wall - r.at >= min(RETRY_S, query.interval_min * 60)
        return wall - r.at >= query.interval_min * 60

    def step(self, now: datetime | None = None) -> None:
        cfg = self.config()
        now = now or datetime.now()
        wall = now.timestamp()
        known = {q.id for q in cfg.queries}
        with self._lock:
            for store in (self.last, self.good):
                for qid in [k for k in store if k not in known]:
                    del store[qid]
        wanted: set[str] = set()
        for card in infocards.upcoming_cards(cfg, now):
            wanted |= used_names(card.text) & known
        for query in cfg.queries:
            if query.id in wanted and self._due(query, wall):
                self.ask(query)
        self._write(cfg, now)

    def preview(self, cfg: Any, source: str) -> tuple[str, str]:
        """A card's text with the current values, and the error of its template."""
        try:
            return card_text(source, self.current(cfg), self.language()), ""
        except Exception as exc:
            return "", f"{type(exc).__name__}: {exc}"[:300]

    def _write(self, cfg: Any, now: datetime) -> None:
        card = infocards.active_card(cfg, now)
        text, error = ("", "")
        if card is not None:
            text, error = self.preview(cfg, card.text)
            if error and error != self.card_error:  # once, not every 15 s
                log.warning("info card %s: %s", card.id, error)
        self.card_error = error
        state = (card.id if card is not None and text.strip() else None, text)
        wall = time.time()
        if state == self._written and wall - self._written_at < HEARTBEAT_S:
            return
        infocards.write(self.data_dir, state[0], state[1])
        self._written, self._written_at = state, wall
