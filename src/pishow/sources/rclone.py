# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""Remote sources through rclone (ADR 0007).

pishow writes rclone's configuration itself, one remote per source, from config.toml and
credentials.toml; users never see rclone. Passwords are stored "obscured" as rclone
expects – that is encoding, not encryption, which is why the file is mode 0600.
"""

from __future__ import annotations

import configparser
import io
import logging
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from pishow import credentials, imaging
from pishow.config import (
    DOWNLOAD_TYPES,
    GALLERY_TYPES,
    WEBCAM_TYPES,
    Config,
    Source,
    share_link,
)
from pishow.sources import hostkeys

log = logging.getLogger(__name__)


class RcloneError(RuntimeError):
    pass


def binary() -> str:
    found = shutil.which("rclone")
    if not found:
        raise RcloneError("rclone is not installed")
    return found


def obscure(password: str) -> str:
    result = subprocess.run([binary(), "obscure", "-"], input=password, capture_output=True,
                            text=True, timeout=30, check=False)
    if result.returncode != 0:
        raise RcloneError(result.stderr.strip() or "rclone obscure failed")
    return result.stdout.strip()


def remote_name(src: Source) -> str:
    return f"src-{src.id}"


def remote_path(src: Source) -> str:
    path = src.path.strip("/")
    if src.type == "smb":
        path = f"{src.share.strip('/')}/{path}".rstrip("/")
    return f"{remote_name(src)}:{path}"


def remote_section(src: Source, password: str | None,
                   conf: Path | None = None) -> dict[str, str]:
    section: dict[str, str] = {}
    if src.type == "webdav":
        section = {"type": "webdav", "url": src.url, "vendor": src.vendor}
        if src.user:
            section["user"] = src.user
    elif src.type == "nextcloud_share":
        # a public share link: the token is the user name, the link password (if any) the
        # password; Nextcloud allows only what the link allows (read only, ADR 0013)
        parts = share_link(src.url)
        if parts is None:
            raise ValueError(f"not a Nextcloud share link: {src.url}")
        section = {"type": "webdav", "url": f"{parts[0]}/public.php/webdav/",
                   "vendor": "other", "user": parts[1]}
    elif src.type == "sftp":
        section = {"type": "sftp", "host": src.host, "user": src.user or "pi"}
        if src.port:
            section["port"] = str(src.port)
        if src.key_file:
            section["key_file"] = src.key_file
        if conf is not None:  # without this rclone accepts any host key (ADR 0084)
            section["known_hosts_file"] = str(hostkeys.known_hosts(src, conf))
    elif src.type == "smb":
        section = {"type": "smb", "host": src.host}
        if src.user:
            section["user"] = src.user
        if src.port:
            section["port"] = str(src.port)
        if src.domain:
            section["domain"] = src.domain
    else:
        raise ValueError(f"{src.type} is not a remote source")
    if password:
        section["pass"] = obscure(password)
    return section


def write_config(cfg: Config, passwords: dict[str, str], dest: Path) -> None:
    parser = configparser.ConfigParser(interpolation=None)
    for src in cfg.sources:
        if src.synced and src.type not in (*DOWNLOAD_TYPES, *GALLERY_TYPES, *WEBCAM_TYPES):
            parser[remote_name(src)] = remote_section(src, passwords.get(src.id), dest)
    buffer = io.StringIO()
    parser.write(buffer)
    dest.parent.mkdir(parents=True, exist_ok=True)
    text = buffer.getvalue()
    # a source test, a sync and a save may write at the same time: each one its own file
    fd, tmp = tempfile.mkstemp(dir=dest.parent, prefix=f".{dest.name}.")  # mode 0600
    try:
        with os.fdopen(fd, "w") as fh:
            fh.write(text)
        os.replace(tmp, dest)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def filters() -> list[str]:
    rules = ["--filter", "- .*/**", "--filter", "- .*"]
    for ext in sorted(imaging.EXTENSIONS):
        rules += ["--filter", f"+ *{ext}"]
    rules += ["--filter", "- *", "--ignore-case"]
    return rules


def _common(conf: Path) -> list[str]:
    return ["--config", str(conf), "--contimeout", "30s", "--timeout", "5m",
            "--low-level-retries", "10", "--use-mmap"]


def sync_command(src: Source, conf: Path, dest: Path, local_count: int,
                 max_transfer: int | None, max_file_mb: int = 100) -> list[str]:
    if src.type in DOWNLOAD_TYPES:  # a public link without a sync protocol (ADR 0015)
        cmd = [sys.executable, "-m", "pishow.sources.download", src.url, str(dest),
               "--max-delete", str(max(20, local_count // 2)),
               "--max-file-mb", str(max_file_mb)]
        if src.mode == "mirror":
            cmd.append("--mirror")
        if max_transfer is not None:
            cmd += ["--max-transfer", str(max(1, max_transfer))]
        return cmd
    verb = "sync" if src.mode == "mirror" else "copy"
    cmd = [binary(), verb, remote_path(src), str(dest), *_common(conf), *filters(),
           "--max-size", f"{max_file_mb}M", "--transfers", "2", "--checkers", "4",
           "--retries", "3", "--stats", "0", "--log-level", "INFO"]
    if verb == "sync":
        # A wrong path or an emptied folder must not wipe the frame: rclone stops after
        # this many deletions and reports an error instead.
        cmd += ["--max-delete", str(max(20, local_count // 2))]
    if max_transfer is not None:
        cmd += ["--max-transfer", str(max(1, max_transfer)), "--cutoff-mode", "soft"]
    return cmd


def test_command(src: Source, conf: Path) -> list[str]:
    return [binary(), "lsf", remote_path(src), "--max-depth", "1", *_common(conf)]


def run_test(src: Source, conf: Path, timeout: float = 60, preview: Path | None = None,
             max_file: int = 100 * 1024**2) -> tuple[bool, str]:
    """List the top folder of the source. Returns (ok, message). A picture address is
    loaded; with ``preview`` a small copy of the picture is kept there."""
    if src.type == "image_url":
        from pishow.sources import download

        return download.test_image(src.url, src.user,
                                   credentials.source_password(src.id) if src.user else "",
                                   verify_tls=src.verify_tls, preview=preview,
                                   max_file=max_file)
    if src.type in DOWNLOAD_TYPES:
        from pishow.sources import download

        return download.test(src.url)
    try:
        hostkeys.ensure(src, conf)
        result = subprocess.run(test_command(src, conf), capture_output=True, text=True,
                                timeout=timeout, check=False)
    except subprocess.TimeoutExpired:
        return False, "timeout"
    except (OSError, RcloneError, hostkeys.HostKeyError) as exc:
        return False, str(exc)
    if result.returncode != 0:
        lines = [ln for ln in result.stderr.strip().splitlines() if ln.strip()]
        return False, hostkeys.explain(lines[-1]) if lines else f"rclone exit {result.returncode}"
    entries = [ln for ln in result.stdout.splitlines() if ln.strip()]
    folders = sum(1 for e in entries if e.endswith("/"))
    images = sum(1 for e in entries if imaging.is_image(e))
    return True, f"{folders}/{images}"
