# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""Immich and PhotoPrism as picture sources (ADR 0045).

Both servers are only read: a sync lists album pictures over their HTTP API and the cache
loads the original when a picture is needed, like every other remote folder.
"""

from __future__ import annotations

import json
import logging
import os
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

from pishow import imaging, uploads
from pishow.config import GALLERY_TYPES, Source
from pishow.paths import Paths

log = logging.getLogger(__name__)

TIMEOUT_S = 30
CHUNK = 128 * 1024
_tokens: dict[tuple[str, str, str, str], str] = {}


class GalleryError(RuntimeError):
    pass


def _api(url: str, suffix: str) -> str:
    base = url.strip().rstrip("/")
    parts = urllib.parse.urlsplit(base)
    path = parts.path.rstrip("/")
    if path.endswith(suffix):
        return base
    if suffix == "/api/v1":
        if path.endswith("/api"):
            return base + "/v1"
        return base + "/api/v1"
    if path.endswith("/api"):
        return base
    return base + "/api"


def _password(src: Source, paths: Paths) -> str:
    from pishow.sources.download import _source_password

    return _source_password(src.id, paths)


def _login_photoprism(api: str, src: Source, password: str) -> str:
    key = (src.id, api, src.user, password)
    if key in _tokens:
        return _tokens[key]
    body = json.dumps({"username": src.user, "password": password}).encode()
    request = urllib.request.Request(
        f"{api}/session", data=body, method="POST",
        headers={"Content-Type": "application/json", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:  # noqa: S310
            data = json.load(response)
    except urllib.error.HTTPError as exc:
        raise GalleryError(f"HTTP {exc.code}") from None
    except Exception as exc:
        raise GalleryError(type(exc).__name__) from None
    if isinstance(data, dict):
        token = data.get("id") or data.get("access_token") or data.get("token")
        if isinstance(token, str) and token:
            _tokens[key] = token
            return token
    raise GalleryError("HTTP 401")


def _headers(src: Source, paths: Paths, accept: str = "application/json") -> dict[str, str]:
    password = _password(src, paths)
    if src.type == "immich":
        if not password:
            raise GalleryError("HTTP 401")
        return {"Accept": accept, "x-api-key": password}
    if not password:
        raise GalleryError("HTTP 401")
    token = (_login_photoprism(_api(src.url, "/api/v1"), src, password)
             if src.user else password)
    return {"Accept": accept, "X-Auth-Token": token}


def _request(url: str, headers: dict[str, str], data: bytes | None = None) -> Any:
    request = urllib.request.Request(url, data=data, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:  # noqa: S310
            return json.load(response)
    except urllib.error.HTTPError as exc:
        raise GalleryError(f"HTTP {exc.code}") from None
    except Exception as exc:
        raise GalleryError(type(exc).__name__) from None


def _post_json(url: str, headers: dict[str, str], body: dict[str, Any]) -> Any:
    return _request(url, {**headers, "Content-Type": "application/json"},
                    json.dumps(body).encode())


def _timestamp(value: str | int | float | None) -> int:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return int(value)
    if not isinstance(value, str) or not value:
        return 0
    text = value.strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return int(dt.timestamp())
    except ValueError:
        return 0


def _entry(uid: str, name: str, size: Any, date: Any) -> tuple[str, int, int] | None:
    if not isinstance(uid, str) or not uid or not isinstance(name, str) or not name:
        return None
    safe = uploads.safe_name(name)
    if not imaging.is_image(safe):
        if "." not in safe:
            safe += ".jpg"
        else:
            return None
    try:
        bytes_ = int(size) if size is not None else 0
    except (TypeError, ValueError):
        bytes_ = 0
    return f"{uid}/{safe}", max(0, bytes_), _timestamp(date)


def _immich_album_id(api: str, headers: dict[str, str], wanted: str) -> str:
    quoted = urllib.parse.quote(wanted, safe="")
    try:
        data = _request(f"{api}/albums/{quoted}", headers)
        if isinstance(data, dict) and data.get("id"):
            return str(data["id"])
    except GalleryError as exc:
        if str(exc) != "HTTP 404":
            raise
    data = _request(f"{api}/albums?name={urllib.parse.quote(wanted, safe='')}", headers)
    albums = data.get("albums") if isinstance(data, dict) else data
    if isinstance(albums, list):
        for album in albums:
            if isinstance(album, dict) and str(album.get("albumName", "")).casefold() \
                    == wanted.casefold() and album.get("id"):
                return str(album["id"])
    raise GalleryError("album not found")


def _immich_assets(api: str, headers: dict[str, str], album: str) -> list[dict[str, Any]]:
    if album:
        album_id = _immich_album_id(api, headers, album)
        data = _request(f"{api}/albums/{urllib.parse.quote(album_id, safe='')}", headers)
        assets = data.get("assets") if isinstance(data, dict) else []
        return [a for a in assets if isinstance(a, dict)] if isinstance(assets, list) else []
    out: list[dict[str, Any]] = []
    page = 1
    while page <= 10_000:
        data = _post_json(f"{api}/search/metadata", headers, {"page": page, "size": 1000})
        box = data.get("assets") if isinstance(data, dict) else None
        if isinstance(box, dict):
            items = box.get("items")
            next_page = box.get("nextPage")
        elif isinstance(box, list):
            items, next_page = box, None
        else:
            items, next_page = data, None
        if not isinstance(items, list) or not items:
            break
        out.extend(a for a in items if isinstance(a, dict))
        if not next_page:
            break
        try:
            page = int(next_page)
        except (TypeError, ValueError):
            break
    return out


def _immich_entries(src: Source, paths: Paths, max_bytes: int) -> list[tuple[str, int, int]]:
    api = _api(src.url, "/api")
    headers = _headers(src, paths)
    out = []
    for asset in _immich_assets(api, headers, src.path.strip()):
        if str(asset.get("type", "IMAGE")).upper() == "VIDEO":
            continue
        exif = asset.get("exifInfo") if isinstance(asset.get("exifInfo"), dict) else {}
        entry = _entry(asset.get("id", ""),
                       asset.get("originalFileName") or asset.get("fileName") or "",
                       asset.get("fileSizeInByte") or asset.get("size"),
                       asset.get("fileCreatedAt") or exif.get("dateTimeOriginal")
                       or asset.get("updatedAt"))
        if entry and (entry[1] == 0 or entry[1] <= max_bytes):
            out.append(entry)
    return out


def _photoprism_entries(src: Source, paths: Paths,
                         max_bytes: int) -> list[tuple[str, int, int]]:
    api = _api(src.url, "/api/v1")
    headers = _headers(src, paths)
    out: list[tuple[str, int, int]] = []
    offset = 0
    count = 1000
    query = src.path.strip()
    while offset < 100_000:
        params: dict[str, Any] = {"count": count, "offset": offset,
                                  "merged": "true", "primary": "true"}
        if query:
            params["q"] = query
        data = _request(f"{api}/photos?{urllib.parse.urlencode(params)}", headers)
        items = data if isinstance(data, list) else (
            data.get("photos") if isinstance(data, dict) else None)
        if not isinstance(items, list) or not items:
            break
        for photo in items:
            if not isinstance(photo, dict):
                continue
            uid = photo.get("UID") or photo.get("FileUID")
            if photo.get("Type") == "video":
                continue
            files = photo.get("Files") if isinstance(photo.get("Files"), list) else []
            primary = next((f for f in files if isinstance(f, dict) and f.get("Primary")),
                           next((f for f in files if isinstance(f, dict)), {}))
            name = (photo.get("FileName") or photo.get("OriginalName") or photo.get("Name")
                    or (primary.get("Name") if isinstance(primary, dict) else ""))
            if isinstance(name, str):
                name = os.path.basename(name)
            size = (primary.get("Size") if isinstance(primary, dict) else None) \
                or photo.get("FileSize") or 0
            entry = _entry(uid or "", name or "", size,
                           photo.get("TakenAt") or photo.get("CreatedAt"))
            if entry and (entry[1] == 0 or entry[1] <= max_bytes):
                out.append(entry)
        if len(items) < count:
            break
        offset += len(items)
    return out


def list_entries(src: Source, paths: Paths, max_file_mb: int = 100
                  ) -> list[tuple[str, int, int]]:
    """The listed pictures of an Immich or PhotoPrism source for ``cache.apply_listing``."""
    if src.type not in GALLERY_TYPES:
        raise GalleryError("not a gallery source")
    max_bytes = max(0, max_file_mb) * 1024**2
    if src.type == "immich":
        return _immich_entries(src, paths, max_bytes)
    return _photoprism_entries(src, paths, max_bytes)


def _stream(url: str, headers: dict[str, str], max_bytes: int, timeout: float) -> Iterator[bytes]:
    request = urllib.request.Request(url, headers=headers)
    try:
        response = urllib.request.urlopen(request, timeout=timeout)  # noqa: S310
    except urllib.error.HTTPError as exc:
        raise GalleryError(f"HTTP {exc.code}") from None
    except Exception as exc:
        raise GalleryError(type(exc).__name__) from None
    total = 0
    with response:
        while chunk := response.read(CHUNK):
            total += len(chunk)
            if total > max_bytes:
                raise GalleryError("larger than the limit")
            yield chunk


def stream_original(src: Source, relpath: str, paths: Paths,
                    max_bytes: int, timeout: float = TIMEOUT_S) -> Iterator[bytes]:
    uid = relpath.split("/", 1)[0]
    headers = _headers(src, paths, "*/*")
    if src.type == "immich":
        api = _api(src.url, "/api")
        yield from _stream(f"{api}/assets/{urllib.parse.quote(uid, safe='')}/original",
                           headers, max_bytes, timeout)
        return
    api = _api(src.url, "/api/v1")
    yield from _stream(f"{api}/photos/{urllib.parse.quote(uid, safe='')}/dl",
                       headers, max_bytes, timeout)


def test(src: Source, paths: Paths) -> tuple[bool, str]:
    try:
        entries = list_entries(src, paths)
    except GalleryError as exc:
        return False, str(exc)
    return True, f"0/{len(entries)}"
