# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""German and English texts (locales/*.json) and date formatting without Babel.

Both dictionaries must have the same keys; tests/test_i18n.py checks that.
"""

from __future__ import annotations

import json
import os
from datetime import date, datetime
from functools import cache
from importlib import resources
from typing import Any

LANGS = ("de", "en")
DEFAULT_LANG = "en"


@cache
def catalog(lang: str) -> dict[str, Any]:
    text = resources.files("pishow").joinpath(f"locales/{lang}.json").read_text("utf-8")
    return json.loads(text)


def system_language() -> str:
    """Language of the system locale (LANG / LC_ALL), for the display."""
    for var in ("LC_ALL", "LC_MESSAGES", "LANG"):
        value = os.environ.get(var, "")
        if value[:2].lower() in LANGS:
            return value[:2].lower()
    return DEFAULT_LANG


def pick_language(accept_language: str | None) -> str:
    """Best match from an Accept-Language header."""
    best, best_q = DEFAULT_LANG, -1.0
    for part in (accept_language or "").split(","):
        bits = part.strip().split(";")
        tag = bits[0].strip()[:2].lower()
        q = 1.0
        for b in bits[1:]:
            if b.strip().startswith("q="):
                try:
                    q = float(b.strip()[2:])
                except ValueError:
                    q = 0
        if tag in LANGS and q > best_q:
            best, best_q = tag, q
    return best


def t(lang: str, key: str, **kwargs: Any) -> str:
    """The text ``key``; with ``n=1`` the variant ``<key>_1`` if there is one."""
    lang = lang if lang in LANGS else DEFAULT_LANG
    if kwargs.get("n") == 1 and f"{key}_1" in catalog(lang):
        key = f"{key}_1"
    value = catalog(lang).get(key)
    if value is None:
        value = catalog(DEFAULT_LANG).get(key, key)
    if kwargs and isinstance(value, str):
        try:
            return value.format(**kwargs)
        except (KeyError, IndexError, ValueError):
            return value
    return value


def number(lang: str, value: float, digits: int = 1) -> str:
    """A number with a fixed count of decimals, with a decimal comma in German."""
    text = f"{value:.{digits}f}"
    return text.replace(".", ",") if lang == "de" else text


def size(lang: str, value: int) -> str:
    """Bytes as MB below 1 GB, else GB with 1 decimal."""
    if value < 1024**3:
        return f"{round(value / 1024**2)} MB"
    return f"{number(lang, value / 1024**3)} GB"


def _parts(dt: date) -> dict[str, Any]:
    parts: dict[str, Any] = {
        "day": dt.day, "d": dt.day, "dd": f"{dt.day:02d}", "m": dt.month,
        "mm": f"{dt.month:02d}", "year": dt.year,
    }
    if isinstance(dt, datetime):
        parts.update(hh=f"{dt.hour:02d}", minute=f"{dt.minute:02d}")
    return parts


def format_date(lang: str, value: date, style: str = "long") -> str:
    months = t(lang, "months")
    parts = _parts(value)
    parts["month"] = months[value.month - 1]
    return t(lang, "date_long" if style == "long" else "date_short", **parts)


def format_time(lang: str, value: datetime) -> str:
    return t(lang, "time", **_parts(value))


def age(lang: str, then: datetime, now: datetime) -> str:
    """How long ago, finer for recent pictures (webcams): "5 min ago", "yesterday", …"""
    seconds = (now - then).total_seconds()
    if seconds < 60:
        return t(lang, "age_now")
    if seconds < 3600:
        return t(lang, "age_minutes", n=int(seconds // 60))
    if seconds < 86400:
        return t(lang, "age_hours", n=int(seconds // 3600))
    days = (now.date() - then.date()).days
    if days <= 1:
        return t(lang, "age_yesterday")
    if days < 31:
        return t(lang, "age_days", n=days)
    return years_ago(lang, then.date(), now.date())


def years_ago(lang: str, then: date, today: date) -> str:
    years = today.year - then.year - ((today.month, today.day) < (then.month, then.day))
    if years <= 0:
        return t(lang, "this_year")
    return t(lang, "years_ago_1") if years == 1 else t(lang, "years_ago_n", n=years)
