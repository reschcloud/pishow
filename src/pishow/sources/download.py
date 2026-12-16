# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""Sources behind a public link without a file-sync protocol (ADR 0015, 0017).

Picture addresses (``image_url``: webcams, single files on the web) are fetched one by
one; a picture is stored again only when it changed, so that the frame shows the newest
one (see ``sync_images``).

A Dropbox link to a shared folder delivers the whole folder as one ZIP file with
``dl=1``. This module downloads it, takes out the pictures and brings the local copy in
line, like ``rclone sync``. It runs as its own process (``python -m
pishow.sources.download``), started by SyncManager instead of rclone, so that
cancelling, the time limit and the log work the same way. It only reads the link; it
never sends anything to the service except the request for the file.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import posixpath
import shutil
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from email.message import Message
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from PIL import Image

from pishow import imaging
from pishow.version import VERSION

DROPBOX_HOSTS = {"dropbox.com", "www.dropbox.com"}
CHUNK = 1024 * 1024
TIMEOUT_S = 60


class DownloadError(Exception):
    pass


def dropbox_url(url: str) -> str | None:
    """The direct-download form (dl=1) of a Dropbox share link, or None."""
    parts = urlsplit(url.strip())
    if parts.scheme != "https" or parts.hostname not in DROPBOX_HOSTS:
        return None
    if not parts.path.startswith(("/s/", "/sh/", "/scl/fo/", "/scl/fi/")):
        return None
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k != "dl"]
    query.append(("dl", "1"))
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), ""))


def _say(line: str) -> None:
    print(f"{time.strftime('%Y/%m/%d %H:%M:%S')} {line}", flush=True)


def _filename(headers: Message, url: str) -> str:
    name = headers.get_filename() or posixpath.basename(urlsplit(url).path)
    return os.path.basename(name.replace("\\", "/")) or "download"


def fetch(url: str, dest_dir: Path, max_bytes: int | None) -> tuple[Path, str, str]:
    """Download ``url`` into a temporary file in ``dest_dir``.
    Returns (file, content type, file name from the answer)."""
    request = urllib.request.Request(url, headers={"User-Agent": f"pishow/{VERSION}"})
    try:
        response = urllib.request.urlopen(request, timeout=TIMEOUT_S)  # noqa: S310 – https only
    except urllib.error.HTTPError as exc:
        raise DownloadError(f"HTTP {exc.code}") from exc
    except (urllib.error.URLError, OSError) as exc:
        raise DownloadError(str(getattr(exc, "reason", exc))) from exc
    fd, tmp = tempfile.mkstemp(dir=dest_dir, prefix=".download-", suffix=".part")
    size = 0
    try:
        with response, os.fdopen(fd, "wb") as out:
            while chunk := response.read(CHUNK):
                size += len(chunk)
                if max_bytes is not None and size > max_bytes:
                    raise DownloadError("library_full")
                out.write(chunk)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    kind = response.headers.get_content_type()
    return Path(tmp), kind, _filename(response.headers, response.url)


def _safe_member(name: str) -> str | None:
    """Relative path of a ZIP member inside the copy, or None (folders, hidden files,
    other files, paths that would leave the folder)."""
    path = posixpath.normpath(name.replace("\\", "/").lstrip("/"))
    if path.startswith("..") or path in (".", "") or name.endswith("/"):
        return None
    parts = path.split("/")
    if any(p.startswith(".") for p in parts) or not imaging.is_image(parts[-1]):
        return None
    return path


def _same(target: Path, size: int, mtime: float) -> bool:
    try:
        st = target.stat()
    except OSError:
        return False
    return st.st_size == size and abs(st.st_mtime - mtime) < 2


def _unzip(archive: Path, dest: Path, max_file: int) -> set[str]:
    kept: set[str] = set()
    try:
        zf = zipfile.ZipFile(archive)
    except zipfile.BadZipFile as exc:
        raise DownloadError("not a ZIP file") from exc
    with zf:
        for info in zf.infolist():
            rel = _safe_member(info.filename)
            if rel is None:
                continue
            if info.file_size > max_file:
                _say(f"NOTICE: {rel}: larger than the limit, skipped")
                continue
            mtime = time.mktime((*info.date_time, 0, 0, -1))
            target = dest / rel
            kept.add(rel)
            if _same(target, info.file_size, mtime):
                continue  # unchanged: the indexer does not read it again
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_name(f".{target.name}.part")
            with zf.open(info) as src, open(tmp, "wb") as out:
                shutil.copyfileobj(src, out, CHUNK)
            os.utime(tmp, (mtime, mtime))
            os.replace(tmp, target)
            _say(f"INFO  : {rel}: copied")
    return kept


def _local_files(dest: Path) -> set[str]:
    out = set()
    for root, dirs, files in os.walk(dest):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for name in files:
            if not name.startswith("."):
                out.add(Path(root, name).relative_to(dest).as_posix())
    return out


def sync(url: str, dest: Path, mirror: bool, max_delete: int, max_file_mb: int,
         max_bytes: int | None) -> int:
    direct = dropbox_url(url)
    if direct is None:
        raise DownloadError("not a Dropbox share link")
    dest.mkdir(parents=True, exist_ok=True)
    archive, kind, name = fetch(direct, dest, max_bytes)
    try:
        with open(archive, "rb") as fh:
            is_zip = fh.read(4) == b"PK\x03\x04"
        if is_zip:
            kept = _unzip(archive, dest, max_file_mb * 1024 * 1024)
        elif kind.startswith("image/") or imaging.is_image(name):
            if not imaging.is_image(name):
                name += ".jpg"
            target = dest / name
            os.replace(archive, target)
            kept = {name}
            _say(f"INFO  : {name}: copied")
        else:
            raise DownloadError(f"the link delivers {kind}, not pictures")
    finally:
        archive.unlink(missing_ok=True)
    if mirror:
        gone = sorted(_local_files(dest) - kept)
        if len(gone) > max_delete:
            raise DownloadError(f"would delete {len(gone)} files (more than {max_delete})")
        for rel in gone:
            (dest / rel).unlink(missing_ok=True)
            _say(f"INFO  : {rel}: deleted")
    _say(f"INFO  : {len(kept)} pictures")
    return len(kept)


# ---------------------------------------------------------------------------- image URLs
STATE_FILE = ".pishow-urls.json"
IMAGE_TYPES = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp",
               "image/gif": ".gif", "image/bmp": ".bmp", "image/tiff": ".tif"}


def url_key(url: str) -> str:
    """Prefix of the files of one address: ``cam-<8 hex digits>-``."""
    return "cam-" + hashlib.sha256(url.encode()).hexdigest()[:8] + "-"


def _headers(user: str, password: str) -> dict[str, str]:
    headers = {"User-Agent": f"pishow/{VERSION}"}
    if user:
        token = base64.b64encode(f"{user}:{password}".encode()).decode()
        headers["Authorization"] = f"Basic {token}"
    return headers


def _changed_at(last_modified: str | None, now: float) -> float:
    """When the server says the picture changed; now if it does not say or is ahead."""
    if last_modified:
        try:
            when = parsedate_to_datetime(last_modified).timestamp()
        except (TypeError, ValueError, IndexError, OverflowError):
            return now
        return min(when, now)
    return now


def _own_files(dest: Path, url: str) -> list[Path]:
    """Files of this address, oldest first (the name ends with the time of the change)."""
    prefix = url_key(url)
    return sorted(p for p in dest.iterdir() if p.name.startswith(prefix) and p.is_file())


def fetch_image(url: str, dest: Path, state: dict[str, str | float], max_file: int,
                user: str = "", password: str = "", now: float | None = None) -> Path | None:
    """Fetch one picture address. Returns the new file, or None when it did not change."""
    now = time.time() if now is None else now
    headers = _headers(user, password)
    if state.get("etag"):
        headers["If-None-Match"] = str(state["etag"])
    if state.get("last_modified"):
        headers["If-Modified-Since"] = str(state["last_modified"])
    request = urllib.request.Request(url, headers=headers)
    try:
        response = urllib.request.urlopen(request, timeout=TIMEOUT_S)  # noqa: S310 – http(s) only
    except urllib.error.HTTPError as exc:
        if exc.code == 304:
            return None
        raise DownloadError(f"HTTP {exc.code}") from exc
    except (urllib.error.URLError, OSError) as exc:
        raise DownloadError(str(getattr(exc, "reason", exc))) from exc
    kind = response.headers.get_content_type()
    suffix = IMAGE_TYPES.get(kind) or Path(urlsplit(url).path).suffix.lower()
    if not imaging.is_image("x" + suffix):
        response.close()
        raise DownloadError(f"the address delivers {kind}, not a picture")
    digest = hashlib.sha256()
    fd, tmp = tempfile.mkstemp(dir=dest, prefix=".download-", suffix=".part")
    size = 0
    try:
        with response, os.fdopen(fd, "wb") as out:
            while chunk := response.read(CHUNK):
                size += len(chunk)
                if size > max_file:
                    raise DownloadError("larger than the limit")
                digest.update(chunk)
                out.write(chunk)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    try:  # the content type can lie (error pages): check that Pillow knows the content
        with Image.open(tmp) as img:
            img.size  # noqa: B018
    except Exception as exc:
        Path(tmp).unlink(missing_ok=True)
        raise DownloadError(f"the address delivers {kind}, not a picture") from exc
    state["etag"] = response.headers.get("ETag") or ""
    state["last_modified"] = response.headers.get("Last-Modified") or ""
    if size == 0 or digest.hexdigest() == state.get("sha256"):
        Path(tmp).unlink(missing_ok=True)
        return None  # the server does not support conditional requests: same picture
    state["sha256"] = digest.hexdigest()
    changed = _changed_at(response.headers.get("Last-Modified"), now)
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(changed))
    target = dest / f"{url_key(url)}{stamp}{suffix}"
    os.utime(tmp, (changed, changed))
    os.replace(tmp, target)
    return target


def _tidy(dest: Path, url: str, keep: int, max_age_min: int, now: float) -> None:
    """Keep the newest ``keep`` pictures of the address (0: only the latest) and drop
    pictures older than ``max_age_min`` minutes (0: never)."""
    files = _own_files(dest, url)
    for old in files[: max(0, len(files) - max(1, keep))]:
        old.unlink(missing_ok=True)
        _say(f"INFO  : {old.name}: deleted (kept {max(1, keep)})")
    if max_age_min > 0:
        for path in _own_files(dest, url):
            if now - path.stat().st_mtime > max_age_min * 60:
                path.unlink(missing_ok=True)
                _say(f"INFO  : {path.name}: older than {max_age_min} minutes, deleted")


def sync_images(urls: list[str], dest: Path, keep: int, max_age_min: int, max_file_mb: int,
                user: str = "", password: str = "", now: float | None = None) -> int:
    """Fetch every address; returns how many failed."""
    dest.mkdir(parents=True, exist_ok=True)
    state_path = dest / STATE_FILE
    try:
        states = json.loads(state_path.read_text())
    except (OSError, ValueError):
        states = {}
    if not isinstance(states, dict):
        states = {}
    failed = 0
    keys = {url_key(u) for u in urls}
    for url in urls:
        state = states.setdefault(url, {})
        try:
            path = fetch_image(url, dest, state, max_file_mb * 1024 * 1024, user, password,
                               now)
        except DownloadError as exc:
            _say(f"ERROR : {url} : {exc}")
            failed += 1
        else:
            _say(f"INFO  : {path.name}: new picture" if path else f"INFO  : {url}: unchanged")
        _tidy(dest, url, keep, max_age_min, time.time() if now is None else now)
    for path in dest.iterdir():  # addresses that were removed from the list
        if path.name.startswith("cam-") and path.name[:13] not in keys and path.is_file():
            path.unlink(missing_ok=True)
            _say(f"INFO  : {path.name}: address removed, deleted")
    states = {u: s for u, s in states.items() if u in urls}
    tmp = state_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(states))
    os.replace(tmp, state_path)
    return failed


def _source_password(source_id: str) -> str:
    """The password of a source, read here so that it never shows in the process list."""
    if not source_id:
        return ""
    from pishow.credentials import CredentialStore
    from pishow.paths import default_paths

    return CredentialStore(default_paths().credentials_file).load().source_passwords.get(
        source_id, "")


def test_images(urls: list[str], user: str = "", password: str = "") -> tuple[bool, str]:
    for url in urls:
        request = urllib.request.Request(url, headers=_headers(user, password))
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:  # noqa: S310
                kind = response.headers.get_content_type()
                suffix = IMAGE_TYPES.get(kind) or Path(urlsplit(url).path).suffix.lower()
        except urllib.error.HTTPError as exc:
            return False, f"{url}: HTTP {exc.code}"
        except (urllib.error.URLError, OSError) as exc:
            return False, f"{url}: {getattr(exc, 'reason', exc)}"
        if not imaging.is_image("x" + suffix):
            return False, f"{url}: {kind}, not a picture"
    return True, ""


def test(url: str) -> tuple[bool, str]:
    """Ask for the link without downloading it. Returns (ok, message)."""
    direct = dropbox_url(url)
    if direct is None:
        return False, "not a Dropbox share link"
    request = urllib.request.Request(direct, method="HEAD",
                                     headers={"User-Agent": f"pishow/{VERSION}"})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:  # noqa: S310
            kind = response.headers.get_content_type()
    except urllib.error.HTTPError as exc:
        return False, f"HTTP {exc.code}"
    except (urllib.error.URLError, OSError) as exc:
        return False, str(getattr(exc, "reason", exc))
    if kind in ("application/zip", "application/octet-stream") or kind.startswith("image/"):
        return True, ""
    return False, f"the link delivers {kind}, not pictures"


def images_main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="pishow.sources.download images")
    parser.add_argument("dest", type=Path)
    parser.add_argument("--url", action="append", default=[])
    parser.add_argument("--keep", type=int, default=0)
    parser.add_argument("--max-age-min", type=int, default=0)
    parser.add_argument("--max-file-mb", type=int, default=100)
    parser.add_argument("--user", default="")
    parser.add_argument("--source-id", default="", help="read the password of this source")
    args = parser.parse_args(argv)
    password = _source_password(args.source_id) if args.user else ""
    failed = sync_images(args.url, args.dest, args.keep, args.max_age_min, args.max_file_mb,
                         args.user, password)
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["images"]:
        return images_main(argv[1:])
    parser = argparse.ArgumentParser(prog="pishow.sources.download")
    parser.add_argument("url")
    parser.add_argument("dest", type=Path)
    parser.add_argument("--mirror", action="store_true")
    parser.add_argument("--max-delete", type=int, default=20)
    parser.add_argument("--max-file-mb", type=int, default=100)
    parser.add_argument("--max-transfer", type=int, default=None)
    args = parser.parse_args(argv)
    try:
        sync(args.url, args.dest, args.mirror, args.max_delete, args.max_file_mb,
             args.max_transfer)
    except DownloadError as exc:
        _say(f"ERROR : {args.url} : {exc}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
