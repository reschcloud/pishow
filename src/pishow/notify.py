# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""Telegram messages to the operator (reschcloud standard 1.7, section 12; ADR 0023).

Nothing is sent before an admin switched it on and set the bot token and a chat ID.
Messages go out on state changes only (a source fails, works again; the card gets
full; the display process stops answering; an update ended), from a thread of their
own, so that sending never blocks the server. The token is part of the request URL:
it is never logged, and errors show only the HTTP status or the exception type.

Format (three lines, parse_mode=HTML, user text escaped; ADR 0076):

    <b>pishow</b>
    <name of this frame>
    ❌ message
"""

from __future__ import annotations

import html
import json
import logging
import queue
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

APP_NAME = "pishow"
STATUS_EMOJI = {"error": "❌", "warn": "⚠️", "ok": "✅", "info": "ℹ️"}
API = "https://api.telegram.org"
TIMEOUT_S = 20
ATTEMPTS = 3
WATCH_S = 60
DISPLAY_DOWN_CHECKS = 3  # minutes without an answer before the display counts as down
UPDATE_RECENT = timedelta(hours=2)  # older update results are not news after a restart
FILE_API = "https://api.telegram.org/file"
UPLOAD_TRIES = 3  # downloads of one photo before it is skipped
UPLOAD_POLL_S = 15


def format_message(status: str, message: str, instance: str) -> str:
    """Three lines without empty ones and without the time: Telegram shows the time of
    every message itself (ADR 0076, unlike the six lines of the standard)."""
    emoji = STATUS_EMOJI.get(status, STATUS_EMOJI["info"])
    return (f"<b>{APP_NAME}</b>\n"
            f"{html.escape(instance, quote=False)}\n"
            f"{emoji} {html.escape(message, quote=False)}")


def send(token: str, chat_ids: list[str], text: str, attempts: int = ATTEMPTS,
         opener: Callable[..., Any] = urllib.request.urlopen) -> None:
    """Send ``text`` to every chat; raise RuntimeError with a text free of the token."""
    if not token or not chat_ids:
        raise ValueError("Telegram token and chat IDs are required")
    errors: list[str] = []
    for chat_id in chat_ids:
        body = urllib.parse.urlencode(
            {"chat_id": chat_id, "text": text, "parse_mode": "HTML"}).encode()
        request = urllib.request.Request(f"{API}/bot{token}/sendMessage", data=body)
        for attempt in range(attempts):
            try:
                with opener(request, timeout=TIMEOUT_S) as response:
                    response.read()
                break
            except urllib.error.HTTPError as exc:  # wrong token or chat: retrying won't help
                errors.append(f"{chat_id}: HTTP {exc.code}")
                break
            except Exception as exc:
                if attempt == attempts - 1:
                    detail = str(exc).replace(token, "***")
                    errors.append(f"{chat_id}: {type(exc).__name__}: {detail}")
                else:
                    time.sleep(2 ** attempt)
    if errors:
        raise RuntimeError("; ".join(errors))


def find_chats(token: str, opener: Callable[..., Any] = urllib.request.urlopen) -> list[str]:
    """The chats that wrote to the bot lately (``getUpdates``), so that nobody has to
    look up a chat ID. Raises RuntimeError with a text free of the token."""
    request = urllib.request.Request(f"{API}/bot{token}/getUpdates")
    try:
        with opener(request, timeout=TIMEOUT_S) as response:
            data = json.load(response)
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"HTTP {exc.code}") from None
    except Exception as exc:
        raise RuntimeError(f"{type(exc).__name__}: {str(exc).replace(token, '***')}") from None
    chats: list[str] = []
    for update in data.get("result", []) if isinstance(data, dict) else []:
        if not isinstance(update, dict):
            continue
        for kind in ("message", "channel_post", "my_chat_member"):
            chat = (update.get(kind) or {}).get("chat") if isinstance(update.get(kind), dict) \
                else None
            if isinstance(chat, dict) and "id" in chat and str(chat["id"]) not in chats:
                chats.append(str(chat["id"]))
    return chats


class Uploads:
    """Receives photos sent to the Telegram bot from the configured chats (ADR 0044)."""

    def __init__(self, state_file: Path,
                 settings: Callable[[], tuple[bool, str, list[str], str]],
                 store: Callable[[str, Any, int], tuple[str, str]],
                 opener: Callable[..., Any] = urllib.request.urlopen) -> None:
        self.state_file = state_file
        self.settings = settings
        self.store = store
        self.opener = opener
        self.offset = self._load_offset()
        self._tries: dict[int, int] = {}  # update id -> failed downloads of its photo
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def _load_offset(self) -> int | None:
        try:
            data = json.loads(self.state_file.read_text())
            value = data.get("offset") if isinstance(data, dict) else None
            return int(value) if isinstance(value, int) and value >= 0 else None
        except (OSError, ValueError, TypeError):
            return None

    def _save_offset(self) -> None:
        if self.offset is None:
            return
        tmp = self.state_file.with_suffix(".tmp")
        try:
            tmp.write_text(json.dumps({"offset": self.offset}))
            tmp.replace(self.state_file)
        except OSError as exc:
            log.warning("telegram uploads: cannot write state: %s", exc)

    @staticmethod
    def _url(method: str, token: str, params: dict[str, Any] | None = None) -> str:
        url = f"{API}/bot{token}/{method}"
        return f"{url}?{urllib.parse.urlencode(params)}" if params else url

    def _get_json(self, url: str, token: str) -> dict[str, Any]:
        try:
            with self.opener(urllib.request.Request(url), timeout=TIMEOUT_S) as response:
                data = json.load(response)
        except Exception as exc:
            raise RuntimeError(type(exc).__name__) from None
        if not isinstance(data, dict) or not data.get("ok"):
            raise RuntimeError("telegram answer was not ok")
        return data

    def poll_once(self) -> int:
        """Process pending updates; returns how many photos were saved."""
        on, token, chats, _name = self.settings()
        if not (on and token and chats):
            return 0
        allowed = {str(c).strip().lower() for c in chats}
        params: dict[str, Any] = {"timeout": 0}
        if self.offset is not None:
            params["offset"] = self.offset + 1
        saved = 0
        try:
            data = self._get_json(self._url("getUpdates", token, params), token)
        except RuntimeError as exc:
            log.warning("telegram uploads: %s", exc)
            return 0
        updates = data.get("result")
        if not isinstance(updates, list):
            return 0
        for update in updates:
            if not isinstance(update, dict):
                continue
            update_id = update.get("update_id")
            before = self.offset
            if isinstance(update_id, int) and not isinstance(update_id, bool) and (
                    self.offset is None or update_id > self.offset):
                self.offset = update_id
            message = update.get("message") or update.get("channel_post")
            if not isinstance(message, dict):
                continue
            chat = message.get("chat")
            if not isinstance(chat, dict):
                continue
            cid = str(chat.get("id", "")).strip().lower()
            username = str(chat.get("username", "")).strip().lower()
            if cid not in allowed and (not username or f"@{username}" not in allowed):
                continue
            photos = message.get("photo")
            if not isinstance(photos, list) or not photos:
                continue
            candidates = [p for p in photos if isinstance(p, dict) and p.get("file_id")]
            if not candidates:
                continue
            best = max(candidates, key=lambda p: (
                int(p.get("file_size") or 0),
                int(p.get("width") or 0) * int(p.get("height") or 0)))
            try:
                info = self._get_json(
                    self._url("getFile", token, {"file_id": str(best["file_id"])}), token)
                result = info.get("result")
                file_path = result.get("file_path") if isinstance(result, dict) else None
                if not isinstance(file_path, str) or not file_path:
                    continue
                with self.opener(
                        urllib.request.Request(f"{FILE_API}/bot{token}/{file_path}"),
                        timeout=TIMEOUT_S) as response, \
                        tempfile.SpooledTemporaryFile(max_size=1024 * 1024) as tmp:
                    size = 0
                    while chunk := response.read(64 * 1024):
                        tmp.write(chunk)
                        size += len(chunk)
                    if not size:
                        continue
                    tmp.seek(0)
                    stamp = datetime.fromtimestamp(
                        int(message.get("date") or time.time()), UTC
                    ).strftime("%Y%m%d-%H%M%S")
                    _stored, error = self.store(f"telegram-{stamp}.jpg", tmp, size)
                    if not error:
                        saved += 1
            except Exception as exc:
                log.warning("telegram uploads: %s", type(exc).__name__)
                # keep the photo for the next poll (Telegram keeps it for 24 h), but do
                # not let one photo that always fails block all later ones
                if isinstance(update_id, int) and self.offset == update_id:
                    tries = self._tries.get(update_id, 0) + 1
                    if tries < UPLOAD_TRIES:
                        self._tries = {update_id: tries}
                        self.offset = before
                        break
                self._tries = {}
        if updates:
            self._save_offset()
        return saved

    def start(self) -> threading.Thread:
        def loop() -> None:
            while not self._stop.is_set():
                try:
                    self.poll_once()
                except Exception:  # never let the uploader die
                    log.exception("telegram uploads")
                self._stop.wait(UPLOAD_POLL_S)

        self._thread = threading.Thread(target=loop, name="telegram-uploads", daemon=True)
        self._thread.start()
        return self._thread

    def stop(self) -> None:
        self._stop.set()


class Notifier:
    """Queue of messages and the last state of each thing that is watched."""

    def __init__(self, settings: Callable[[], tuple[bool, str, list[str], str]]) -> None:
        # settings() -> (switched on, token, chat ids, name of this frame)
        self.settings = settings
        self._queue: queue.Queue[tuple[str, str]] = queue.Queue(maxsize=50)
        self._states: dict[str, str] = {}
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None

    def enabled(self) -> bool:
        on, token, chats, _ = self.settings()
        return on and bool(token) and bool(chats)

    def post(self, status: str, message: str) -> None:
        """Send later, in the sender thread; never blocks."""
        if not self.enabled():
            return
        try:
            self._queue.put_nowait((status, message))
        except queue.Full:
            log.warning("notify: queue full, message dropped")

    def change(self, key: str, status: str, message: str) -> bool:
        """``status`` "ok" or a problem ("warn", "error") of ``key``. Sends a problem
        when it starts or gets worse and ok when the problem ends; True if it sent."""
        with self._lock:
            before = self._states.get(key, "ok")
            self._states[key] = status
        if status == before:
            return False
        self.post(status, message)
        return True

    def forget(self, key: str) -> None:
        with self._lock:
            self._states.pop(key, None)

    def send_now(self, status: str, message: str) -> bool:
        """Send at once, in the calling thread (before the server stops); never raises."""
        on, token, chats, name = self.settings()
        if not (on and token and chats):
            return False
        try:
            send(token, chats, format_message(status, message, name))
        except Exception as exc:  # the text holds no token (send removes it)
            log.warning("notify: %s", exc)
            return False
        return True

    def test(self) -> str | None:
        """Send a test message now; returns None or the error text."""
        on, token, chats, name = self.settings()
        if not token or not chats:
            return "missing"
        try:
            send(token, chats, format_message("info", "Test message: notifications work.",
                                              name))
        except Exception as exc:
            return str(exc).replace(token, "***") if token else str(exc)
        return None

    def start(self) -> threading.Thread:
        def loop() -> None:
            while True:
                status, message = self._queue.get()
                on, token, chats, name = self.settings()
                if not (on and token and chats):
                    continue
                try:
                    send(token, chats, format_message(status, message, name))
                except Exception as exc:  # the text holds no token (send removes it)
                    log.warning("notify: %s", exc)

        self._thread = threading.Thread(target=loop, name="notify", daemon=True)
        self._thread.start()
        return self._thread


class Watcher:
    """Looks once a minute at the things that a sync cannot report itself."""

    def __init__(self, notifier: Notifier, state_file: Path,
                 disk: Callable[[], dict[str, int] | None],
                 display_up: Callable[[], bool],
                 update_state: Callable[[], dict[str, Any]],
                 update_version: Callable[[], str | None], current: str,
                 on_event: Callable[[str, str, dict[str, Any]], None] | None = None) -> None:
        self.notifier = notifier
        self.on_event = on_event  # (kind, level, data) for Settings › System › Logs
        self.state_file = state_file
        self.disk = disk
        self.display_up = display_up
        self.update_state = update_state
        self.update_version = update_version  # the version of the last attempt
        self.current = current
        self._display_misses = 0
        self._stop = threading.Event()

    def _seen_update(self) -> str | None:
        try:
            data = json.loads(self.state_file.read_text())
        except (OSError, ValueError):
            return None
        return data.get("update_run") if isinstance(data, dict) else None

    def _note_update(self, run: str) -> None:
        tmp = self.state_file.with_suffix(".tmp")
        try:
            tmp.write_text(json.dumps({"update_run": run}))
            tmp.replace(self.state_file)
        except OSError as exc:
            log.warning("notify: cannot write %s: %s", self.state_file, exc)

    def check(self, now: datetime | None = None) -> None:
        from pishow import system

        now = now or datetime.now(UTC)
        disk = self.disk()
        if disk is not None:
            if system.disk_low(disk):
                free_mb = disk.get("free", 0) // 1024**2
                if self.notifier.change(
                        "disk", "warn",
                        f"SD card almost full: {free_mb} MB free."):
                    self._event("disk_low", "warn", mb=free_mb)
            elif self.notifier.change("disk", "ok",
                                      "SD card has enough free space again."):
                self._event("disk_ok", "ok")
        if self.display_up():
            self._display_misses = 0
            if self.notifier.change("display", "ok", "The display works again."):
                self._event("display_ok", "ok")
        else:
            self._display_misses += 1
            if self._display_misses >= DISPLAY_DOWN_CHECKS and self.notifier.change(
                    "display", "error",
                    "The display process does not answer. The screen shows no pictures."):
                self._event("display_down", "error")
        self._check_update(now)

    def _check_update(self, now: datetime) -> None:
        state = self.update_state()
        run, result = state.get("last_run"), state.get("last_result")
        if state.get("running") or not run or not result or run == self._seen_update():
            return
        self._note_update(run)
        try:
            finished = datetime.fromisoformat(run)
        except ValueError:
            return
        if now - finished > UPDATE_RECENT:
            return
        version = self.update_version() or "the new version"
        if result == "ok":  # this process runs the new version
            self.notifier.post("ok", f"Updated to pishow {self.current}.")
            self._event("update_ok", "ok", version=self.current)
        elif result == "rolled back":
            self.notifier.post("warn", f"Update to pishow {version} failed. The previous "
                                       "version runs again.")
            self._event("update_rolled_back", "warn", version=version)
        else:
            self.notifier.post("error", f"Update to pishow {version} failed. The update "
                                        "log on the System page shows the cause.")
            self._event("update_failed", "error", version=version)

    def _event(self, kind: str, level: str, **data: Any) -> None:
        if self.on_event is not None:
            try:
                self.on_event(kind, level, data)
            except Exception:
                log.exception("notify watcher: event %s", kind)

    def start(self) -> threading.Thread:
        def loop() -> None:
            while not self._stop.wait(WATCH_S):
                try:
                    self.check()
                except Exception:  # never let the watcher die
                    log.exception("notify watcher")

        thread = threading.Thread(target=loop, name="notify-watch", daemon=True)
        thread.start()
        return thread

    def stop(self) -> None:
        self._stop.set()
