# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""Turn the overlay template into text lines for one image.

Placeholders are written as {name}. Unknown or empty placeholders become empty text; a
line that ends up empty is dropped, and separators left dangling by an empty value
("2024 · " or " – Berlin") are removed.
"""

from __future__ import annotations

import re
import string
from collections.abc import Mapping
from datetime import date, datetime
from pathlib import PurePath
from typing import Any

from pishow import geo, i18n

PLACEHOLDERS = (
    "title", "description", "date", "date_short", "time", "year", "month", "years_ago", "age",
    "camera", "lens", "exposure", "keywords", "rating", "place", "filename", "folder", "source",
)

_SEPARATORS = r"[·•|,;/–—-]"
_EDGE = re.compile(rf"^(\s*{_SEPARATORS}\s*)+|(\s*{_SEPARATORS}\s*)+$")
_DOUBLE = re.compile(rf"(\s*{_SEPARATORS}\s*)(?:\s*{_SEPARATORS}\s*)+")


def _taken(row: Mapping[str, Any]) -> datetime | None:
    value = row.get("taken_at")
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _exposure(row: Mapping[str, Any]) -> str:
    parts = []
    if row.get("exposure_time"):
        parts.append(f"{row['exposure_time']} s")
    if row.get("f_number"):
        parts.append(f"f/{row['f_number']:g}")
    if row.get("iso"):
        parts.append(f"ISO {row['iso']}")
    if row.get("focal_length"):
        parts.append(f"{row['focal_length']:g} mm")
    return " · ".join(parts)


def values(row: Mapping[str, Any], lang: str, source_name: str = "",
           today: date | None = None, gps_place: bool = True) -> dict[str, str]:
    """All placeholder values of an image row (sqlite3.Row or dict)."""
    taken = _taken(row)
    relpath = PurePath(row.get("relpath") or "")
    rating = row.get("rating") or 0
    out = {name: "" for name in PLACEHOLDERS}
    out.update(
        title=row.get("title") or "",
        description=row.get("description") or "",
        camera=row.get("camera") or "",
        lens=row.get("lens") or "",
        exposure=_exposure(row),
        keywords=row.get("keywords") or "",
        place=row.get("place") or (
            geo.label(lang, row.get("geo_place"), row.get("geo_country")) if gps_place else ""),
        rating="★" * rating if rating > 0 else "",
        filename=relpath.name,
        folder=relpath.parent.name if str(relpath.parent) != "." else "",
        source=source_name,
    )
    if taken:
        out.update(
            date=i18n.format_date(lang, taken),
            date_short=i18n.format_date(lang, taken, "short"),
            time=i18n.format_time(lang, taken) if (taken.hour, taken.minute) != (0, 0) else "",
            year=str(taken.year),
            month=i18n.t(lang, "months")[taken.month - 1],
            years_ago=i18n.years_ago(lang, taken.date(), today or date.today()),
            age=i18n.age(lang, taken.replace(tzinfo=None), datetime.now()),
        )
    return out


class _Formatter(string.Formatter):
    """Plain names only: no attribute or index access, no format specs."""

    def get_field(self, field_name: str, args: Any, kwargs: Any) -> tuple[str, str]:
        return str(kwargs.get(field_name, "")), field_name

    def format_field(self, value: Any, format_spec: str) -> str:
        return str(value)

    def convert_field(self, value: Any, conversion: str | None) -> Any:
        return value


def _clean(line: str) -> str:
    # a value may hold line breaks (XMP descriptions): one overlay line is one text line,
    # and Pillow cannot lay out a line break with the baseline anchor of render._text
    line = re.sub(r"[\r\n\t\v\f\x85\u2028\u2029]+", " ", line)
    line = _DOUBLE.sub(lambda m: m.group(1), line)
    line = _EDGE.sub("", line)
    return re.sub(r"\s{2,}", " ", line).strip()


def render(template: str, vals: Mapping[str, str]) -> list[str]:
    """Lines of text for the overlay; empty list if nothing is left."""
    lines = []
    formatter = _Formatter()
    for raw in template.replace("\\n", "\n").splitlines():
        try:
            text = formatter.vformat(raw, (), dict(vals))
        except (ValueError, IndexError, AttributeError):
            text = raw  # a stray "{" – show the line as written
        text = _clean(text)
        if text:
            lines.append(text)
    return lines


def sample_values(lang: str, today: date | None = None) -> dict[str, str]:
    """Placeholder values of an invented picture, for the drawing in the settings."""
    de = lang == "de"
    row = {
        "title": "Mitternachtssonne am Fjord" if de else "Midnight sun at the fjord",
        "description": "Letzter Abend der Reise" if de else "Last evening of the trip",
        "taken_at": "2017-07-21T23:45:00", "camera": "Pixel 7", "lens": "6.8 mm",
        "exposure_time": "1/250", "f_number": 1.9, "iso": 50, "focal_length": 6.8,
        "keywords": "Sommer, Fjord" if de else "summer, fjord",
        "place": "Tromsø, Norwegen" if de else "Tromsø, Norway", "rating": 4,
        "relpath": "2017/Tromsø/IMG_2045.jpg",
    }
    return values(row, lang, "Nextcloud", today)
