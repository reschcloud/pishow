# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""A USB drive as the cache drive (ADR 0024).

Listing needs no root (``lsblk``). Erasing a drive and unmounting it go through the root
helper ``/usr/local/sbin/pishow-usb`` (fixed sudoers lines), which checks the drive
again. The drive gets one ext4 partition with the label ``pishow-cache``; systemd mounts
it below ``/media/pishow-cache`` whenever it is plugged in (install.sh).
"""

from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger(__name__)

HELPER = "/usr/local/sbin/pishow-usb"
LABEL = "pishow-cache"
MOUNT_POINT = Path("/media/pishow-cache")
FORMAT_TIMEOUT_S = 600
# exit codes of pishow-usb -> error names (locales: usb_err_<name>)
ERRORS = {2: "invalid", 3: "not_usb", 4: "system", 5: "in_use", 6: "other_cache",
          7: "too_small", 8: "failed"}


@dataclass
class Drive:
    name: str  # sda
    size: int  # bytes
    vendor: str = ""
    model: str = ""
    is_cache: bool = False  # has the partition with our label
    mounted: bool = False  # the cache partition is mounted at MOUNT_POINT
    used_at: list[str] = field(default_factory=list)  # other mount points: in use

    @property
    def title(self) -> str:
        """What a person reads on the drive: maker and model, without codes."""
        words = " ".join(f"{self.vendor} {self.model}".replace("_", " ").split())
        return words if re.search(r"[A-Za-z]{2}", words) else ""

    @property
    def size_gb(self) -> int:
        """Size as printed on the drive (decimal GB, at least 1)."""
        return max(1, round(self.size / 1e9))


def _flag(value: object) -> bool:
    return value in (True, 1, "1", "true")


def parse_lsblk(text: str, system_disks: set[str]) -> list[Drive]:
    try:
        data = json.loads(text or "{}")
    except ValueError:
        return []
    out = []
    for dev in data.get("blockdevices", []) if isinstance(data, dict) else []:
        if not isinstance(dev, dict) or dev.get("type") != "disk":
            continue
        if dev.get("tran") != "usb" or dev.get("name") in system_disks:
            continue
        try:
            size = int(dev.get("size") or 0)
        except (TypeError, ValueError):
            size = 0
        if size <= 0:  # card reader without a card
            continue
        drive = Drive(str(dev["name"]), size, str(dev.get("vendor") or "").strip(),
                      str(dev.get("model") or "").strip())
        for part in [dev, *(dev.get("children") or [])]:
            point = part.get("mountpoint")
            if part.get("label") == LABEL:
                drive.is_cache = True
                drive.mounted = drive.mounted or point == str(MOUNT_POINT)
            if point and point != str(MOUNT_POINT):
                drive.used_at.append(str(point))
        out.append(drive)
    return out


def _system_disks() -> set[str]:
    disks = set()
    for point in ("/", "/boot", "/boot/firmware"):
        try:
            src = subprocess.run(["findmnt", "-no", "SOURCE", point], capture_output=True,
                                 text=True, timeout=5, check=False).stdout.strip()
            if src.startswith("/dev/"):
                parent = subprocess.run(["lsblk", "-no", "PKNAME", src], capture_output=True,
                                        text=True, timeout=5, check=False).stdout.split()
                disks.update(parent[:1])
        except (OSError, subprocess.SubprocessError):
            pass
    return disks


def drives() -> list[Drive]:
    """USB drives that are connected now (not the disk the system runs from)."""
    try:
        result = subprocess.run(
            ["lsblk", "-J", "-b", "-o", "NAME,TYPE,TRAN,SIZE,VENDOR,MODEL,LABEL,MOUNTPOINT"],
            capture_output=True, text=True, timeout=10, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        log.warning("lsblk: %s", type(exc).__name__)  # a hanging drive blocks lsblk
        return []
    if result.returncode != 0:
        log.warning("lsblk: exit %d: %s", result.returncode, result.stderr.strip()[:200])
    return parse_lsblk(result.stdout, _system_disks())


def available() -> bool:
    """Installed by install.sh (helper and sudoers rule)."""
    return Path(HELPER).exists()


def mounted() -> bool:
    return os.path.ismount(MOUNT_POINT)


def _helper(*args: str, timeout: float) -> str | None:
    """Run the helper through sudo; None or the error name."""
    try:
        result = subprocess.run(["sudo", "-n", HELPER, *args], capture_output=True,
                                text=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired:
        return "failed"
    except OSError:
        return "unavailable"
    if result.returncode != 0:
        log.error("pishow-usb %s: %s", args[0], result.stderr.strip())
        return ERRORS.get(result.returncode, "failed")
    return None


def format_drive(name: str) -> str | None:
    """Erase the drive ``name`` and make it the cache drive; None or the error name."""
    if not re.fullmatch(r"sd[a-z]{1,2}", name):
        return "invalid"
    return _helper("format", name, timeout=FORMAT_TIMEOUT_S)


def eject() -> str | None:
    return _helper("eject", timeout=120)


def mount() -> str | None:
    """Use the connected cache drive again after it was ejected."""
    error = _helper("mount", timeout=600)  # fsck of a large drive: up to 2 × 240 s
    return "mount_failed" if error == "failed" else error


# ---------------------------------------------------------------------------- keeper
KEEP_S = 60  # how often the server looks whether the cache drive needs mounting again
RETRY_S = 600  # after a failed try
LABEL_DEVICE = Path("/dev/disk/by-label") / LABEL


def ejected_flag(data_dir: Path) -> Path:
    """Exists after "Eject" until the drive is pulled out: then the frame leaves it alone."""
    return data_dir / "usb-ejected"


class Keeper:
    """The cache prefers the USB drive (ADR 0024): when the drive is plugged in but not
    mounted (a failed mount at boot, a short power loss of the port), the server mounts it
    again with the helper. The card holds the cache only meanwhile."""

    def __init__(self, data_dir: Path, cache_dir: Callable[[], str]) -> None:
        self.data_dir = data_dir
        self.cache_dir = cache_dir
        self._stop = threading.Event()
        self._next_try = 0.0

    def check(self, now: float | None = None) -> str | None:
        """One look; the result of a mount when it tried one."""
        now = time.monotonic() if now is None else now
        flag = ejected_flag(self.data_dir)
        if not LABEL_DEVICE.exists():
            flag.unlink(missing_ok=True)  # pulled out: the next drive counts again
            return None
        if (self.cache_dir() != str(MOUNT_POINT) or flag.exists() or mounted()
                or not available() or now < self._next_try):
            return None
        error = mount()
        if error:
            self._next_try = now + RETRY_S
            log.warning("USB cache drive: mount failed (%s); next try in %d s", error, RETRY_S)
        else:
            log.info("USB cache drive mounted again")
        return error or "ok"

    def start(self) -> threading.Thread:
        def loop() -> None:
            while not self._stop.wait(KEEP_S):
                try:
                    self.check()
                except Exception:  # never let the keeper die
                    log.exception("usb keeper")

        thread = threading.Thread(target=loop, name="usb-keeper", daemon=True)
        thread.start()
        return thread

    def stop(self) -> None:
        self._stop.set()
