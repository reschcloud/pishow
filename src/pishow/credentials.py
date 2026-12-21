# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""Secrets in /etc/pishow/credentials.toml (mode 0600, owned by the pishow user).

Holds the admin password hash, the API token, the key that signs session cookies and the
passwords of remote sources. Kept apart from config.toml so that the configuration can be
shown, copied and backed up without leaking anything.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pishow.config import write_toml_atomic

_SCRYPT = {"n": 2**14, "r": 8, "p": 1}  # ~16 MiB, ~0.1 s on a Pi 3


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, dklen=32, **_SCRYPT)
    return f"scrypt${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, salt, digest = stored.split("$")
        salt_bytes = bytes.fromhex(salt)
        digest_bytes = bytes.fromhex(digest)
    except ValueError:
        return False
    if scheme != "scrypt" or len(salt_bytes) != 16 or len(digest_bytes) != 32:
        return False
    candidate = hashlib.scrypt(password.encode(), salt=salt_bytes, dklen=32, **_SCRYPT)
    return hmac.compare_digest(candidate, digest_bytes)


def new_token() -> str:
    return secrets.token_urlsafe(32)


@dataclass
class Credentials:
    admin_password: str = ""  # hash; empty: not set yet
    admin_session: str = ""  # rotated whenever the password is set or restored
    api_token: str = ""
    session_key: str = ""
    source_passwords: dict[str, str] = field(default_factory=dict)
    telegram_token: str = ""  # bot token for notifications (ADR 0023)
    query_secrets: dict[str, str] = field(default_factory=dict)  # {{ secret }} (ADR 0059)


class CredentialStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.Lock()
        # the parsed file and the identity it had: every access check asks for the
        # credentials, so they are parsed again only when the file changed. Other processes
        # write the file too (pishow passwd, the boot-time password reset), so the identity
        # is checked on every call instead of trusting update() alone.
        self._cached: tuple[tuple[int, ...], dict] | None = None

    def _read(self) -> dict:
        try:
            st = self.path.stat()
        except FileNotFoundError:
            self._cached = None
            return {}
        ident = (st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
        cached = self._cached
        if cached is not None and cached[0] == ident:
            return cached[1]
        try:
            with self.path.open("rb") as fh:
                data = tomllib.load(fh)
        except FileNotFoundError:
            return {}
        self._cached = (ident, data)
        return data

    def load(self) -> Credentials:
        data = self._read()
        creds = Credentials(
            admin_password=str(data.get("admin_password", "")),
            admin_session=str(data.get("admin_session", "")),
            api_token=str(data.get("api_token", "")),
            session_key=str(data.get("session_key", "")),
            telegram_token=str(data.get("telegram_token", "")),
            source_passwords={
                str(k): str(v) for k, v in (data.get("source_passwords") or {}).items()
            },
            query_secrets={
                str(k): str(v) for k, v in (data.get("query_secrets") or {}).items()
            },
        )
        return creds

    def save(self, creds: Credentials) -> None:
        data = {
            "admin_password": creds.admin_password,
            "admin_session": creds.admin_session,
            "api_token": creds.api_token,
            "session_key": creds.session_key,
            "source_passwords": creds.source_passwords,
            "telegram_token": creds.telegram_token,
            "query_secrets": creds.query_secrets,
        }
        write_toml_atomic(self.path, data, mode=0o600)

    def ensure(self) -> Credentials:
        """Create the API token and the session key if missing."""
        with self._lock:
            creds = self.load()
            changed = False
            if not creds.api_token:
                creds.api_token, changed = new_token(), True
            if not creds.session_key:
                creds.session_key, changed = secrets.token_hex(32), True
            if not creds.admin_session:
                creds.admin_session, changed = new_token(), True
            if changed:
                self.save(creds)
            return creds

    def update(self, **changes: object) -> Credentials:
        with self._lock:
            creds = self.load()
            for key, value in changes.items():
                setattr(creds, key, value)
            if "admin_password" in changes:
                creds.admin_session = new_token()
            self.save(creds)
            return creds

    def change_password(self, password_hash: str, expected: Credentials) -> Credentials | None:
        """Do not replace a password that changed while the new hash was being made."""
        with self._lock:
            creds = self.load()
            if (creds.admin_password, creds.admin_session) != (
                    expected.admin_password, expected.admin_session):
                return None
            creds.admin_password = password_hash
            creds.admin_session = new_token()
            self.save(creds)
            return creds

    def set_source_password(self, source_id: str, password: str | None) -> None:
        with self._lock:
            creds = self.load()
            if password is None:
                creds.source_passwords.pop(source_id, None)
            else:
                creds.source_passwords[source_id] = password
            self.save(creds)

    def set_query_secret(self, query_id: str, secret: str | None) -> None:
        with self._lock:
            creds = self.load()
            if secret is None:
                creds.query_secrets.pop(query_id, None)
            else:
                creds.query_secrets[query_id] = secret
            self.save(creds)


def source_password(source_id: str, paths: Any = None) -> str:
    """The password of a source, read where it is used so that it is never passed on."""
    if not source_id:
        return ""
    from pishow.paths import default_paths

    file = (paths or default_paths()).credentials_file
    return CredentialStore(file).load().source_passwords.get(source_id, "")
