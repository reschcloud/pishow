# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""Factory reset (ADR 0074).

The server only leaves a mark in the data folder and restarts the Pi. At the next start
the first of the two processes deletes the configuration, the credentials and everything
in the data folder before it opens the database; the other one waits on a lock and finds
the work done. Then the frame starts as after the installation: the shipped pictures in
uploads, no admin password (the web interface asks for one).
"""

from __future__ import annotations

import contextlib
import fcntl
import logging
import os
import shutil
import time
from pathlib import Path

from pishow import config as config_mod
from pishow.paths import Paths

log = logging.getLogger(__name__)

MARK = "factory-reset"
LOCK = ".factory-reset.lock"
BACKUP_VALID_S = 3600  # a settings backup this recent allows the reset


def mark(paths: Paths) -> Path:
    return paths.data_dir / MARK


def request(paths: Paths) -> None:
    """Leave the mark; the reset happens at the next start of a pishow process."""
    paths.data_dir.mkdir(parents=True, exist_ok=True)
    with mark(paths).open("w") as fh:
        fh.write(f"{int(time.time())}\n")
        fh.flush()
        os.fsync(fh.fileno())


def apply_pending(paths: Paths) -> bool:
    """Do a requested reset; True if this call did it. Call before anything opens the
    database or reads the configuration."""
    if not mark(paths).exists():
        return False
    with (paths.data_dir / LOCK).open("w") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)  # the other process waits here
        if not mark(paths).exists():
            return False
        wipe(paths)
        mark(paths).unlink(missing_ok=True)
    log.warning("factory reset: configuration, credentials and data deleted")
    return True


def wipe(paths: Paths) -> None:
    from pishow.cache import DRIVE_FOLDER

    cfg = config_mod.load(paths.config_file)
    if cfg.system.cache_dir:  # the cache on a USB drive: only pishow's own folder
        shutil.rmtree(Path(cfg.system.cache_dir) / DRIVE_FOLDER, ignore_errors=True)
    for path in (paths.config_file, paths.credentials_file):
        path.unlink(missing_ok=True)
    for child in paths.data_dir.iterdir():
        if child.name in (MARK, LOCK):
            continue
        if child.is_dir() and not child.is_symlink():
            shutil.rmtree(child, ignore_errors=True)
        else:
            with contextlib.suppress(OSError):
                child.unlink()
