# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""WLAN of the frame (ADR 0016): state for the web page and the display, and the calls
of the root helper ``pishow-wifi`` through sudo.

Reading needs no rights: nmcli shows networks and connections to every user, and the
helper publishes the setup network (name, password) in /var/lib/pishow-wifi/public.
Changing anything goes through the helper, which checks every input itself.
"""

from __future__ import annotations

import json
import logging
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pishow import system

log = logging.getLogger(__name__)

HELPER = "/usr/local/sbin/pishow-wifi"
PUBLIC = Path("/var/lib/pishow-wifi/public")
AP_NAME = "pishow-setup"
MAX_NETWORKS = 3  # saved WLANs; the helper tries them in this order before the setup network


@dataclass
class Network:
    ssid: str
    signal: int
    secured: bool


@dataclass
class State:
    available: bool = False
    device: bool = False
    connected_ssid: str = ""
    ap: dict[str, Any] = field(default_factory=dict)  # active, ssid, password, address
    fallback: bool = True
    networks: list[Network] = field(default_factory=list)
    saved: list[str] = field(default_factory=list)  # the one tried first first
    # connection name -> network name (SSID); netplan names them "netplan-wlan0-<SSID>"
    ssids: dict[str, str] = field(default_factory=dict)
    result: tuple[str, str, str] | None = None  # ok|failed, time (UTC), ssid


def split_terse(line: str) -> list[str]:
    """Fields of an ``nmcli -t`` line: ':' separates, '\\:' and '\\\\' are escaped."""
    out, cur, i = [], [], 0
    while i < len(line):
        ch = line[i]
        if ch == "\\" and i + 1 < len(line):
            cur.append(line[i + 1])
            i += 2
            continue
        if ch == ":":
            out.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
        i += 1
    out.append("".join(cur))
    return out


def parse_networks(text: str) -> list[Network]:
    """Lines of ``nmcli -t -f SSID,SIGNAL,SECURITY device wifi list``, strongest first,
    each name once, without hidden networks and the frame's own setup network."""
    best: dict[str, Network] = {}
    for line in text.splitlines():
        parts = split_terse(line)
        if len(parts) < 3 or not parts[0] or parts[0].startswith("pishow-"):
            continue
        try:
            signal = int(parts[1])
        except ValueError:
            signal = 0
        net = Network(parts[0], signal, parts[2] not in ("", "--"))
        if parts[0] not in best or best[parts[0]].signal < signal:
            best[parts[0]] = net
    return sorted(best.values(), key=lambda n: -n.signal)


def _nmcli(*args: str) -> str:
    result = system.run(["nmcli", "-t", *args], timeout=15)
    return result.stdout if result is not None and result.returncode == 0 else ""


def _read(name: str) -> str:
    try:
        return (PUBLIC / name).read_text()
    except OSError:
        return ""


def ap_state() -> dict[str, Any]:
    """The setup network as the helper published it ({} when it never ran)."""
    try:
        data = json.loads(_read("ap") or "{}")
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def ssid_of(name: str) -> str:
    """The network name in a connection name, when nmcli does not tell it."""
    return re.sub(r"^netplan-[^-]+-", "", name) or name


def state() -> State:
    st = State(available=shutil.which("nmcli") is not None and Path(HELPER).exists())
    if not st.available:
        return st
    devices = [split_terse(ln) for ln in _nmcli("-f", "DEVICE,TYPE", "device").splitlines()]
    st.device = any(len(d) > 1 and d[1] == "wifi" for d in devices)
    st.ap = ap_state()
    st.fallback = _read("fallback").strip() != "off"
    for line in _nmcli("-f", "ACTIVE,SSID", "device", "wifi").splitlines():
        parts = split_terse(line)
        if len(parts) > 1 and parts[0] == "yes" and parts[1] != st.ap.get("ssid"):
            st.connected_ssid = parts[1]
    listing = _read("networks") if st.ap.get("active") else _nmcli(
        "-f", "SSID,SIGNAL,SECURITY", "device", "wifi", "list")
    st.networks = parse_networks(listing)
    saved = []
    for line in _nmcli("-f", "NAME,TYPE,AUTOCONNECT-PRIORITY", "connection",
                       "show").splitlines():
        parts = split_terse(line)
        if len(parts) > 1 and parts[1] == "802-11-wireless" and parts[0] != AP_NAME:
            try:
                priority = int(parts[2]) if len(parts) > 2 else 0
            except ValueError:
                priority = 0
            saved.append((-priority, len(saved), parts[0]))
    st.saved = [name for _p, _i, name in sorted(saved)]
    for name in st.saved:
        ssid = _nmcli("-g", "802-11-wireless.ssid", "connection", "show", name).strip()
        st.ssids[name] = ssid or ssid_of(name)
    lines = _read("result").splitlines()
    if len(lines) >= 3 and lines[0] in ("ok", "failed"):
        st.result = (lines[0], lines[1], lines[2])
    return st


def _helper(*args: str, stdin: str = "") -> tuple[bool, str]:
    try:
        result = subprocess.run(["sudo", "-n", HELPER, *args], input=stdin,
                                capture_output=True, text=True, timeout=60, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)
    if result.returncode != 0:
        message = result.stderr.strip().removeprefix("pishow-wifi: ")
        log.warning("pishow-wifi %s: %s", args[0], message)
        return False, message
    return True, result.stdout.strip()


def scan() -> tuple[bool, str]:
    return _helper("scan")


def _network(command: str, ssid: str, password: str, hidden: bool) -> tuple[bool, str]:
    """``connect`` or ``add``: the network goes to the helper on stdin, one line each."""
    if "\n" in ssid or "\n" in password:
        return False, "invalid input"
    return _helper(command, stdin=f"{ssid}\n{password}\n{int(hidden)}\n")


def connect(ssid: str, password: str, hidden: bool) -> tuple[bool, str]:
    return _network("connect", ssid, password, hidden)


def add(ssid: str, password: str, hidden: bool) -> tuple[bool, str]:
    """Save a network without joining it now."""
    return _network("add", ssid, password, hidden)


def order(names: list[str]) -> tuple[bool, str]:
    """The order in which the saved networks are tried (first: highest priority)."""
    if any("\n" in n for n in names) or len(names) > MAX_NETWORKS:
        return False, "invalid input"
    return _helper("order", stdin="".join(f"{n}\n" for n in names))


def move_up(saved: list[str], name: str) -> list[str]:
    """``saved`` with ``name`` one place earlier."""
    out = list(saved)
    i = out.index(name) if name in out else 0
    if i > 0:
        out[i - 1], out[i] = out[i], out[i - 1]
    return out


def forget(name: str) -> tuple[bool, str]:
    if "\n" in name:
        return False, "invalid input"
    return _helper("forget", stdin=f"{name}\n")


def set_fallback(on: bool) -> tuple[bool, str]:
    return _helper("fallback", "on" if on else "off")


def qr_text(ssid: str, password: str) -> str:
    """The text of a WLAN QR code (phones join the network when they scan it)."""

    def esc(value: str) -> str:
        return "".join("\\" + c if c in '\\;,:"' else c for c in value)

    kind = "WPA" if password else "nopass"
    return f"WIFI:T:{kind};S:{esc(ssid)};P:{esc(password)};;"
