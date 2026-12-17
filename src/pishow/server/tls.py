# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""The certificate of the HTTPS listener (ADR 0014, 0019).

Every page travels over HTTPS. The Pi has no name a public CA would sign, so pishow makes
its own certificate with the openssl command line tool (no compiled Python package
needed) and keeps it for ten years. Browsers warn once; the SHA-256 fingerprint in
Settings › System lets the user check that it is the frame's. An admin can upload an
own certificate and key instead (for a name in the home network or a home CA); then
pishow neither renews nor replaces it until the admin switches back.
"""

from __future__ import annotations

import hashlib
import logging
import os
import socket
import ssl
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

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
    names += [f"IP:{addr}" for addr in system.ip_addresses() + system.ip6_addresses()
              if f"IP:{addr}" not in names]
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


MAX_PEM = 64 * 1024


def custom_marker(paths: Paths) -> Path:
    return paths.tls_dir / "custom"


def is_custom(paths: Paths) -> bool:
    return custom_marker(paths).exists()


def _pair_ok(cert: Path, key: Path) -> bool:
    """Do certificate and key load together? (A power loss between the two renames, or an
    empty file, must not stop the web server.)"""
    try:
        ssl.create_default_context(ssl.Purpose.CLIENT_AUTH).load_cert_chain(
            str(cert), str(key), password="")
    except (OSError, ValueError, ssl.SSLError):
        return False
    return True


def _sync_replace(new: Path, target: Path) -> None:
    """Rename ``new`` onto ``target`` after its content is on the card."""
    with new.open("rb") as fh:
        os.fsync(fh.fileno())
    os.replace(new, target)


def _sync_dir(folder: Path) -> None:
    try:
        fd = os.open(folder, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def ensure(paths: Paths) -> tuple[Path, Path] | None:
    """Certificate and key, made on first use or before they expire; None without openssl.
    An uploaded certificate is used as it is, also after its end date (the page warns).
    A pair that does not load is replaced by a new self-signed one."""
    cert, key = files(paths)
    if is_custom(paths):
        if cert.exists() and key.exists() and _pair_ok(cert, key):
            if not _valid(cert):
                log.warning("tls: the uploaded certificate ends within 30 days or has ended")
            return cert, key
        log.warning("tls: the uploaded certificate does not load – back to the own one")
        custom_marker(paths).unlink(missing_ok=True)
    if cert.exists() and key.exists() and _valid(cert) and _pair_ok(cert, key):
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
        _sync_replace(new_key, key)
        _sync_replace(new_cert, cert)
    _sync_dir(paths.tls_dir)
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


def _pem_blocks(data: bytes) -> tuple[bytes, bytes]:
    """(certificates, private key) from PEM text that may hold both."""
    text = data.decode("ascii", errors="replace")
    certs, key, block, kind = [], [], [], ""
    for line in text.splitlines():
        if line.startswith("-----BEGIN "):
            kind = "key" if "PRIVATE KEY" in line else "cert" if "CERTIFICATE" in line else ""
            block = [line]
        elif line.startswith("-----END ") and block:
            block.append(line)
            (key if kind == "key" else certs if kind == "cert" else []).append("\n".join(block))
            block = []
        elif block:
            block.append(line)
    return ("\n".join(certs) + "\n").encode() if certs else b"", (
        ("\n".join(key[:1]) + "\n").encode() if key else b"")


def install_custom(paths: Paths, cert_data: bytes, key_data: bytes = b"") -> str:
    """Check and store an uploaded certificate (with its chain) and key. Returns "" or an
    error code: cert_missing, key_missing, cert_invalid, key_mismatch, cert_expired."""
    if len(cert_data) > MAX_PEM or len(key_data) > MAX_PEM:
        return "cert_invalid"
    certs, key_in_cert = _pem_blocks(cert_data)
    _, key = _pem_blocks(key_data) if key_data else (b"", b"")
    key = key or key_in_cert
    if not certs:
        return "cert_missing"
    if not key:
        return "key_missing"
    paths.tls_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(paths.tls_dir, 0o700)
    with tempfile.TemporaryDirectory(dir=paths.tls_dir) as tmp:
        new_cert, new_key = Path(tmp) / "cert.pem", Path(tmp) / "key.pem"
        new_cert.write_bytes(certs)
        fd = os.open(new_key, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as fh:
            fh.write(key)
        try:
            ssl.PEM_cert_to_DER_cert(certs.decode().split("-----END CERTIFICATE-----")[0]
                                     + "-----END CERTIFICATE-----\n")
        except (ValueError, UnicodeDecodeError):
            return "cert_invalid"
        try:  # the key must belong to the certificate (and must not need a password)
            ssl.create_default_context(ssl.Purpose.CLIENT_AUTH).load_cert_chain(
                str(new_cert), str(new_key), password="")
        except ssl.SSLError as exc:
            return "key_mismatch" if "KEY_VALUES_MISMATCH" in str(exc).upper() or (
                "mismatch" in str(exc).lower()) else "cert_invalid"
        except (OSError, ValueError):
            return "cert_invalid"
        ends = _end(new_cert)
        if ends is not None and ends < time.time():
            return "cert_expired"
        _sync_replace(new_key, files(paths)[1])
        _sync_replace(new_cert, files(paths)[0])
    custom_marker(paths).touch()
    _sync_dir(paths.tls_dir)
    log.info("tls: uploaded certificate in use")
    return ""


def remove_custom(paths: Paths) -> tuple[Path, Path] | None:
    """Back to the frame's own certificate (a new one is made)."""
    custom_marker(paths).unlink(missing_ok=True)
    for f in files(paths):
        f.unlink(missing_ok=True)
    return ensure(paths)


def _decoded(cert: Path) -> dict[str, Any]:
    try:  # the only way of the standard library to read a certificate file
        return ssl._ssl._test_decode_cert(str(cert))  # type: ignore[attr-defined]
    except Exception:
        return {}


def _end(cert: Path) -> float | None:
    after = _decoded(cert).get("notAfter")
    try:
        return ssl.cert_time_to_seconds(after) if after else None
    except ValueError:
        return None


def info(paths: Paths) -> dict[str, Any]:
    """What the settings page shows about the certificate in use."""
    cert, _ = files(paths)
    data = _decoded(cert)
    if not data:
        return {}

    def name(rdns: Any) -> str:
        for rdn in rdns or ():
            for key, value in rdn:
                if key == "commonName":
                    return str(value)
        return ""

    ends = _end(cert)
    return {
        "custom": is_custom(paths),
        "subject": name(data.get("subject")),
        "issuer": name(data.get("issuer")),
        "names": [v for k, v in data.get("subjectAltName", ()) if k in ("DNS", "IP Address")],
        "ends": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ends)) if ends else "",
        "expired": ends is not None and ends < time.time(),
        "fingerprint": fingerprint(paths),
    }


def public_name(paths: Paths) -> str:
    """The first DNS name of an uploaded certificate (for the QR code), or ""."""
    if not is_custom(paths):
        return ""
    names = info(paths).get("names", [])
    return next((n for n in names if not n.startswith("*") and not n[:1].isdigit()
                 and ":" not in n), "")
