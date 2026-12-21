# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""Update check (reschcloud project standard, section 4): tells the web interface
whether a newer pishow release exists. The server calls ``start(VERSION)`` once; pages
read ``available()``. Self-updates (selfupdate.py) use the same answer.

- asks https://api.github.com/repos/<repo>/releases/latest at most once every 24 hours
- sends nothing except standard headers and "User-Agent: pishow/<version>"
- silent when offline; keeps the last result
- off with PISHOW_UPDATE_CHECK=false or the setting ``system.update_check``
- versions that are not X.Y.Z (a checkout with a changed version) never check
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass

REPOSITORY = "reschcloud/pishow"
ENV_SWITCH = "PISHOW_UPDATE_CHECK"
UPDATE_COMMAND = (
    f"curl -fsSL https://github.com/{REPOSITORY}/releases/latest/download/install.sh"
    " | sudo sh"
)
INTERVAL_S = 24 * 60 * 60
TIMEOUT_S = 5

log = logging.getLogger(__name__)
_VERSION = re.compile(r"v?(\d+)\.(\d+)\.(\d+)")


@dataclass(frozen=True)
class Release:
    version: str        # "1.4.0"
    url: str            # release page with the notes
    command: str = UPDATE_COMMAND


_lock = threading.Lock()
_latest: Release | None = None
_checked_at: float = 0.0


def parse(version: str) -> tuple[int, int, int] | None:
    m = _VERSION.fullmatch(version.strip())
    return (int(m[1]), int(m[2]), int(m[3])) if m else None


def env_enabled() -> bool:
    return os.environ.get(ENV_SWITCH, "true").strip().lower() not in {"0", "false", "no", "off"}


def check_now(current: str) -> Release | None:
    """Ask GitHub now. Returns the newer release or None; raises nothing."""
    global _latest, _checked_at
    if parse(current) is None:
        return None
    request = urllib.request.Request(
        f"https://api.github.com/repos/{REPOSITORY}/releases/latest",
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"{REPOSITORY.split('/')[1]}/{current}",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:
            payload = json.load(response)
    except Exception as exc:  # offline, rate limit, bad JSON: stay silent
        log.debug("update check failed: %s", exc)
        return available(current)
    tag = payload.get("tag_name") if isinstance(payload, dict) else None
    latest = parse(tag) if isinstance(tag, str) else None
    with _lock:
        _checked_at = time.time()
        if latest is not None:
            _latest = Release(".".join(map(str, latest)), str(payload.get("html_url", "")))
    return available(current)


def available(current: str) -> Release | None:
    """The newer release found by the last check, if any (no network access)."""
    with _lock:
        release = _latest
    mine = parse(current)
    if release is None or mine is None:
        return None
    return release if parse(release.version) > mine else None  # type: ignore[operator]


def start(current: str, enabled: Callable[[], bool] = env_enabled) -> threading.Thread | None:
    """Check in a daemon thread now and then every 24 hours while ``enabled()``."""
    if parse(current) is None:
        return None

    def loop() -> None:
        while True:
            if enabled() and time.time() - _checked_at >= INTERVAL_S:
                check_now(current)
            time.sleep(60 * 60)

    thread = threading.Thread(target=loop, name="update-check", daemon=True)
    thread.start()
    return thread
