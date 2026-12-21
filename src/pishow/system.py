# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""Everything that touches the Pi itself: power, HDMI-CEC, OS updates, systemd, system
information.

All functions degrade quietly on machines without the hardware (a laptop during
development, a Pi without CEC), because none of this may stop the slideshow.
"""

from __future__ import annotations

import contextlib
import logging
import os
import shutil
import socket
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------- systemd
def sd_notify(message: str) -> None:
    """READY=1, WATCHDOG=1, STATUS=… to systemd; no-op outside a systemd service."""
    address = os.environ.get("NOTIFY_SOCKET")
    if not address:
        return
    if address.startswith("@"):
        address = "\0" + address[1:]
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
            sock.connect(address)
            sock.sendall(message.encode())
    except OSError as exc:
        log.debug("sd_notify failed: %s", exc)


# ---------------------------------------------------------------------------- power
def run(args: list[str], timeout: float = 10) -> subprocess.CompletedProcess[str] | None:
    """Run a command and capture its output; None (and a warning) if it could not run
    or took longer than ``timeout``."""
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        log.warning("%s: %s", args[0], exc)
        return None


def power(action: str) -> bool:
    """``poweroff`` or ``reboot`` through the sudoers rule that install.sh creates."""
    if action not in ("poweroff", "reboot"):
        raise ValueError(action)
    result = run(["sudo", "-n", "/usr/bin/systemctl", action])
    if result is None or result.returncode != 0:
        log.error("%s failed: %s", action, result.stderr.strip() if result else "")
        return False
    return True


# ---------------------------------------------------------------------------- OS updates
AUTO_UPDATES_HELPER = "/usr/local/sbin/pishow-auto-updates"
UNATTENDED_STAMP = Path("/var/lib/apt/periodic/unattended-upgrades-stamp")


def _apt_value(key: str) -> str | None:
    """The effective value of an APT setting (all files in apt.conf.d), as apt sees it."""
    result = run(["apt-config", "shell", "V", key], timeout=10)
    if result is None or result.returncode != 0:
        return None
    # output: V='1'
    value = result.stdout.strip().partition("=")[2].strip("'\"")
    return value or None


def auto_updates() -> dict[str, Any]:
    """State of the automatic security updates (unattended-upgrades, ADR 0009)."""
    available = shutil.which("unattended-upgrade") is not None and Path(
        AUTO_UPDATES_HELPER).exists()
    enabled = False
    if shutil.which("apt-config"):
        lists = _apt_value("APT::Periodic::Update-Package-Lists")
        upgrade = _apt_value("APT::Periodic::Unattended-Upgrade")
        enabled = (lists or "0") not in ("0", "") and (upgrade or "0") not in ("0", "")
    last_run = None
    with contextlib.suppress(OSError):
        last_run = datetime.fromtimestamp(UNATTENDED_STAMP.stat().st_mtime, UTC).isoformat(
            timespec="seconds")
    return {"available": available, "enabled": enabled, "last_run": last_run}


def set_auto_updates(on: bool) -> bool:
    """Switch them through the sudoers rule that install.sh creates."""
    result = run(["sudo", "-n", AUTO_UPDATES_HELPER, "on" if on else "off"], timeout=30)
    if result is None or result.returncode != 0:
        log.error("auto updates: %s", result.stderr.strip() if result else "")
        return False
    return True


# ---------------------------------------------------------------------------- sleep
SLEEP_HELPER = "/usr/local/sbin/pishow-sleep"
POWER_STATE = Path("/sys/power/state")
WAKE_ALARM = Path("/sys/class/rtc/rtc0/wakealarm")


def suspend_available() -> bool:
    """Suspend to RAM with an RTC wake alarm (Raspberry Pi 5 family, ADR 0011), and the
    helper from install.sh."""
    try:
        states = POWER_STATE.read_text().split()
    except OSError:
        return False
    return "mem" in states and WAKE_ALARM.exists() and Path(SLEEP_HELPER).exists()


def suspend_for(seconds: int) -> bool:
    """Suspend now; the RTC wakes the Pi after ``seconds``. Through the sudoers rule."""
    result = run(["sudo", "-n", SLEEP_HELPER, str(int(seconds))], timeout=60)
    if result is None or result.returncode != 0:
        log.error("suspend: %s", result.stderr.strip() if result else "")
        return False
    return True


# ---------------------------------------------------------------------------- HDMI-CEC
def cec_available() -> bool:
    return Path("/dev/cec0").exists() and shutil.which("cec-ctl") is not None


def cec(on: bool) -> bool:
    """Switch the TV on (and make the Pi the active source) or to standby via HDMI-CEC."""
    if not cec_available():
        return False
    base = ["cec-ctl", "-d", "/dev/cec0"]
    # register as a playback device first; harmless if already registered
    run([*base, "--playback", "--osd-name", "pishow"], timeout=5)
    if on:
        ok = run([*base, "--to", "0", "--image-view-on"], timeout=5)
        run([*base, "--to", "0", "--active-source", "phys-addr=" + _phys_addr(base)], timeout=5)
    else:
        ok = run([*base, "--to", "0", "--standby"], timeout=5)
    return ok is not None and ok.returncode == 0


def _phys_addr(base: list[str]) -> str:
    result = run([*base], timeout=5)
    if result:
        for line in result.stdout.splitlines():
            if "Physical Address" in line:
                return line.split(":")[-1].strip()
    return "1.0.0.0"


# ---------------------------------------------------------------------------- framebuffer
def fb_blank(blank: bool) -> bool:
    """Put the monitor into power saving (DPMS) through the fbdev emulation of the KMS
    driver. Needs the udev rule from install.sh that lets the video group write it."""
    target = Path("/sys/class/graphics/fb0/blank")
    try:
        target.write_text("4" if blank else "0")
        return True
    except OSError as exc:
        log.debug("fb blank: %s", exc)
        return False


# ---------------------------------------------------------------------------- information
def _read(path: str) -> str | None:
    try:
        return Path(path).read_text().strip("\x00\n ")
    except OSError:
        return None


def time_synchronized() -> bool:
    """True once systemd-timesyncd has set the clock (a Pi has no battery-backed clock)."""
    if Path("/run/systemd/timesync/synchronized").exists():
        return True
    # no timesyncd (development machine, chrony, …): trust the clock
    return not Path("/run/systemd/timesync").exists()


# tunnels and virtual networks: their address is no way to the frame from the home network
VIRTUAL_IFACES = ("lo", "wg", "tun", "tap", "tailscale", "zt", "docker", "veth", "br-",
                  "virbr", "ppp", "nebula")


def parse_ip4(text: str) -> list[str]:
    """IPv4 addresses from ``ip -4 -o addr show scope global``, those of the home network
    first: Ethernet and Wi-Fi before tunnels (WireGuard, Tailscale) and bridges."""
    lan: list[str] = []
    other: list[str] = []
    for line in text.splitlines():
        parts = line.split()
        if "inet" not in parts or len(parts) < 2:
            continue
        iface = parts[1].rstrip(":").split("@")[0]
        addr = parts[parts.index("inet") + 1].split("/")[0]
        target = other if iface.startswith(VIRTUAL_IFACES) else lan
        if addr not in lan + other:
            target.append(addr)
    return lan + other


def ip_addresses() -> list[str]:
    """IPv4 addresses of the frame; the first one is the one for the QR code."""
    result = run(["ip", "-4", "-o", "addr", "show", "scope", "global"], timeout=3)
    if result and result.returncode == 0 and (found := parse_ip4(result.stdout)):
        return found
    addresses: list[str] = []  # without iproute2: the address of the default route
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("192.0.2.1", 9))  # TEST-NET; nothing is sent
            addresses.append(sock.getsockname()[0])
    except OSError:
        pass
    result = run(["hostname", "-I"], timeout=3)
    if result and result.returncode == 0:
        for addr in result.stdout.split():
            if addr not in addresses and ":" not in addr:
                addresses.append(addr)
    return addresses


def parse_ip6(text: str) -> list[str]:
    """Stable global IPv6 addresses from ``ip -6 -o addr show scope global``: no temporary
    (privacy), deprecated or tentative ones, which change or do not work yet."""
    out: list[str] = []
    for line in text.splitlines():
        parts = line.split()
        if "inet6" not in parts:
            continue
        flags = set(parts)
        if flags & {"temporary", "deprecated", "tentative", "dadfailed"}:
            continue
        addr = parts[parts.index("inet6") + 1].split("/")[0]
        if addr not in out:
            out.append(addr)
    return out


def ip6_addresses() -> list[str]:
    result = run(["ip", "-6", "-o", "addr", "show", "scope", "global"], timeout=3)
    return parse_ip6(result.stdout) if result and result.returncode == 0 else []


def disk_writes(data_dir: Path, sys_root: str = "/sys") -> int | None:
    """Bytes written to the partition of ``data_dir`` since boot (``/sys/dev/block/…/stat``,
    field 7: sectors of 512 bytes); None if unknown."""
    try:
        dev = os.stat(data_dir).st_dev
        stat = Path(sys_root, "dev/block", f"{os.major(dev)}:{os.minor(dev)}", "stat")
        return int(stat.read_text().split()[6]) * 512
    except (OSError, ValueError, IndexError):
        return None


def swap_written(vmstat: str = "/proc/vmstat", page: int = 4096) -> int:
    """Bytes swapped out since boot (``pswpout``, pages); 0 if unknown. On Pi OS the swap
    file is on the card, so these bytes are part of what the card gets written."""
    for line in (_read(vmstat) or "").splitlines():
        key, _, value = line.partition(" ")
        if key == "pswpout" and value.strip().isdigit():
            return int(value) * page
    return 0


def info(data_dir: Path) -> dict[str, Any]:
    temp = _read("/sys/class/thermal/thermal_zone0/temp")
    uptime = _read("/proc/uptime")
    try:
        disk = shutil.disk_usage(data_dir)
        disk_info = {"total": disk.total, "used": disk.used, "free": disk.free}
    except OSError:
        disk_info = None
    mem = {}
    for line in (_read("/proc/meminfo") or "").splitlines():
        key, _, rest = line.partition(":")
        if key in ("MemTotal", "MemAvailable"):
            mem[key] = int(rest.split()[0]) * 1024
    return {
        "hostname": socket.gethostname(),
        "model": _read("/proc/device-tree/model") or "",
        "addresses": ip_addresses(),
        "addresses6": ip6_addresses(),
        "cpu_temp_c": round(int(temp) / 1000, 1) if temp and temp.isdigit() else None,
        "uptime_s": int(float(uptime.split()[0])) if uptime else None,
        "disk": disk_info,
        "disk_written": disk_writes(data_dir),
        "swap_written": swap_written(),
        "memory": mem or None,
        "load": os.getloadavg()[0] if hasattr(os, "getloadavg") else None,
        "time_synchronized": time_synchronized(),
    }


DISK_LOW_BYTES = 1024**3
DISK_LOW_SHARE = 0.05


def disk_low(disk: dict[str, int] | None) -> bool:
    """Less than 1 GB or 5 % free: updates and new pictures may fail soon."""
    if not disk or not disk.get("total"):
        return False
    free = disk.get("free", 0)
    return free < DISK_LOW_BYTES or free < disk["total"] * DISK_LOW_SHARE
