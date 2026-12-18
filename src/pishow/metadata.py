# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""Read EXIF, XMP and IPTC metadata with Pillow alone (no exiftool, no compiled extras)."""

from __future__ import annotations

import logging
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime
from fractions import Fraction
from typing import Any

from PIL import Image, IptcImagePlugin

log = logging.getLogger(__name__)

# EXIF tag numbers (Pillow 9.4 has no ExifTags.Base enum for all of them)
_MAKE, _MODEL, _DATETIME, _DESCRIPTION, _ORIENTATION = 0x010F, 0x0110, 0x0132, 0x010E, 0x0112
_ARTIST = 0x013B
_EXIF_IFD, _GPS_IFD = 0x8769, 0x8825
_DATETIME_ORIGINAL, _EXPOSURE, _FNUMBER, _ISO = 0x9003, 0x829A, 0x829D, 0x8827
_FOCAL, _LENS_MODEL = 0x920A, 0xA434
_XP_TITLE, _XP_COMMENT, _XP_KEYWORDS, _RATING = 0x9C9B, 0x9C9C, 0x9C9E, 0x4746

_NS = {
    "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
    "dc": "http://purl.org/dc/elements/1.1/",
    "xmp": "http://ns.adobe.com/xap/1.0/",
    "photoshop": "http://ns.adobe.com/photoshop/1.0/",
    "exif": "http://ns.adobe.com/exif/1.0/",
    "Iptc4xmpCore": "http://iptc.org/std/Iptc4xmpCore/1.0/xmlns/",
}
_XMP_APP1 = b"http://ns.adobe.com/xap/1.0/\x00"


@dataclass
class Metadata:
    width: int | None = None
    height: int | None = None
    taken_at: str | None = None  # ISO 8601 local time as recorded by the camera
    camera: str | None = None
    artist: str | None = None  # photographer / creator
    lens: str | None = None
    exposure_time: str | None = None  # "1/250"
    f_number: float | None = None
    iso: int | None = None
    focal_length: float | None = None
    gps_lat: float | None = None
    gps_lon: float | None = None
    title: str | None = None
    description: str | None = None
    keywords: list[str] = field(default_factory=list)
    rating: int | None = None
    place: str | None = None  # "Sublocation, City, Country" as written by Lightroom, digiKam


def _place(parts: list[str | None]) -> str | None:
    seen: list[str] = []
    for part in parts:
        if part and part not in seen:
            seen.append(part)
    return ", ".join(seen) or None


def _text(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, bytes):
        value = value.decode("utf-8", "replace")
    text = str(value).replace("\x00", "").strip()
    return text or None


def _xp(value: Any) -> str | None:
    """Windows XP* tags: UTF-16LE in a byte tuple."""
    if isinstance(value, tuple):
        value = bytes(value)
    if isinstance(value, bytes):
        return _text(value.decode("utf-16-le", "replace"))
    return _text(value)


def _float(value: Any) -> float | None:
    try:
        if isinstance(value, tuple) and len(value) == 2:
            return float(value[0]) / float(value[1]) if value[1] else None
        return float(value)
    except (TypeError, ValueError, ZeroDivisionError):
        return None


def parse_exif_datetime(value: Any) -> str | None:
    text = _text(value)
    if not text:
        return None
    for fmt in ("%Y:%m:%d %H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y:%m:%d %H:%M", "%Y-%m-%dT%H:%M:%S"):
        try:
            dt = datetime.strptime(text[:19], fmt)
        except ValueError:
            continue
        if dt.year < 1850:  # "0000:00:00 00:00:00" and similar placeholders
            return None
        return dt.isoformat(timespec="seconds")
    return None


def parse_xmp_datetime(value: str | None) -> str | None:
    if not value:
        return None
    text = value.strip()
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt.replace(tzinfo=None).isoformat(timespec="seconds")


def format_exposure(value: Any) -> str | None:
    seconds = _float(value)
    if not seconds or seconds <= 0:
        return None
    if seconds >= 1:
        return f"{seconds:g}"
    frac = Fraction(seconds).limit_denominator(16000)
    if frac.numerator != 1:
        frac = Fraction(1, round(1 / seconds))
    return f"{frac.numerator}/{frac.denominator}"


def _gps_coord(values: Any, ref: Any) -> float | None:
    try:
        d, m, s = (_float(v) for v in values)
    except (TypeError, ValueError):
        return None
    if d is None or m is None or s is None:
        return None
    coord = d + m / 60 + s / 3600
    if _text(ref) in ("S", "W"):
        coord = -coord
    return round(coord, 6)


def _from_exif(img: Image.Image, md: Metadata) -> None:
    exif = img.getexif()
    if not exif:
        return
    sub = exif.get_ifd(_EXIF_IFD)
    gps = exif.get_ifd(_GPS_IFD)
    make, model = _text(exif.get(_MAKE)), _text(exif.get(_MODEL))
    if model and make and not model.lower().startswith(make.split()[0].lower()):
        md.camera = f"{make} {model}"
    else:
        md.camera = model or make
    md.artist = _text(exif.get(_ARTIST))
    md.lens = _text(sub.get(_LENS_MODEL))
    md.taken_at = parse_exif_datetime(sub.get(_DATETIME_ORIGINAL)) or parse_exif_datetime(
        exif.get(_DATETIME)
    )
    md.exposure_time = format_exposure(sub.get(_EXPOSURE))
    md.f_number = _float(sub.get(_FNUMBER))
    iso = sub.get(_ISO)
    if isinstance(iso, tuple):
        iso = iso[0] if iso else None
    md.iso = int(iso) if isinstance(iso, int | float) and iso > 0 else None
    md.focal_length = _float(sub.get(_FOCAL))
    md.description = _text(exif.get(_DESCRIPTION)) or _xp(exif.get(_XP_COMMENT))
    md.title = _xp(exif.get(_XP_TITLE))
    keywords = _xp(exif.get(_XP_KEYWORDS))
    if keywords:
        md.keywords = [k.strip() for k in keywords.split(";") if k.strip()]
    rating = exif.get(_RATING)
    if isinstance(rating, int) and 0 <= rating <= 5:
        md.rating = rating
    if gps:
        md.gps_lat = _gps_coord(gps.get(2), gps.get(1))
        md.gps_lon = _gps_coord(gps.get(4), gps.get(3))
    if md.gps_lat is not None and md.gps_lon is not None and md.gps_lat == md.gps_lon == 0:
        md.gps_lat = md.gps_lon = None


def _xmp_packet(img: Image.Image) -> bytes | None:
    raw = img.info.get("xmp") or img.info.get("XML:com.adobe.xmp")
    if raw:
        return raw.encode() if isinstance(raw, str) else raw
    for marker, payload in getattr(img, "applist", []):
        if marker == "APP1" and payload.startswith(_XMP_APP1):
            return payload[len(_XMP_APP1) :]
    return None


def _xmp_values(root: ET.Element, tag: str) -> list[str]:
    """Values of a property, whether it is an element, an rdf:Alt/Bag/Seq or an attribute."""
    prefix, name = tag.split(":")
    qname = f"{{{_NS[prefix]}}}{name}"
    values: list[str] = []
    for desc in root.iter(f"{{{_NS['rdf']}}}Description"):
        if qname in desc.attrib:
            values.append(desc.attrib[qname])
        for el in desc.findall(qname):
            items = el.findall(".//rdf:li", _NS)
            if items:
                values.extend(li.text or "" for li in items)
            elif el.text and el.text.strip():
                values.append(el.text)
    return [v.strip() for v in values if v and v.strip()]


def _from_xmp(img: Image.Image, md: Metadata) -> None:
    packet = _xmp_packet(img)
    if not packet:
        return
    start = packet.find(b"<x:xmpmeta")
    end = packet.rfind(b"</x:xmpmeta>")
    if start < 0 or end < 0:
        return
    try:
        root = ET.fromstring(packet[start : end + len(b"</x:xmpmeta>")])
    except ET.ParseError:
        return
    title = _xmp_values(root, "dc:title")
    description = _xmp_values(root, "dc:description")
    creator = _xmp_values(root, "dc:creator")
    keywords = _xmp_values(root, "dc:subject")
    rating = _xmp_values(root, "xmp:Rating")
    md.title = title[0] if title else md.title
    md.description = description[0] if description else md.description
    md.artist = creator[0] if creator else md.artist
    if keywords:
        md.keywords = keywords
    if rating:
        try:
            value = round(float(rating[0]))
            md.rating = value if 0 <= value <= 5 else md.rating
        except ValueError:
            pass
    md.place = md.place or _place([
        next(iter(_xmp_values(root, tag)), None)
        for tag in ("Iptc4xmpCore:Location", "photoshop:City", "photoshop:Country")])
    if not md.taken_at:
        for tag in ("exif:DateTimeOriginal", "photoshop:DateCreated", "xmp:CreateDate"):
            found = _xmp_values(root, tag)
            if found and (parsed := parse_xmp_datetime(found[0])):
                md.taken_at = parsed
                break


def _from_iptc(img: Image.Image, md: Metadata) -> None:
    try:
        iptc = IptcImagePlugin.getiptcinfo(img)
    except Exception:  # broken IPTC blocks are common; they are not worth a failure
        return
    if not iptc:
        return

    def get(key: tuple[int, int]) -> list[str]:
        value = iptc.get(key)
        if value is None:
            return []
        items = value if isinstance(value, list) else [value]
        return [t for t in (_text(v) for v in items) if t]

    md.title = md.title or next(iter(get((2, 5))), None)
    md.description = md.description or next(iter(get((2, 120))), None)
    md.artist = md.artist or next(iter(get((2, 80))), None)
    if not md.keywords:
        md.keywords = get((2, 25))
    md.place = md.place or _place(
        [next(iter(get(key)), None) for key in ((2, 92), (2, 90), (2, 101))])


def read_metadata(img: Image.Image) -> Metadata:
    """Metadata of an opened image. Size is the displayed size (orientation applied)."""
    md = Metadata()
    width, height = img.size
    try:
        orientation = img.getexif().get(_ORIENTATION, 1)
    except Exception:
        orientation = 1
    if orientation in (5, 6, 7, 8):
        width, height = height, width
    md.width, md.height = width, height
    for reader in (_from_exif, _from_xmp, _from_iptc):
        try:
            reader(img, md)
        except Exception as exc:  # metadata must never stop indexing
            log.debug("metadata: %s failed: %s", reader.__name__, exc)
    if md.title and md.description and md.title == md.description:
        md.description = None
    return md
