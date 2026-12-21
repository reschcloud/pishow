# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""Webcam directories as a picture source (ADR 0081).

A directory is a public list of webcams whose operators publish their pictures on
purpose: road administrations, a research network, a national park service, a webcam
network of the Alps. The sync job reads the list (one row per camera, with name and
place); the display loads the current picture of a camera shortly before its turn, like
a picture address (ADR 0033). Only list and picture requests are sent, never anything
that identifies the frame.
"""

from __future__ import annotations

import gzip
import html
import io
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any

from pishow.config import WEBCAM_DIRECTORIES, Source
from pishow.paths import Paths

TIMEOUT_S = 30
MAX_LIST_BYTES = 20 * 1024**2
MAX_PAGE_BYTES = 2 * 1024**2
USER_AGENT = "pishow"  # names the program, never the frame or its owner
PAGE_URL_TTL_S = 12 * 3600  # NPS: the picture address found on a camera's page
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$")

# what the screen shows under each picture; the terms of every directory ask for it
CREDITS = {
    "fotowebcam": "www.foto-webcam.eu",
    "vegvesen": "Statens vegvesen, NLOD",
    "digitraffic": "Fintraffic / digitraffic.fi, CC BY 4.0",
    "hpwren": "HPWREN, hpwren.ucsd.edu",
    "nps": "National Park Service",
    "windy": "Webcams provided by windy.com",
}
LISTS = {
    "fotowebcam": "https://www.foto-webcam.eu/webcam/include/metadata.php",
    "vegvesen": "https://ogckart-sn1.atlas.vegvesen.no/datex_3_1/ows?service=WFS"
                "&version=1.0.0&request=GetFeature&typeName=datex_3_1%3ACctvSimple"
                "&outputFormat=application%2Fjson&srsname=EPSG:4326",
    "digitraffic": "https://tie.digitraffic.fi/api/weathercam/v1/stations",
    "hpwren": "https://www.hpwren.ucsd.edu/cameras/sites.js",
    "nps": "https://developer.nps.gov/api/v1/webcams?limit=1000",
    "windy": "https://api.windy.com/webcams/api/v3/webcams",
}
PICTURES = {
    "fotowebcam": "https://www.foto-webcam.eu/webcam/{id}/current/1920.jpg",
    "vegvesen": "https://kamera.atlas.vegvesen.no/api/images/{id}",
    "digitraffic": "https://weathercam.digitraffic.fi/{id}.jpg",
    "hpwren": "https://cdn.hpwren.ucsd.edu/RT/{id}.jpg",
    "nps": "https://www.nps.gov/media/webcam/view.htm?id={id}",  # a page with the picture
    "windy": "https://api.windy.com/webcams/api/v3/webcams/{id}?include=images",
}
NEEDS_KEY = ("nps", "windy")
# Windy: 50 cameras a page; the free key reads up to offset 1000
WINDY_PAGE = 50
WINDY_MAX_OFFSET = 1000
WINDY_CATEGORIES = ("airport", "beach", "building", "city", "coast", "forest", "lake",
                    "landscape", "meteo", "mountain", "observatory", "port", "river",
                    "sportArea", "square", "traffic", "village")
# the picture addresses of Windy carry a token that ends after 10 minutes
WINDY_URL_TTL_S = 5 * 60

_page_urls: dict[str, tuple[str, float]] = {}
_page_lock = threading.Lock()


class WebcamError(RuntimeError):
    pass


@dataclass
class Camera:
    id: str
    title: str
    place: str = ""
    lat: float | None = None
    lon: float | None = None
    keywords: str = ""  # for the filter and the word filter, not shown on the screen

    @property
    def relpath(self) -> str:
        return f"{self.id}.jpg"


def camera_id(relpath: str) -> str:
    return relpath.removesuffix(".jpg")


def _key(src: Source, paths: Paths) -> str:
    from pishow.credentials import source_password

    return source_password(src.id, paths)


def _get(url: str, headers: dict[str, str] | None = None, limit: int = MAX_LIST_BYTES) -> bytes:
    """GET with gzip (Digitraffic answers 406 without it), at most ``limit`` bytes."""
    request = urllib.request.Request(url, headers={
        "User-Agent": USER_AGENT, "Accept-Encoding": "gzip", **(headers or {})})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:  # noqa: S310
            body = response.read(limit + 1)
            packed = response.headers.get("Content-Encoding", "").lower() == "gzip"
        if len(body) <= limit and packed:
            with gzip.GzipFile(fileobj=io.BytesIO(body)) as unpacked:
                body = unpacked.read(limit + 1)
    except urllib.error.HTTPError as exc:
        raise WebcamError(f"HTTP {exc.code}") from None
    except Exception as exc:
        raise WebcamError(type(exc).__name__) from None
    if len(body) > limit:
        raise WebcamError("answer too large")
    return body


def _json(body: bytes) -> Any:
    try:
        return json.loads(body)
    except ValueError:
        raise WebcamError("unexpected answer") from None


def _number(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number and abs(number) <= 180 else None


def _text(*parts: Any) -> str:
    return " · ".join(str(p).strip() for p in parts if isinstance(p, str) and p.strip())


# ------------------------------------------------------------------ the directories
def _fotowebcam(src: Source, paths: Paths) -> list[Camera]:
    data = _json(_get(LISTS["fotowebcam"]))
    cams = data.get("cams") if isinstance(data, dict) else None
    if not isinstance(cams, list):
        raise WebcamError("unexpected answer")
    out = []
    for cam in cams:
        if not isinstance(cam, dict) or cam.get("offline") or cam.get("hidden"):
            continue
        # cameras of partner sites (other addresses) have terms of their own
        host = urllib.parse.urlsplit(str(cam.get("imgurl", ""))).hostname
        if host != "www.foto-webcam.eu":
            continue
        country = str(cam.get("country") or "").upper()
        out.append(Camera(str(cam.get("id", "")), str(cam.get("title") or cam.get("name") or ""),
                          "", _number(cam.get("latitude")), _number(cam.get("longitude")),
                          ", ".join(x.strip() for x in str(cam.get("keywords") or "").split(",")
                                    if x.strip())
                          + (f", {country}" if country.isalpha() else "")))
    return out


def _vegvesen(src: Source, paths: Paths) -> list[Camera]:
    data = _json(_get(LISTS["vegvesen"]))
    features = data.get("features") if isinstance(data, dict) else None
    if not isinstance(features, list):
        raise WebcamError("unexpected answer")
    out = []
    for feature in features:
        if not isinstance(feature, dict) or not isinstance(feature.get("properties"), dict):
            continue
        props = feature["properties"]
        if not props.get("stillImageUrl"):
            continue
        coords = (feature.get("geometry") or {}).get("coordinates") or []
        lon, lat = (coords + [None, None])[:2] if isinstance(coords, list) else (None, None)
        toward = str(props.get("orientationDescription") or "").strip()
        out.append(Camera(str(props.get("cameraId", "")), str(props.get("description") or ""),
                          _text(props.get("roadNumber"), f"→ {toward}" if toward else ""),
                          _number(lat), _number(lon)))
    return out


def _digitraffic(src: Source, paths: Paths) -> list[Camera]:
    data = _json(_get(LISTS["digitraffic"], {"Accept": "application/json",
                                            "Digitraffic-User": USER_AGENT}))
    features = data.get("features") if isinstance(data, dict) else None
    if not isinstance(features, list):
        raise WebcamError("unexpected answer")
    out = []
    for feature in features:
        props = feature.get("properties") if isinstance(feature, dict) else None
        if not isinstance(props, dict) or props.get("collectionStatus") != "GATHERING":
            continue
        coords = (feature.get("geometry") or {}).get("coordinates") or []
        lon, lat = (coords + [None, None])[:2] if isinstance(coords, list) else (None, None)
        raw = str(props.get("name") or "")
        road, _, rest = raw.partition("_")
        if not re.match(r"^[a-z]+\d+$", road):  # "vt2_Karkkila_Korpi": road 2, Karkkila Korpi
            road, rest = "", raw
        name = rest.replace("_", " ").strip() or raw
        presets = [p for p in props.get("presets") or []
                   if isinstance(p, dict) and p.get("inCollection") and p.get("id")]
        for n, preset in enumerate(presets, 1):
            title = f"{name} ({n}/{len(presets)})" if len(presets) > 1 else name
            out.append(Camera(str(preset["id"]), title, road.upper(), _number(lat),
                              _number(lon)))
    return out


def _hpwren(src: Source, paths: Paths) -> list[Camera]:
    text = _get(LISTS["hpwren"]).decode("utf-8", "replace")
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise WebcamError("unexpected answer")
    sites = _json(text[start:end + 1].encode())
    if not isinstance(sites, dict):
        raise WebcamError("unexpected answer")
    out = []
    for site in sites.values():
        if not isinstance(site, dict) or not isinstance(site.get("cams"), dict):
            continue
        for cam_id, cam in site["cams"].items():
            if not isinstance(cam, dict) or (cam.get("active"), cam.get("experimental"),
                                             cam.get("imager"), cam.get("owner")) != (
                    "y", "n", "color", "hpwren"):
                continue  # PTZ cameras of other owners have other terms
            parts = str(cam_id).split("-")
            facing = parts[1].upper() if len(parts) > 2 and len(parts[1]) <= 2 else ""
            name = str(cam.get("name") or site.get("name") or cam_id)
            out.append(Camera(str(cam_id), f"{name} ({facing})" if facing else name,
                              "California", _number(site.get("lat")),
                              _number(site.get("long"))))
    return out


def _nps(src: Source, paths: Paths) -> list[Camera]:
    key = _key(src, paths)
    if not key:
        raise WebcamError("HTTP 401")
    data = _json(_get(LISTS["nps"], {"X-Api-Key": key, "Accept": "application/json"}))
    items = data.get("data") if isinstance(data, dict) else None
    if not isinstance(items, list):
        raise WebcamError("unexpected answer")
    out = []
    for cam in items:
        if not isinstance(cam, dict) or cam.get("status") != "Active" or cam.get("isStreaming"):
            continue
        # cameras with a page of their own; air quality pages show several cameras
        if "/media/webcam/view.htm" not in str(cam.get("url", "")):
            continue
        parks = cam.get("relatedParks") if isinstance(cam.get("relatedParks"), list) else []
        park = parks[0].get("fullName", "") if parks and isinstance(parks[0], dict) else ""
        out.append(Camera(str(cam.get("id", "")), str(cam.get("title") or ""), park,
                          _number(cam.get("latitude")), _number(cam.get("longitude"))))
    return out


def windy_query(text: str) -> tuple[list[str], list[str], list[str]]:
    """The filter of a Windy source: two letters are a country (``AT``), a category name
    (``mountain``) a category; both go to Windy. The other words filter the names."""
    countries, categories, words = [], [], []
    by_name = {c.casefold(): c for c in WINDY_CATEGORIES}
    for term in filter_terms(text):
        if re.fullmatch(r"[a-z]{2}", term):
            countries.append(term.upper())
        elif term in by_name:
            categories.append(by_name[term])
        else:
            words.append(term)
    return countries[:10], categories[:10], words


def _windy(src: Source, paths: Paths) -> list[Camera]:
    key = _key(src, paths)
    if not key:
        raise WebcamError("HTTP 401")
    countries, categories, _ = windy_query(src.path)
    query = {"limit": str(WINDY_PAGE), "include": "location", "sortKey": "popularity",
             "sortDirection": "desc"}
    if countries:
        query["countries"] = ",".join(countries)
    if categories:
        query["categories"] = ",".join(categories)
        query["categoryOperation"] = "or"
    out: list[Camera] = []
    for offset in range(0, WINDY_MAX_OFFSET + 1, WINDY_PAGE):
        url = f"{LISTS['windy']}?{urllib.parse.urlencode({**query, 'offset': str(offset)})}"
        data = _json(_get(url, {"x-windy-api-key": key, "Accept": "application/json"}))
        cams = data.get("webcams") if isinstance(data, dict) else None
        if not isinstance(cams, list):
            raise WebcamError("unexpected answer")
        for cam in cams:
            if not isinstance(cam, dict) or cam.get("status") != "active":
                continue
            loc = cam.get("location") if isinstance(cam.get("location"), dict) else {}
            out.append(Camera(str(cam.get("webcamId", "")).removesuffix(".0"),
                              str(cam.get("title") or ""),
                              _text(loc.get("city"), loc.get("region"), loc.get("country")),
                              _number(loc.get("latitude")), _number(loc.get("longitude")),
                              str(loc.get("country_code") or "")))
        total = data.get("total")
        if len(cams) < WINDY_PAGE or (isinstance(total, int) and offset + WINDY_PAGE >= total):
            break
    return out


READERS = {"fotowebcam": _fotowebcam, "vegvesen": _vegvesen, "digitraffic": _digitraffic,
           "hpwren": _hpwren, "nps": _nps, "windy": _windy}
assert set(READERS) == set(WEBCAM_DIRECTORIES)


def matches(cam: Camera, terms: list[str]) -> bool:
    text = f"{cam.title} {cam.place} {cam.keywords} {cam.id}".casefold()
    return not terms or any(term in text for term in terms)


def filter_terms(text: str) -> list[str]:
    """The words of the filter field: one term per comma or line; a camera passes when
    its name or place contains one of them."""
    return [t.strip().casefold() for t in re.split(r"[,\n]", text) if t.strip()]


def list_cameras(src: Source, paths: Paths) -> list[Camera]:
    """The cameras of the directory that pass the filter (``src.path``). An answer of
    another shape is an error, not an empty directory: an empty listing would remove every
    camera of the source (ADR 0022)."""
    reader = READERS.get(src.directory)
    if reader is None:
        raise WebcamError("unknown directory")
    cams = [c for c in reader(src, paths) if _ID.match(c.id) and c.title.strip()]
    if not cams:
        raise WebcamError("unexpected answer")
    terms = windy_query(src.path)[2] if src.directory == "windy" else filter_terms(src.path)
    seen: set[str] = set()
    out = []
    for cam in cams:
        if cam.id not in seen and matches(cam, terms):
            seen.add(cam.id)
            out.append(cam)
    return out


def picture_url(src: Source, relpath: str, paths: Paths | None = None) -> str:
    """The address of the current picture of a camera. NPS cameras show it on a page of
    their own: it is read from there and kept for 12 hours. Windy gives it per camera
    with a token that ends after 10 minutes: it is asked again after 5 minutes."""
    cam = camera_id(relpath)
    if not _ID.match(cam) or src.directory not in PICTURES:
        raise WebcamError("unknown camera")
    url = PICTURES[src.directory].format(id=urllib.parse.quote(cam, safe=""))
    if src.directory not in ("nps", "windy"):
        return url
    ttl = PAGE_URL_TTL_S if src.directory == "nps" else WINDY_URL_TTL_S
    with _page_lock:
        known = _page_urls.get(f"{src.id}/{cam}")
        if known and time.monotonic() - known[1] < ttl:
            return known[0]
    if src.directory == "nps":
        page = _get(url, {"Accept": "text/html"}, MAX_PAGE_BYTES).decode("utf-8", "replace")
        found = page_picture(page)
        if not found:
            raise WebcamError("no picture on the camera page")
    else:
        key = _key(src, paths) if paths is not None else ""
        if not key:
            raise WebcamError("HTTP 401")
        found = windy_picture(_json(_get(url, {"x-windy-api-key": key,
                                               "Accept": "application/json"},
                                         MAX_PAGE_BYTES)))
        if not found:
            raise WebcamError("no picture for the camera")
    with _page_lock:
        _page_urls[f"{src.id}/{cam}"] = (found, time.monotonic())
    return found


def windy_picture(data: Any) -> str:
    """The largest current picture Windy offers for a camera (the free key gets small
    ones only)."""
    images = data.get("images") if isinstance(data, dict) else None
    current = images.get("current") if isinstance(images, dict) else None
    if not isinstance(current, dict):
        return ""
    sizes = images.get("sizes") if isinstance(images.get("sizes"), dict) else {}

    def width(name: str) -> float:
        size = sizes.get(name)
        value = size.get("width") if isinstance(size, dict) else 0
        return value if isinstance(value, (int, float)) else 0

    for name in sorted(current, key=width, reverse=True):
        url = current[name]
        parts = urllib.parse.urlsplit(url) if isinstance(url, str) else None
        if parts and parts.scheme == "https" and parts.hostname:
            return url
    return ""


def page_picture(page: str) -> str:
    """The picture of an NPS camera page (``<img id="webcamRefreshImage" src=…>``)."""
    for tag in re.findall(r"<img\b[^>]*>", page, re.I | re.S):
        if 'id="webcamRefreshImage"' not in tag:
            continue
        m = re.search(r'\bsrc="([^"]+)"', tag)
        url = html.unescape(m.group(1)).strip() if m else ""
        url = urllib.parse.urljoin("https://www.nps.gov/", url)
        parts = urllib.parse.urlsplit(url)
        if parts.scheme in ("http", "https") and parts.hostname:
            return url
    return ""


def headers(src: Source) -> dict[str, str]:
    """Headers for the picture requests of a directory."""
    out = {"User-Agent": USER_AGENT}
    if src.directory == "digitraffic":
        out["Digitraffic-User"] = USER_AGENT
    return out


def test(src: Source, paths: Paths) -> tuple[bool, str]:
    try:
        cams = list_cameras(src, paths)
    except WebcamError as exc:
        return False, str(exc)
    return True, f"0/{len(cams)}"
