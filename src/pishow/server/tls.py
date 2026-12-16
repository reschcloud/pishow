# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""The self-signed certificate of the HTTPS listener (ADR 0014).

Settings, sign-in and the API token only travel over HTTPS. The Pi has no name a public
CA would sign, so pishow makes its own certificate with the openssl command line tool
(no compiled Python package needed) and keeps it for ten years. Browsers warn once; the
SHA-256 fingerprint in Settings › System lets the user check that it is the frame's.
"""

from __future__ import annotations

import hashlib
import logging
import os
import socket
import ssl
import subprocess
import tempfile
from pathlib import Path

from pishow import system
from pishow.paths import Paths

log = logging.getLogger(__name__)

DAYS = 3650
RENEW_BEFORE_S = 30 * 86400
AP_ADDRESS = "10.42.0.1"  # NetworkManager's address in its own access point (pishow-wifi)


def files(paths: Paths) -> tuple[Path, Path]:
    return paths.tls_dir / "cert.pem", paths.tls_dir / "key.pem"


def _names() -> list[str]:
    host = socket.gethostname() or "pishow"
    names = [f"DNS:{host}", f"DNS:{host}.local", "DNS:localhost", "IP:127.0.0.1",
             f"IP:{AP_ADDRESS}"]
    names += [f"IP:{addr}" for addr in system.ip_addresses() if f"IP:{addr}" not in names]
    return names


def _valid(cert: Path) -> bool:
    """The certificate is readable and valid for at least another 30 days."""
    try:
        result = subprocess.run(
            ["openssl", "x509", "-noout", "-checkend", str(RENEW_BEFORE_S), "-in", str(cert)],
            capture_output=True, timeout=30, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return cert.exists()  # no openssl now: keep using what is there
    return result.returncode == 0


def ensure(paths: Paths) -> tuple[Path, Path] | None:
    """Certificate and key, made on first use or before they expire; None without openssl."""
    cert, key = files(paths)
    if cert.exists() and key.exists() and _valid(cert):
        return cert, key
    paths.tls_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(paths.tls_dir, 0o700)
    host = socket.gethostname() or "pishow"
    with tempfile.TemporaryDirectory(dir=paths.tls_dir) as tmp:
        new_cert, new_key = Path(tmp) / "cert.pem", Path(tmp) / "key.pem"
        cmd = ["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt",
               "ec_paramgen_curve:prime256v1", "-nodes", "-days", str(DAYS),
               "-subj", f"/CN={host}/O=pishow", "-keyout", str(new_key), "-out", str(new_cert),
               "-addext", "subjectAltName=" + ",".join(_names()),
               "-addext", "basicConstraints=critical,CA:FALSE",
               "-addext", "extendedKeyUsage=serverAuth"]
        try:
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=60, check=False)
        except (OSError, subprocess.TimeoutExpired) as exc:
            log.warning("tls: openssl not usable (%s) – HTTPS is off", exc)
            return None
        if result.returncode != 0:
            log.warning("tls: openssl failed – HTTPS is off: %s", result.stderr.strip())
            return None
        os.chmod(new_key, 0o600)
        os.replace(new_key, key)
        os.replace(new_cert, cert)
    log.info("tls: new self-signed certificate for %s", host)
    return cert, key


def fingerprint(paths: Paths) -> str:
    """SHA-256 fingerprint of the certificate as browsers show it (AB:CD:…), or ""."""
    cert, _ = files(paths)
    try:
        der = ssl.PEM_cert_to_DER_cert(cert.read_text())
    except (OSError, ValueError):
        return ""
    digest = hashlib.sha256(der).hexdigest().upper()
    return ":".join(digest[i : i + 2] for i in range(0, len(digest), 2))
