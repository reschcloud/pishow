# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""Settings backup: config.toml, optionally with the secrets of credentials.toml (ADR 0037).

The file is JSON with a format marker. Without a password it holds only the configuration
(no secrets). With a password the configuration and the secrets are encrypted with
scrypt and an HMAC-SHA256 stream with an HMAC-SHA256 tag; only the standard library is
used, so the Pi needs no extra package (ADR 0006). The session key is never exported.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import secrets
from typing import Any

from pishow import config as config_mod
from pishow.config import Config
from pishow.credentials import Credentials

FORMAT = "pishow-settings"
VERSION = 1
MAX_BYTES = 2 * 1024 * 1024  # a settings file is small; more is not a backup of pishow
# scrypt parameters as in credentials.hash_password: about 16 MiB and 0.1 s on a Pi 3
SCRYPT_N, SCRYPT_R, SCRYPT_P = 2**14, 8, 1
# bounds when reading a file, so that a damaged header cannot make the Pi allocate much
MAX_N, MAX_R, MAX_P = 2**15, 8, 2
SECRET_FIELDS = ("admin_password", "api_token", "telegram_token")


class BackupError(ValueError):
    """A backup file that cannot be used; ``code`` is a locale key suffix."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def export(cfg: Config, creds: Credentials | None = None,
           password: str | None = None) -> bytes:
    """A plain backup of ``cfg``, or an encrypted one with ``creds`` and ``password``."""
    if password is not None and creds is None:
        raise ValueError("secrets need credentials")
    data: dict[str, Any] = {"format": FORMAT, "version": VERSION, "encrypted": False,
                            "config": cfg.to_dict()}
    if password is not None:
        assert creds is not None
        payload = {
            "config": cfg.to_dict(),
            "secrets": {
                "admin_password": creds.admin_password,
                "api_token": creds.api_token,
                "telegram_token": creds.telegram_token,
                "source_passwords": dict(creds.source_passwords),
                "query_secrets": dict(creds.query_secrets),
            },
        }
        data = _encrypt(payload, password)
    return json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True).encode("utf-8")


def load(data: bytes, password: str | None = None) -> tuple[Config, dict[str, Any] | None]:
    """Read a backup file: (config, secrets or None). Raises BackupError on bad input."""
    if len(data) > MAX_BYTES:
        raise BackupError("too_large")
    try:
        obj = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise BackupError("invalid_file") from exc
    if not isinstance(obj, dict) or obj.get("format") != FORMAT:
        raise BackupError("invalid_file")
    version = obj.get("version")
    if isinstance(version, bool) or version != VERSION:
        raise BackupError("unsupported_version")
    encrypted = obj.get("encrypted")
    if not isinstance(encrypted, bool):
        raise BackupError("invalid_file")
    if encrypted:
        inner = _decrypt(obj, password or "")
    else:
        if "secrets" in obj:
            raise BackupError("invalid_file")
        inner = obj
    raw_cfg = inner.get("config")
    if not isinstance(raw_cfg, dict):
        raise BackupError("invalid_file")
    try:
        cfg = config_mod.from_dict(raw_cfg, strict=True)
    except config_mod.ConfigError as exc:
        raise BackupError("invalid_config") from exc
    if not encrypted:
        return cfg, None
    raw_secrets = inner.get("secrets")
    if not isinstance(raw_secrets, dict):
        raise BackupError("invalid_file")
    return cfg, _read_secrets(raw_secrets)


def _read_secrets(raw: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key in SECRET_FIELDS:
        value = raw.get(key, "")
        if not isinstance(value, str):
            raise BackupError("invalid_file")
        out[key] = value
    passwords = raw.get("source_passwords", {})
    if not isinstance(passwords, dict) or any(
            not isinstance(k, str) or not isinstance(v, str) for k, v in passwords.items()):
        raise BackupError("invalid_file")
    out["source_passwords"] = dict(passwords)
    query_secrets = raw.get("query_secrets", {})  # older backups have none
    if not isinstance(query_secrets, dict) or any(
            not isinstance(k, str) or not isinstance(v, str) for k, v in query_secrets.items()):
        raise BackupError("invalid_file")
    out["query_secrets"] = dict(query_secrets)
    return out


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _unb64(obj: dict[str, Any], key: str, length: int | None = None) -> bytes:
    value = obj.get(key)
    if not isinstance(value, str):
        raise BackupError("invalid_file")
    try:
        raw = base64.b64decode(value, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise BackupError("invalid_file") from exc
    if length is not None and len(raw) != length:
        raise BackupError("invalid_file")
    return raw


def _derive(password: str, salt: bytes, n: int, r: int, p: int) -> tuple[bytes, bytes]:
    material = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p, dklen=64)
    return material[:32], material[32:]


def _stream(key: bytes, nonce: bytes, data: bytes) -> bytes:
    """XOR with HMAC-SHA256(key, nonce || counter); a keyed stream from the stdlib."""
    out = bytearray()
    for counter in range(0, (len(data) + 31) // 32):
        block = hmac.new(key, nonce + counter.to_bytes(8, "big"), hashlib.sha256).digest()
        chunk = data[counter * 32:(counter + 1) * 32]
        out.extend(a ^ b for a, b in zip(chunk, block, strict=False))
    return bytes(out)


def _tag_data(salt: bytes, nonce: bytes, ciphertext: bytes) -> bytes:
    return f"{FORMAT}\0{VERSION}\0".encode() + salt + nonce + ciphertext


def _encrypt(payload: dict[str, Any], password: str) -> dict[str, Any]:
    salt, nonce = secrets.token_bytes(16), secrets.token_bytes(16)
    enc_key, mac_key = _derive(password, salt, SCRYPT_N, SCRYPT_R, SCRYPT_P)
    plain = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ciphertext = _stream(enc_key, nonce, plain)
    tag = hmac.new(mac_key, _tag_data(salt, nonce, ciphertext), hashlib.sha256).digest()
    return {
        "format": FORMAT, "version": VERSION, "encrypted": True, "kdf": "scrypt",
        "n": SCRYPT_N, "r": SCRYPT_R, "p": SCRYPT_P,
        "salt": _b64(salt), "nonce": _b64(nonce),
        "ciphertext": _b64(ciphertext), "tag": _b64(tag),
    }


def _decrypt(obj: dict[str, Any], password: str) -> dict[str, Any]:
    if not password:
        raise BackupError("password_required")
    if obj.get("kdf") != "scrypt":
        raise BackupError("invalid_file")
    n, r, p = obj.get("n"), obj.get("r"), obj.get("p")
    if any(isinstance(v, bool) or not isinstance(v, int) for v in (n, r, p)):
        raise BackupError("invalid_file")
    if not (1024 <= n <= MAX_N and n & (n - 1) == 0 and 1 <= r <= MAX_R and 1 <= p <= MAX_P):
        raise BackupError("invalid_file")
    salt = _unb64(obj, "salt", 16)
    nonce = _unb64(obj, "nonce", 16)
    ciphertext = _unb64(obj, "ciphertext")
    tag = _unb64(obj, "tag", 32)
    try:
        enc_key, mac_key = _derive(password, salt, n, r, p)
    except ValueError as exc:  # scrypt refuses the parameters
        raise BackupError("invalid_file") from exc
    expected = hmac.new(mac_key, _tag_data(salt, nonce, ciphertext), hashlib.sha256).digest()
    if not hmac.compare_digest(expected, tag):
        raise BackupError("wrong_password")
    plain = _stream(enc_key, nonce, ciphertext)
    try:
        inner = json.loads(plain.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise BackupError("invalid_file") from exc
    if not isinstance(inner, dict):
        raise BackupError("invalid_file")
    return inner
