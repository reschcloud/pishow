# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""Sources behind a public link without a file-sync protocol (ADR 0015, 0033).

A picture address (``image_url``: a webcam, a single file on the web) is asked by
``cache.fetch`` just before the picture is shown (``fetch_image``); it is never synced.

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
import contextlib
import hashlib
import os
import posixpath
import shutil
import signal
import ssl
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from email.message import Message
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any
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


def _unzip(archive: Path, dest: Path, max_file: int, budget: int) -> set[str]:
    kept: set[str] = set()
    try:
        zf = zipfile.ZipFile(archive)
    except zipfile.BadZipFile as exc:
        raise DownloadError("not a ZIP file") from exc
    with zf:
        jobs = []
        planned = 0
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
            planned += info.file_size
            if planned > budget:
                raise DownloadError("library_full")
            jobs.append((info, target, mtime))
        for info, target, mtime in jobs:
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_name(f".{target.name}.part")
            try:
                with zf.open(info) as src, open(tmp, "wb") as out:
                    while chunk := src.read(CHUNK):
                        budget -= len(chunk)
                        if budget < 0:
                            raise DownloadError("library_full")
                        out.write(chunk)
                os.utime(tmp, (mtime, mtime))
                os.replace(tmp, target)
            finally:
                tmp.unlink(missing_ok=True)
            _say(f"INFO  : {target.relative_to(dest)}: copied")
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
    from pishow.cache import RESERVE_BYTES

    direct = dropbox_url(url)
    if direct is None:
        raise DownloadError("not a Dropbox share link")
    dest.mkdir(parents=True, exist_ok=True)
    _remove_parts(dest)
    room = max(0, shutil.disk_usage(dest).free - RESERVE_BYTES)
    budget = room if max_bytes is None else min(room, max_bytes)
    archive, kind, name = fetch(direct, dest, budget)
    try:
        size = archive.stat().st_size
        max_file = max_file_mb * 1024**2
        with open(archive, "rb") as fh:
            is_zip = fh.read(4) == b"PK\x03\x04"
        if is_zip:
            room = max(0, shutil.disk_usage(dest).free - RESERVE_BYTES)
            kept = _unzip(archive, dest, max_file, min(room, budget - size))
        elif kind.startswith("image/") or imaging.is_image(name):
            if size > max_file:
                raise DownloadError("larger than the limit")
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
IMAGE_TYPES = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp",
               "image/gif": ".gif", "image/bmp": ".bmp", "image/tiff": ".tif"}


def url_key(url: str) -> str:
    """Prefix of the files of one address: ``cam-<8 hex digits>-``."""
    return "cam-" + hashlib.sha256(url.encode()).hexdigest()[:8] + "-"


def _headers(user: str, password: str, basic: bool = False) -> dict[str, str]:
    """Request headers; the password goes along unasked only when ``basic`` (ADR 0063)."""
    headers = {"User-Agent": f"pishow/{VERSION}"}
    if user and basic:
        token = base64.b64encode(f"{user}:{password}".encode()).decode()
        headers["Authorization"] = f"Basic {token}"
    return headers


def _origin(url: str) -> tuple[str, str | None, int | None]:
    p = urlsplit(url)
    port = p.port
    if port is None:
        port = {"http": 80, "https": 443}.get(p.scheme)
    return p.scheme, p.hostname, port


class _PictureRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        old, new = _origin(req.full_url), _origin(newurl)
        if new[0] not in ("http", "https") or (old[0] == "https" and new[0] == "http"):
            return None
        redirect = super().redirect_request(req, fp, code, msg, headers, newurl)
        if redirect is not None and old != new:
            for key in ("Authorization", "If-none-match", "If-modified-since"):
                redirect.remove_header(key)
        return redirect


def _ssl_context(verify: bool) -> ssl.SSLContext | None:
    if verify:
        return None
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    return context


class _Digest(urllib.request.HTTPDigestAuthHandler):
    """Digest sign-in; leaves every other scheme to the Basic handler instead of failing."""

    def http_error_auth_reqed(self, auth_header, host, req, headers):
        challenge = (headers.get(auth_header) or "").lower().replace('"', "").replace(" ", "")
        sent = req.get_header("Authorization") or ""
        if sent.startswith("Digest ") and "stale=true" not in challenge:
            return None  # wrong password: one try only (urllib tries 6), cameras lock out
        try:
            return super().http_error_auth_reqed(auth_header, host, req, headers)
        except ValueError:  # the first challenge names another scheme
            return None


class _Basic(urllib.request.HTTPBasicAuthHandler):
    """Basic sign-in; a challenge without Basic is an ordinary 401, not a crash."""

    def http_error_auth_reqed(self, authreq, host, req, headers):
        try:
            return super().http_error_auth_reqed(authreq, host, req, headers)
        except ValueError:  # no Basic among the challenges
            return None


def _open_picture(request: urllib.request.Request, timeout: float, verify_tls: bool = True,
                  user: str = "", password: str = ""):
    """Open a picture address. With a user, answer the server's challenge: Digest or Basic
    (ADR 0063); the sign-in is never sent to another origin after a redirect."""
    handlers: list[urllib.request.BaseHandler] = [_PictureRedirect()]
    if user:
        passwords = urllib.request.HTTPPasswordMgrWithDefaultRealm()
        passwords.add_password(None, request.full_url, user, password)
        handlers += [_Digest(passwords), _Basic(passwords)]
    context = _ssl_context(verify_tls)
    if context is not None:
        handlers.append(urllib.request.HTTPSHandler(context=context))
    return urllib.request.build_opener(*handlers).open(request, timeout=timeout)


def _changed_at(last_modified: str | None, now: float) -> float:
    """When the server says the picture changed; now if it does not say or is ahead."""
    if last_modified:
        try:
            when = parsedate_to_datetime(last_modified).timestamp()
        except (TypeError, ValueError, IndexError, OverflowError):
            return now
        return min(when, now)
    return now


def _remember_scheme(request: urllib.request.Request, state: dict[str, Any]) -> None:
    """Basic worked: send it along next time and save the round trip of the challenge.
    Digest needs a fresh challenge every time (its nonce)."""
    sent = request.get_header("Authorization") or ""
    state["auth"] = "basic" if sent.startswith("Basic ") else ""


def fetch_image(url: str, dest: Path, state: dict[str, Any], max_file: int,
                user: str = "", password: str = "", now: float | None = None,
                timeout: float = TIMEOUT_S, verify_tls: bool = True) -> Path | None:
    """Fetch one picture address into ``dest``. Returns the new file, or None when it did
    not change (``state`` holds what the address answered last)."""
    now = time.time() if now is None else now
    headers = _headers(user, password, basic=state.get("auth") == "basic")
    if state.get("etag"):
        headers["If-None-Match"] = str(state["etag"])
    if state.get("last_modified"):
        headers["If-Modified-Since"] = str(state["last_modified"])
    request = urllib.request.Request(url, headers=headers)
    try:
        response = _open_picture(request, timeout, verify_tls, user, password)
    except urllib.error.HTTPError as exc:
        if exc.code == 304:
            _remember_scheme(request, state)
            return None
        raise DownloadError(f"HTTP {exc.code}") from exc
    except (urllib.error.URLError, OSError) as exc:
        raise DownloadError(str(getattr(exc, "reason", exc))) from exc
    _remember_scheme(request, state)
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


def _source_password(source_id: str, paths: Any = None) -> str:
    """The password of a source, read where it is used so that it is never passed on."""
    if not source_id:
        return ""
    from pishow.credentials import CredentialStore
    from pishow.paths import default_paths

    file = (paths or default_paths()).credentials_file
    return CredentialStore(file).load().source_passwords.get(source_id, "")


def test_image(url: str, user: str = "", password: str = "", verify_tls: bool = True,
               preview: Path | None = None, max_file: int = 100 * 1024**2,
               preview_px: int = 960) -> tuple[bool, str]:
    """Ask the picture address once. Returns (ok, message). With ``preview``, load the
    whole picture, check that it decodes and keep a small copy there; the message is then
    the size of the picture, "<width>x<height>"."""
    request = urllib.request.Request(url, headers=_headers(user, password))
    body = b""
    try:
        with _open_picture(request, TIMEOUT_S, verify_tls, user, password) as response:
            kind = response.headers.get_content_type()
            suffix = IMAGE_TYPES.get(kind) or Path(urlsplit(url).path).suffix.lower()
            if preview is not None and imaging.is_image("x" + suffix):
                body = response.read(max_file + 1)
    except urllib.error.HTTPError as exc:
        return False, f"HTTP {exc.code}"
    except (urllib.error.URLError, OSError) as exc:
        return False, str(getattr(exc, "reason", exc))
    if not imaging.is_image("x" + suffix):
        return False, f"{kind}, not a picture"
    if preview is None:
        return True, ""
    if len(body) > max_file:
        return False, "larger than the limit"
    preview.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=preview.parent, prefix=".test-", suffix=suffix)
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(body)
        with Image.open(tmp) as img:
            width, height = img.size
        imaging.make_preview(tmp, preview, preview_px)
    except Exception:  # the content type can lie (error pages)
        return False, f"{kind}, not a picture"
    finally:
        Path(tmp).unlink(missing_ok=True)
    return True, f"{width}x{height}"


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


def _remove_parts(dest: Path) -> None:
    """Half-written files of a run that was cancelled or killed (the ZIP may be GBs);
    hidden files are not pictures, so nothing else would ever remove them. One sync of a
    source runs at a time, so none of them is in use."""
    for part in dest.rglob(".*.part"):
        with contextlib.suppress(OSError):
            part.unlink()


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    # cancel and reset send SIGTERM: leave through the finally blocks, which remove the
    # file that is being written
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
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
