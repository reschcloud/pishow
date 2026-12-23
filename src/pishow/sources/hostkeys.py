# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""Host keys of SFTP servers: trusted at the first connection, checked from then on
(ADR 0084).

One known_hosts file per server and port in ``known_hosts/`` beside rclone.conf. It holds
the keys of all types the server offers: rclone picks the type itself and refuses a server
whose key of that type is not in the file. Only an admin can make the frame forget a key.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import os
import re
import subprocess
import tempfile
from pathlib import Path

from pishow.config import Source

SCAN_TIMEOUT_S = 10
CHANGED = "host_key_changed"  # locale key err_host_key_changed
UNREADABLE = "host_key_unreadable"
_HOST = re.compile(r"[A-Za-z0-9_:%][A-Za-z0-9._:%-]*")


class HostKeyError(RuntimeError):
    pass


def known_hosts(src: Source, conf: Path) -> Path:
    """The file with the keys of this server; another address or port is another file."""
    name = re.sub(r"[^A-Za-z0-9.-]", "_", src.host)
    return conf.parent / "known_hosts" / f"{name}_{src.port or 22}"


def _scan(host: str, port: int) -> list[tuple[str, str]]:
    """(type, key) of every host key the server offers."""
    if not _HOST.fullmatch(host):  # ssh-keyscan would read lists and options
        return []
    try:
        result = subprocess.run(
            ["ssh-keyscan", "-T", str(SCAN_TIMEOUT_S), "-p", str(port), "--", host],
            capture_output=True, text=True, errors="replace", timeout=3 * SCAN_TIMEOUT_S,
            check=False)
    except (OSError, subprocess.TimeoutExpired):
        return []
    keys = []
    for line in result.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 3 and not line.startswith("#"):
            keys.append((parts[1], parts[2]))
    return keys


def ensure(src: Source, conf: Path) -> None:
    """Store the keys of the server if none are stored yet. Stored keys never change here."""
    if src.type != "sftp":
        return
    dest = known_hosts(src, conf)
    if dest.exists():
        return
    port = src.port or 22
    keys = _scan(src.host, port)
    if not keys:
        raise HostKeyError(UNREADABLE)
    pattern = src.host if port == 22 else f"[{src.host}]:{port}"
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=dest.parent, prefix=".new.")
    try:
        with os.fdopen(fd, "w") as fh:
            fh.writelines(f"{pattern} {kind} {key}\n" for kind, key in keys)
        os.replace(tmp, dest)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def forget(src: Source, conf: Path) -> None:
    known_hosts(src, conf).unlink(missing_ok=True)


def fingerprints(src: Source, conf: Path) -> list[tuple[str, str]]:
    """(type, SHA256 fingerprint) of the stored keys, as ``ssh-keygen -l`` shows them."""
    if src.type != "sftp":
        return []
    try:
        lines = known_hosts(src, conf).read_text().splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        parts = line.split()
        if len(parts) < 3:
            continue
        try:
            digest = hashlib.sha256(base64.b64decode(parts[2], validate=True)).digest()
        except (binascii.Error, ValueError):
            continue
        out.append((parts[1], "SHA256:" + base64.b64encode(digest).decode().rstrip("=")))
    return out


def explain(message: str) -> str:
    """rclone's error text, or the key of our own text when the host key is the reason."""
    return CHANGED if "knownhosts: key" in message else message
