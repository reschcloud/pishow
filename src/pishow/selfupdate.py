# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""pishow updates itself: by a button in the web interface or by itself in a time window
(ADR 0010).

The server never installs anything. It asks systemd (through one fixed sudoers rule) to
start ``pishow-update.service``, a root oneshot unit from install.sh that downloads the
latest ``install.sh`` and runs it with ``--unattended``. The unit runs outside the
server's cgroup, so it survives the restart of pishow-server that the update causes, and
writes its output to ``/var/log/pishow-update.log`` (root:pishow, 0640). Its last line
says how it ended (``pishow-self-update: ok|failed|rolled back``).
"""

from __future__ import annotations

import contextlib
import json
import logging
import shutil
import threading
from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from pishow import schedule, system, updatecheck
from pishow.config import Config
from pishow.system import run

log = logging.getLogger(__name__)

HELPER = "/usr/local/sbin/pishow-self-update"
UNIT = "pishow-update.service"
LOG = Path("/var/log/pishow-update.log")
RESULT_PREFIX = "pishow-self-update: "
RESULTS = ("ok", "failed", "rolled back")
LOG_LINES = 40
TICK_S = 5 * 60
# install.sh needs room for the wheel, a new venv and apt packages; with less it fails
# halfway (and an older release cannot even note the attempt, see ADR 0010)
NEED_FREE_BYTES = 300 * 1024**2


def available() -> bool:
    """Installed by install.sh (helper, unit and sudoers rule exist)."""
    return Path(HELPER).exists() and shutil.which("systemctl") is not None


def running() -> bool | None:
    """Whether the update unit runs; None when systemd did not answer (a busy Pi during
    the update: pip and apt can make systemctl slower than its timeout)."""
    result = run(["systemctl", "is-active", UNIT], timeout=10)
    if result is None or not result.stdout.strip():
        return None
    return result.stdout.strip() in ("activating", "active", "reloading")


def _started_without_result(lines: list[str]) -> bool:
    """The log says the last update started and has no result yet."""
    for line in reversed(lines):
        if line.startswith(RESULT_PREFIX):
            return line[len(RESULT_PREFIX):].startswith("started")
    return False


def start() -> bool:
    """Start the update unit through the sudoers rule; returns at once (``--no-block``)."""
    result = run(["sudo", "-n", "/usr/bin/systemctl", "start", "--no-block", UNIT], timeout=15)
    if result is None or result.returncode != 0:
        log.error("self-update: %s", result.stderr.strip() if result else "")
        return False
    return True


def _log_tail() -> tuple[list[str], str | None]:
    try:
        lines = LOG.read_text(errors="replace").splitlines()
        finished = datetime.fromtimestamp(LOG.stat().st_mtime, UTC).isoformat(timespec="seconds")
    except OSError:
        return [], None
    return lines[-LOG_LINES:], finished


def state() -> dict[str, Any]:
    """What the web interface and the API show about self-updates."""
    lines, finished = _log_tail()
    result = None
    for line in reversed(lines):
        if line.startswith(RESULT_PREFIX):
            word = line[len(RESULT_PREFIX):].split(" (")[0].strip()
            if word in RESULTS:
                result = word
                break
    is_running = running() if available() else False
    if is_running is None:
        # no answer from systemd: "not running" would make the page reload in the middle
        # of the update and land on a server that is just stopped; the log decides
        is_running = _started_without_result(lines)
    return {
        "available": available(),
        "running": is_running,
        "last_result": None if is_running else result,
        "last_run": finished if lines else None,
        "log": lines,
    }


def _local_date(stamp: object) -> date | None:
    """The local date of an ISO time with zone, or None."""
    try:
        return datetime.fromisoformat(str(stamp)).astimezone().date()
    except ValueError:
        return None


class AutoUpdater:
    """Starts the update by itself when a newer release is known and the clock is in the
    window. Never tries the same version twice by itself: after a failed update (rolled
    back) it waits for the next release or a click on "Update now"."""

    def __init__(self, data_dir: Path, config: Callable[[], Config], current: str,
                 on_start: Callable[[str], object] | None = None) -> None:
        self.attempts_file = data_dir / "self-update.json"
        self.on_start = on_start  # called with the version just before the update starts
        self.config = config
        self.current = current
        self._stop = threading.Event()
        self._wake = threading.Event()  # look now, not only every TICK_S

    def last_attempt(self) -> dict[str, Any] | None:
        with contextlib.suppress(OSError, ValueError):
            data = json.loads(self.attempts_file.read_text())
            if isinstance(data, dict):
                return data
        return None

    def record(self, version: str, trigger: str, start_failed: bool = False) -> bool:
        """Note the attempt; False if the card does not take it (full, read only).
        ``start_failed``: systemd did not start the update, nothing was installed."""
        data: dict[str, Any] = {"version": version, "trigger": trigger,
                                "at": datetime.now(UTC).isoformat(timespec="seconds")}
        if start_failed:
            data["start_failed"] = True
        tmp = self.attempts_file.with_suffix(".tmp")
        try:
            tmp.write_text(json.dumps(data))
            tmp.replace(self.attempts_file)
        except OSError as exc:
            log.error("self-update: cannot write %s: %s", self.attempts_file, exc)
            with contextlib.suppress(OSError):
                tmp.unlink(missing_ok=True)
            return False
        return True

    def enough_room(self) -> bool:
        try:
            free = shutil.disk_usage(self.attempts_file.parent).free
        except OSError:
            return True  # cannot tell: let install.sh decide
        if free < NEED_FREE_BYTES:
            log.warning("self-update: only %d MB free on the card, %d MB needed",
                        free // 1024**2, NEED_FREE_BYTES // 1024**2)
            return False
        return True

    def _notify_start(self, version: str) -> None:
        if self.on_start is not None:
            try:
                self.on_start(version)
            except Exception:  # a message must never stop the update
                log.exception("self-update: start notice failed")

    def due(self, now: datetime) -> updatecheck.Release | None:
        """The release to install now, or None. ``now`` is local time."""
        cfg = self.config().system
        if not (cfg.auto_update and cfg.update_check and updatecheck.env_enabled()):
            return None
        release = updatecheck.available(self.current)
        if release is None or not schedule.wanted_on(
                now.time(), cfg.update_from, cfg.update_until):
            return None
        last = self.last_attempt()
        if last and last.get("version") == release.version and not (
                last.get("start_failed") and _local_date(last.get("at")) != now.date()):
            return None
        # no answer from systemd (None) counts as running: never start a second update
        if not system.time_synchronized() or not available() or running() is not False:
            return None
        return release

    def install_now(self) -> str:
        """"Update now": install the newer release found by the update check. Returns
        ``started``, ``none`` (no newer release known), ``running``, ``unavailable`` (not
        installed with install.sh), ``disk_full`` (less than NEED_FREE_BYTES free) or
        ``failed``."""
        release = updatecheck.available(self.current)
        if release is None:
            return "none"
        if not available():
            return "unavailable"
        if running() is not False:
            return "running"
        if not self.enough_room():
            return "disk_full"
        log.info("self-update: installing pishow %s (by hand)", release.version)
        if not self.record(release.version, "manual"):
            return "disk_full"
        self._notify_start(release.version)
        if start():
            return "started"
        self.record(release.version, "manual", start_failed=True)
        return "failed"

    def tick(self, now: datetime | None = None) -> bool:
        release = self.due(now or datetime.now())
        if release is None:
            return False
        if not self.enough_room():
            return False
        log.info("self-update: installing pishow %s (time window)", release.version)
        # without the note the window would start the same update every 5 minutes
        if not self.record(release.version, "auto"):
            return False
        self._notify_start(release.version)
        if start():
            return True
        # nothing ran: the window of another day may try this version again
        self.record(release.version, "auto", start_failed=True)
        return False

    def start(self) -> threading.Thread:
        def loop() -> None:
            while True:
                self._wake.wait(TICK_S)
                self._wake.clear()
                if self._stop.is_set():
                    return
                try:
                    self.tick()
                except Exception:  # never let the scheduler die
                    log.exception("self-update check failed")

        thread = threading.Thread(target=loop, name="self-update", daemon=True)
        thread.start()
        return thread

    def wake(self) -> None:
        """Look at once (after "Check now"): a due update starts within seconds."""
        self._wake.set()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
