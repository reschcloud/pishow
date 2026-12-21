# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""Settings in /etc/pishow/config.toml.

Loading never fails because of a bad value: unknown keys are ignored and invalid values
fall back to the default with a warning, so a typo in the file cannot keep the frame dark.
Passwords are not in this file but in credentials.toml (see credentials.py).
"""

from __future__ import annotations

import contextlib
import logging
import os
import re
import tempfile
import tomllib
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import tomli_w

log = logging.getLogger(__name__)

# the slideshow always shuffles and fades (ADR 0073); a spotlight in the live view shows
# one of these for a while, then the shuffle returns
ADHOC_MODES = ("newest", "long_unseen", "oldest", "favorites", "on_this_day", "top_rated")
ADHOC_MINUTES = (30, 60, 180, 360)
FADE_S = 3.0  # the cross-fade between two pictures, fixed (ADR 0073)
FITS = ("blur", "contain", "cover", "auto", "matching")
POSITIONS = ("bottom-left", "bottom-right", "top-left", "top-right")  # older releases
CORNERS = ("off", "map", "qr")  # bottom right: nothing, the map of the country, the QR code
ROTATIONS = (0, 90, 180, 270)
SOURCE_TYPES = ("local", "nextcloud_share", "dropbox_link", "image_url", "webdav", "sftp",
                "smb", "immich", "photoprism")
GALLERY_TYPES = ("immich", "photoprism")
DOWNLOAD_TYPES = ("dropbox_link",)  # fetched by sources/download.py, not rclone
# no sync: the display loads the picture just before it shows it (ADR 0033)
ON_DEMAND_TYPES = ("image_url",)
# a slider with 5 steps (ADR 0027); rare, normal and often keep their values of ADR 0017
WEIGHTS = ("rare", "less", "normal", "more", "often")
WEIGHT_VALUES = {"rare": 1.0, "less": 2.0, "normal": 3.0, "more": 5.0, "often": 9.0}
# favorites and new pictures, when their switch is on: how many times as often as the
# other pictures (ADR 0027, 0073)
BOOST = 4.0
RECENT_COUNT = 24  # pictures in the "Recently shown" list of the live view, fixed
NEW_DAYS = 30  # a picture is new for this many days after it came to the frame
MIN_INTERVAL_MIN = 5
# distance of the picture info, the map or QR code and the info card from their corner,
# in % of the shorter side of the screen, the same sideways and up or down ("Reset")
MARGIN_PCT = 8
STARTUP_INFO_S = 15  # the number of pictures and the web address after the start, fixed
# fonts of the picture info: "" the system font, or one shipped in server/static/fonts
FONTS = ("", "atkinson", "cabin", "crimson", "arvo", "comic")
SYNC_MODES = ("mirror", "copy")
WEBDAV_VENDORS = ("nextcloud", "owncloud", "other")
LANGUAGES = ("", "de", "en")  # "" = follow the system locale (display) / browser (web)
_TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
# Telegram chat IDs: numbers (groups negative) or @channelname, separated by commas
_CHAT_IDS = re.compile(r"^\s*((-?\d{1,20}|@[A-Za-z0-9_]{5,32})\s*(,\s*|$))*$")
_LABEL = re.compile(r"^[^\x00-\x1f\x7f]{0,40}$")  # one line, at most 40 characters
# a query's name is a variable in the templates of the info cards (ADR 0059)
_QUERY_ID = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
# names the templates of the info cards already use
RESERVED_NAMES = frozenset({"now", "secret", "value", "value_json", "json", "iif", "none",
                            "true", "false", "loop", "range", "dict", "lang"})
MAX_CARD_TEXT = 4000  # characters of a card's text
MAX_QUERY_VALUES = 20


def _choice(*values: Any) -> dict[str, Any]:
    return {"choices": values}


MIN_INTERVAL_S = 15  # fixed, not a setting


def _range(lo: float, hi: float) -> dict[str, Any]:
    return {"range": (lo, hi)}


@dataclass
class Slideshow:
    # at least MIN_INTERVAL_S: loading, scaling and caching the next pictures run meanwhile
    interval_s: int = field(default=30, metadata=_range(MIN_INTERVAL_S, 86400))
    fit: str = field(default="blur", metadata=_choice(*FITS))
    # off: every picture equally often; on: each source its share by weight (ADR 0073)
    weighted: bool = False
    favorites: bool = True  # BOOST times as often
    new_pictures: bool = False  # BOOST times as often for NEW_DAYS days
    duplicates: bool = True  # show similar pictures only once (ADR 0042)
    # one text per line: pictures whose name, path or metadata hold one of them (any case)
    # are not loaded and not shown
    exclude: str = ""

    def exclude_terms(self) -> list[str]:
        return [t.strip().casefold() for t in self.exclude.splitlines() if t.strip()]


@dataclass
class Overlay:
    enabled: bool = True
    template: str = "{title}\n{date}"
    margin_pct: int = field(default=MARGIN_PCT, metadata=_range(0, 25))  # of the shorter side
    # the same pair for every element (ADR 0075): the text, and the dark box behind it
    opacity_pct: int = field(default=100, metadata=_range(20, 100))
    background_pct: int = field(default=0, metadata=_range(0, 100))
    duration_s: int = field(default=0, metadata=_range(0, 3600))  # 0: whole time
    # fixed places (ADR 0056): the text bottom left, the map or the QR code bottom right
    corner: str = field(default="map", metadata=_choice(*CORNERS))
    corner_margin_pct: int = field(default=MARGIN_PCT, metadata=_range(0, 25))
    corner_size_pct: int = field(default=18, metadata=_range(8, 30))  # of the shorter side
    corner_opacity_pct: int = field(default=100, metadata=_range(20, 100))  # 100: opaque
    corner_background_pct: int = field(default=0, metadata=_range(0, 100))
    qr_text: str = ""  # what the QR code holds; empty: the address of the web interface
    # {place} from the GPS position when the picture names no place (geo.py, ADR 0025)
    gps_place: bool = True


@dataclass
class Display:
    rotation: int = field(default=0, metadata=_choice(*ROTATIONS))
    # the text of the picture info and the info cards (ADR 0075)
    font: str = field(default="", metadata=_choice(*FONTS))
    bold: bool = False
    text_size_pct: float = field(default=3.0, metadata=_range(1, 10))  # of the height
    cec: bool = True
    schedule_enabled: bool = False
    schedule: str = "mon-sun 07:00-23:00"  # a week of time windows (schedule.py, ADR 0072)
    sleep: bool = False  # suspend the Pi while the schedule has the display off (ADR 0011)
    dim_enabled: bool = False  # darker picture at night (ADR 0044)
    dim_from: str = field(default="22:00", metadata={"pattern": _TIME})
    dim_to: str = field(default="07:00", metadata={"pattern": _TIME})
    dim_pct: int = field(default=40, metadata=_range(0, 90))
    # covered edges of the screen (frame, bezel, overscan): % of the height or width that
    # stays black; the picture, the text and the QR code fit into the rest
    edge_top_pct: float = field(default=0.0, metadata=_range(0, 20))
    edge_bottom_pct: float = field(default=0.0, metadata=_range(0, 20))
    edge_left_pct: float = field(default=0.0, metadata=_range(0, 20))
    edge_right_pct: float = field(default=0.0, metadata=_range(0, 20))

    def edges(self) -> tuple[float, float, float, float]:
        """(top, right, bottom, left) in % of the screen height or width, steps of 0.1
        (about 1 to 2 px on a Full HD screen, ADR 0062)."""
        return self.edge_top_pct, self.edge_right_pct, self.edge_bottom_pct, self.edge_left_pct


@dataclass
class Companion:
    # the live view, its pictures and its controls without signing in (ADR 0053, 0073)
    public: bool = True

    @property
    def level(self) -> str:
        """What a visitor who is not signed in may do: "control" or "off"."""
        return "control" if self.public else "off"


@dataclass
class System:
    # name of this frame in the title bar, the browser tab and messages; empty: host name
    name: str = field(default="", metadata={"pattern": _LABEL})
    # web interface and screen; "": the browser's language (web), the system's (screen)
    language: str = field(default="", metadata=_choice(*LANGUAGES))
    update_check: bool = True
    auto_update: bool = False  # install new pishow releases by itself (ADR 0010)
    update_from: str = field(default="03:00", metadata={"pattern": _TIME})
    update_until: str = field(default="05:00", metadata={"pattern": _TIME})
    # picture cache for remote folders (ADR 0018): off keeps only the shown and the next
    # picture; cache_gb 0 = automatic (half the card, 1 GB stays free)
    cache: bool = True
    cache_gb: float = field(default=0, metadata=_range(0, 100000))
    # folder on another drive (USB stick) for the cache; empty: the SD card. Without the
    # drive the cache falls back to the card (cache.root)
    cache_dir: str = ""
    # scale cached pictures to the screen and re-encode them as JPEG (ADR 0041)
    cache_scale: bool = True
    cache_jpeg_quality: int = field(default=90, metadata=_range(1, 100))
    # the largest picture file the frame loads from any source (ADR 0033)
    max_file_mb: int = field(default=100, metadata=_range(1, 10000))


@dataclass
class Source:
    id: str = field(default="", metadata={"pattern": _ID})
    name: str = ""
    type: str = field(default="local", metadata=_choice(*SOURCE_TYPES))
    enabled: bool = True  # in the slideshow; chosen under Settings › Slideshow (ADR 0032)
    path: str = ""  # local folder, or folder on the remote server
    url: str = ""  # webdav
    vendor: str = field(default="nextcloud", metadata=_choice(*WEBDAV_VENDORS))
    host: str = ""  # sftp, smb
    port: int = field(default=0, metadata=_range(0, 65535))  # 0: protocol default
    user: str = ""
    share: str = ""  # smb
    domain: str = ""  # smb
    key_file: str = ""  # sftp, instead of a password
    mode: str = field(default="mirror", metadata=_choice(*SYNC_MODES))
    interval_min: int = field(default=60, metadata=_range(1, 10080))
    min_rating: int = field(default=0, metadata=_range(0, 5))  # stars; 0: every picture
    weight: str = field(default="normal", metadata=_choice(*WEIGHTS))  # slideshow mix
    every_n: int = field(default=0, metadata=_range(0, 1000))  # fetch every N (one picture); 0: off
    # picture address: its name and when it was fetched instead of the picture info
    caption: bool = True
    # picture address: verify the HTTPS certificate of the server (ADR 0048)
    verify_tls: bool = True

    @property
    def remote(self) -> bool:
        return self.type != "local"

    @property
    def on_demand(self) -> bool:
        """Loaded just before it is shown, never synced (ADR 0033)."""
        return self.type in ON_DEMAND_TYPES

    @property
    def synced(self) -> bool:
        """The sync job lists or copies it."""
        return self.remote and not self.on_demand


@dataclass
class Notify:
    # Telegram messages to the operator (ADR 0023); the bot token is in credentials.toml
    telegram: bool = False
    chat_ids: str = field(default="", metadata={"pattern": _CHAT_IDS})

    def chat_id_list(self) -> list[str]:
        return [c.strip() for c in self.chat_ids.split(",") if c.strip()]


@dataclass
class InfoCard:
    """The box of the info cards in the top-right corner (ADR 0059); the font and the
    text size are those of the screen (ADR 0075)."""
    margin_pct: int = field(default=MARGIN_PCT, metadata=_range(0, 25))
    width_pct: int = field(default=30, metadata=_range(15, 60))  # of the width
    opacity_pct: int = field(default=100, metadata=_range(20, 100))
    background_pct: int = field(default=50, metadata=_range(0, 100))


@dataclass
class Card:
    """An info card: Markdown with template values, shown by its schedule (ADR 0059)."""
    id: str = field(default="", metadata={"pattern": _ID})
    name: str = field(default="", metadata={"pattern": _LABEL})
    enabled: bool = True
    text: str = ""
    schedule: str = "mon-fri 06:00-22:00\nsat-sun 07:00-22:00"  # ADR 0072


@dataclass
class Query:
    """A GET request whose answer gives values to the info cards, like a REST sensor of
    Home Assistant (ADR 0059). The secret is in credentials.toml."""
    id: str = field(default="", metadata={"pattern": _QUERY_ID})
    url: str = ""
    headers: str = ""  # "Name: value" per line; may hold {{ secret }}
    interval_min: int = field(default=30, metadata=_range(MIN_INTERVAL_MIN, 1440))
    verify_tls: bool = True
    # "name = {{ template }}" per line; the template sees value_json and value
    values: str = ""

    def value_lines(self) -> list[tuple[str, str]]:
        out = []
        for line in self.values.splitlines():
            if "=" in line and line.strip():
                name, template = line.split("=", 1)
                out.append((name.strip(), template.strip()))
        return out


def sorted_sources(sources: Any) -> list[Source]:
    """Picture sources in alphabetical order of their names."""
    return sorted(sources, key=lambda s: s.name.casefold())


@dataclass
class Config:
    slideshow: Slideshow = field(default_factory=Slideshow)
    overlay: Overlay = field(default_factory=Overlay)
    display: Display = field(default_factory=Display)
    companion: Companion = field(default_factory=Companion)
    system: System = field(default_factory=System)
    notify: Notify = field(default_factory=Notify)
    infocard: InfoCard = field(default_factory=InfoCard)
    sources: list[Source] = field(default_factory=list)
    queries: list[Query] = field(default_factory=list)
    cards: list[Card] = field(default_factory=list)  # in this order the first one wins

    def source(self, source_id: str) -> Source | None:
        return next((s for s in self.sources if s.id == source_id), None)

    def query(self, query_id: str) -> Query | None:
        return next((q for q in self.queries if q.id == query_id), None)

    def card(self, card_id: str) -> Card | None:
        return next((c for c in self.cards if c.id == card_id), None)

    def is_address(self, source_id: str) -> bool:
        """A picture address (webcam, file on the web): loaded on demand (ADR 0033)."""
        src = self.source(source_id)
        return src is not None and src.on_demand

    def is_hidden(self, source_id: str, relpath: str) -> bool:
        """Hidden with "Hide": its path is a line of the word filter (ADR 0035); picture
        addresses are exempt (ADR 0038)."""
        return not self.is_address(source_id) and (
            str(relpath).casefold() in self.slideshow.exclude_terms())

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class ConfigError(ValueError):
    """A value that does not fit; ``field`` names it as ``section.key``."""

    def __init__(self, field_name: str, message: str) -> None:
        super().__init__(f"{field_name}: {message}")
        self.field = field_name
        self.message = message


def _coerce(f: Any, value: Any, name: str) -> Any:
    """Convert ``value`` to the type of dataclass field ``f``; raise ConfigError if it fails."""
    kind = f.type if isinstance(f.type, str) else getattr(f.type, "__name__", str(f.type))
    try:
        if kind == "bool":
            if isinstance(value, str):
                if value.lower() in ("1", "true", "yes", "on"):
                    value = True
                elif value.lower() in ("0", "false", "no", "off", ""):
                    value = False
                else:
                    raise ValueError(value)
            value = bool(value)
        elif kind == "int":
            if isinstance(value, bool):
                raise ValueError(value)
            value = round(float(value)) if isinstance(value, str | float) else int(value)
        elif kind == "float":
            value = float(value)
        elif kind == "str":
            value = str(value).replace("\r\n", "\n")
        elif kind == "list[str]":
            if isinstance(value, str):
                value = [v for v in (x.strip() for x in value.split(",")) if v]
            value = [str(v) for v in value]
    except (TypeError, ValueError, OverflowError) as exc:
        raise ConfigError(name, "invalid") from exc
    if f.name == "schedule":  # a week of time windows (ADR 0072)
        from pishow.schedule import normalize

        try:
            value = normalize(str(value))
        except ValueError as exc:
            raise ConfigError(name, "invalid_schedule") from exc
    meta = f.metadata
    if "choices" in meta and value not in meta["choices"]:
        raise ConfigError(name, "invalid_choice")
    if "range" in meta:
        lo, hi = meta["range"]
        if not lo <= value <= hi:
            raise ConfigError(name, "out_of_range")
    if "pattern" in meta and not meta["pattern"].match(value):
        raise ConfigError(name, "invalid")
    return value


def _build(cls: Any, data: dict[str, Any], prefix: str, strict: bool) -> Any:
    obj = cls()
    for f in fields(cls):
        if f.name not in data:
            continue
        try:
            setattr(obj, f.name, _coerce(f, data[f.name], f"{prefix}{f.name}"))
        except ConfigError as exc:
            if strict:
                raise
            log.warning("config: %s – using the default", exc)
    return obj


def _legacy(data: dict[str, Any], strict: bool = False) -> dict[str, Any]:
    """Keys of older releases under their new names (the file is rewritten on save)."""
    overlay = data.get("overlay")
    if isinstance(overlay, dict) and "background" in overlay and "background_pct" not in overlay:
        overlay = dict(overlay)
        with contextlib.suppress(TypeError, ValueError, OverflowError):
            overlay["background_pct"] = round(float(overlay.pop("background")) * 100)
        data = {**data, "overlay": overlay}
    show = data.get("slideshow")
    if isinstance(show, dict) and ("mix" in show or isinstance(show.get("favorites"), str)
                                   or isinstance(show.get("new_pictures"), str)):
        # before 0.21: choices instead of switches (ADR 0073)
        show = dict(show)
        if "mix" in show and "weighted" not in show:
            show["weighted"] = show.pop("mix") == "weights"
        for name in ("favorites", "new_pictures"):
            if isinstance(show.get(name), str) and show[name] in ("normal", "more", "often"):
                show[name] = show[name] != "normal"
        data = {**data, "slideshow": show}
    companion = data.get("companion")
    if isinstance(companion, dict) and isinstance(companion.get("public"), str) and (
            companion["public"] in ("off", "view", "control")):
        # before 0.21: three levels; "view" alone is no longer offered, so it closes
        data = {**data, "companion": {**companion, "public": companion["public"] == "control"}}
    show = data.get("slideshow")
    if not strict and isinstance(show, dict) and "interval_s" in show:  # older: from 3 s
        with contextlib.suppress(TypeError, ValueError):
            if float(show["interval_s"]) < MIN_INTERVAL_S:
                data = {**data, "slideshow": {**show, "interval_s": MIN_INTERVAL_S}}
    overlay = data.get("overlay")
    if isinstance(overlay, dict) and "qr" not in overlay and "qr_position" in overlay:
        on = overlay["qr_position"] in POSITIONS  # older: "off" was a position
        data = {**data, "overlay": {**overlay, "qr": on, "qr_position":
                                    overlay["qr_position"] if on else "bottom-right"}}
    overlay = data.get("overlay")
    if isinstance(overlay, dict) and "qr_margin_x_pct" not in overlay and (
            "corner" not in overlay):  # older: shared
        data = {**data, "overlay": {**overlay,
                                    "qr_margin_x_pct": overlay.get("margin_x_pct", 2),
                                    "qr_margin_y_pct": overlay.get("margin_y_pct", 3)}}
    overlay = data.get("overlay")
    if isinstance(overlay, dict) and "corner" not in overlay and "qr" in overlay:
        # before 0.16: the QR code switch and its own place (ADR 0056); a frame keeps what
        # it showed, so one without the code gets no map either
        moved = {k: v for k, v in overlay.items() if not k.startswith("qr_") or k == "qr_text"}
        moved["corner"] = "qr" if overlay.get("qr") in (True, "true", 1, "on") else "off"
        for name in ("margin_x_pct", "margin_y_pct", "size_pct", "opacity_pct"):
            if f"qr_{name}" in overlay:
                moved[f"corner_{name}"] = overlay[f"qr_{name}"]
        moved.pop("qr", None)
        data = {**data, "overlay": moved}
    display = data.get("display")
    if isinstance(display, dict) and "schedule_weekdays" not in display and (
            "on_time" in display or "off_time" in display):
        on = str(display.get("on_time", "07:00"))
        off = str(display.get("off_time", "23:00"))
        window = f"{on}-{off}"
        display = {**display, "schedule_weekdays": window, "schedule_weekend": window}
        data = {**data, "display": display}
    if isinstance(display, dict) and "schedule" not in display and (
            "schedule_weekdays" in display or "schedule_weekend" in display):
        week = _legacy_week(display, Display())
        if week is not None:
            data = {**data, "display": {**display, "schedule": week}}
    if isinstance(data.get("cards"), list) and any(
            isinstance(c, dict) and "schedule" not in c and "schedule_weekdays" in c
            for c in data["cards"]):  # before 0.21: weekdays and weekend (ADR 0072)
        cards = []
        for raw in data["cards"]:
            if isinstance(raw, dict) and "schedule" not in raw:
                week = _legacy_week(raw, Card())
                raw = raw if week is None else {**raw, "schedule": week}
            cards.append(raw)
        data = {**data, "cards": cards}
    if isinstance(display, dict) and display.get("language"):  # older: the screen only
        system = data.get("system") if isinstance(data.get("system"), dict) else {}
        if "language" not in system:
            data = {**data, "system": {**system, "language": display["language"]}}
    system = data.get("system")
    if isinstance(system, dict) and "max_library_gb" in system and "cache_gb" not in system:
        data = {**data, "system": {**system, "cache_gb": system["max_library_gb"]}}
    raw_sources = [s for s in data.get("sources") or [] if isinstance(s, dict)]
    # older: a limit per source; the largest one becomes the limit of all (ADR 0033)
    limits = [s["max_file_mb"] for s in raw_sources
              if isinstance(s.get("max_file_mb"), int) and not isinstance(s["max_file_mb"], bool)]
    system = data.get("system") if isinstance(data.get("system"), dict) else {}
    if limits and "max_file_mb" not in system:
        data = {**data, "system": {**system, "max_file_mb": max(100, *limits)}}
    if any(s.get("type") == "image_url" and not s.get("url") and s.get("urls")
           for s in raw_sources):  # older: several addresses; the first one stays
        sources = []
        for raw in data.get("sources") or []:
            if isinstance(raw, dict) and raw.get("type") == "image_url" and not raw.get("url"):
                first = next((u.strip() for u in str(raw.get("urls", "")).splitlines()
                              if u.strip()), "")
                raw = {**raw, "url": first}
            sources.append(raw)
        data = {**data, "sources": sources}
    return _legacy_text(data)


def _legacy_text(data: dict[str, Any]) -> dict[str, Any]:
    """Before 0.22 (ADR 0075): the font with the picture info, a text size for it and one
    for the cards, and two distances from the edges per element."""
    overlay = data.get("overlay") if isinstance(data.get("overlay"), dict) else None
    display = data.get("display") if isinstance(data.get("display"), dict) else {}
    if overlay is not None:
        moved = {new: overlay[old] for old, new in (
            ("font", "font"), ("bold", "bold"), ("size_pct", "text_size_pct"))
            if old in overlay and new not in display}
        if moved:
            data = {**data, "display": {**display, **moved}}
    for section, prefixes in (("overlay", ("", "corner_")), ("infocard", ("",))):
        raw = data.get(section)
        if not isinstance(raw, dict):
            continue
        for prefix in prefixes:
            # the distance up or down was a share of the height: the shorter side of most
            # screens; the sideways one, of the wider side, would grow
            old = raw.get(f"{prefix}margin_y_pct", raw.get(f"{prefix}margin_x_pct"))
            if old is not None and f"{prefix}margin_pct" not in raw:
                raw = {**raw, f"{prefix}margin_pct": old}
        data = {**data, section: raw}
    return data


def _legacy_week(raw: dict[str, Any], default: Any) -> str | None:
    """The week of the two fields before ADR 0072; None if they do not fit."""
    from pishow.schedule import from_weekdays_weekend

    # the defaults of the two fields back then
    days, end = ("07:00-23:00", "07:00-23:00") if isinstance(default, Display) else (
        "06:00-22:00", "07:00-22:00")
    try:
        return from_weekdays_weekend(str(raw.get("schedule_weekdays", days)),
                                     str(raw.get("schedule_weekend", end)))
    except ValueError:
        return None


def from_dict(data: dict[str, Any], strict: bool = False) -> Config:
    """Build a Config. ``strict``: raise ConfigError instead of falling back to defaults."""
    if "sources" in data and not isinstance(data["sources"], list):
        if strict:
            raise ConfigError("sources", "invalid")
        log.warning("config: sources must be a list – ignoring them")
        data = {**data, "sources": []}
    data = _legacy(data, strict)
    cfg = Config()
    for section in ("slideshow", "overlay", "display", "companion", "system", "notify",
                    "infocard"):
        raw = data.get(section)
        if isinstance(raw, dict):
            cls = type(getattr(cfg, section))
            setattr(cfg, section, _build(cls, raw, f"{section}.", strict))
        elif strict and section in data:
            raise ConfigError(section, "invalid")
    seen: set[str] = set()
    for i, raw in enumerate(data.get("sources") or []):
        if not isinstance(raw, dict):
            if strict:
                raise ConfigError(f"sources.{i}", "invalid")
            continue
        try:
            src = _build(Source, raw, f"sources.{i}.", strict=True)
            validate_source(src, seen)
        except ConfigError as exc:
            if strict:
                raise
            # a bad value of one field must not cost the whole source: the indexer would
            # delete its rows with favorites and previews. Use the defaults of bad fields;
            # skip the source only when it stays invalid (id, type, path, address).
            try:
                src = _build(Source, raw, f"sources.{i}.", strict=False)
                validate_source(src, seen)
            except ConfigError:
                log.warning("config: source %s skipped – %s", raw.get("id", i), exc)
                continue
        seen.add(src.id)
        cfg.sources.append(src)
    for key, cls, check in (("queries", Query, validate_query), ("cards", Card, validate_card)):
        raw_items = data.get(key) or []
        if not isinstance(raw_items, list):
            if strict:
                raise ConfigError(key, "invalid")
            raw_items = []
        ids: set[str] = set()
        for i, raw in enumerate(raw_items):
            if not isinstance(raw, dict):
                if strict:
                    raise ConfigError(f"{key}.{i}", "invalid")
                continue
            try:
                item = _build(cls, raw, f"{key}.{i}.", strict=True)
                check(item, ids)
            except ConfigError as exc:
                if strict:
                    raise
                log.warning("config: %s %s skipped – %s", key, raw.get("id", i), exc)
                continue
            ids.add(item.id)
            getattr(cfg, key).append(item)
    show = data.get("slideshow")
    chosen = show.get("sources") if isinstance(show, dict) else None
    if isinstance(chosen, list) and chosen:  # older: a choice of its own (ADR 0032)
        for src in cfg.sources:
            src.enabled = src.enabled and src.id in chosen
    return cfg


_SHARE = re.compile(r"^(https?://[^\s?#]+?)/(?:index\.php/)?s/([A-Za-z0-9]+)/?(?:[?#].*)?$")


def share_link(url: str) -> tuple[str, str] | None:
    """Split a Nextcloud share link into (server base URL, share token), or None."""
    m = _SHARE.match(url.strip())
    return (m.group(1), m.group(2)) if m else None


def validate_source(src: Source, existing_ids: set[str]) -> None:
    if not _ID.match(src.id):
        raise ConfigError("id", "invalid_id")
    if src.id in existing_ids:
        raise ConfigError("id", "duplicate_id")
    if src.type == "local" and not src.path.startswith("/"):
        raise ConfigError("path", "absolute_path")
    if src.type == "webdav" and not re.match(r"^https?://", src.url):
        raise ConfigError("url", "invalid_url")
    if src.type == "nextcloud_share" and share_link(src.url) is None:
        raise ConfigError("url", "invalid_share_link")
    if src.type == "dropbox_link":
        from pishow.sources.download import dropbox_url

        try:
            direct = dropbox_url(src.url)
        except ValueError:
            direct = None
        if direct is None:
            raise ConfigError("url", "invalid_dropbox_link")
    if src.type == "image_url":
        try:
            parts = urlsplit(src.url.strip())
            valid = parts.scheme in ("http", "https") and parts.hostname and parts.port != 0
        except ValueError:
            valid = False
        if not valid:
            raise ConfigError("url", "invalid_image_url")
    elif src.type in GALLERY_TYPES:
        try:
            parts = urlsplit(src.url.strip())
            valid = parts.scheme in ("http", "https") and parts.hostname and parts.port != 0
        except ValueError:
            valid = False
        if not valid:
            raise ConfigError("url", "invalid_url")
        if src.interval_min < MIN_INTERVAL_MIN:
            raise ConfigError("interval_min", "interval_too_short")
    elif src.remote and src.interval_min < MIN_INTERVAL_MIN:
        raise ConfigError("interval_min", "interval_too_short")
    if src.type in ("sftp", "smb") and not src.host:
        raise ConfigError("host", "required")
    if src.type == "smb" and not src.share:
        raise ConfigError("share", "required")


def _http_url(url: str) -> bool:
    try:
        parts = urlsplit(url.strip())
        return parts.scheme in ("http", "https") and bool(parts.hostname) and parts.port != 0
    except ValueError:
        return False


def validate_query(query: Query, existing_ids: set[str]) -> None:
    if not _QUERY_ID.match(query.id) or query.id in RESERVED_NAMES:
        raise ConfigError("id", "invalid_query_name")
    if query.id in existing_ids:
        raise ConfigError("id", "duplicate_id")
    # the address may hold {{ secret }}: only its start is checked here
    if not _http_url(re.sub(r"\{\{.*?\}\}", "x", query.url)):
        raise ConfigError("url", "invalid_url")
    for line in query.headers.splitlines():
        name = line.split(":", 1)[0].strip()
        if line.strip() and (":" not in line or not re.match(r"^[A-Za-z0-9-]{1,64}$", name)):
            raise ConfigError("headers", "invalid_headers")
    lines = [ln for ln in query.values.splitlines() if ln.strip()]
    names = set()
    for line in lines:
        name = line.split("=", 1)[0].strip() if "=" in line else ""
        if not _QUERY_ID.match(name) or name in RESERVED_NAMES or name in names:
            raise ConfigError("values", "invalid_values")
        names.add(name)
    if len(lines) > MAX_QUERY_VALUES:
        raise ConfigError("values", "invalid_values")


def validate_card(card: Card, existing_ids: set[str]) -> None:
    if not _ID.match(card.id):
        raise ConfigError("id", "invalid_id")
    if card.id in existing_ids:
        raise ConfigError("id", "duplicate_id")
    if len(card.text) > MAX_CARD_TEXT:
        raise ConfigError("text", "too_long")


def readable(path: Path) -> bool:
    """False when the file exists but cannot be read or parsed. Nothing may then write
    over it or act on the defaults that ``load`` returns in its place (such as deleting
    the rows of sources that seem to be gone)."""
    try:
        with path.open("rb") as fh:
            tomllib.load(fh)
    except FileNotFoundError:
        return True
    except (OSError, tomllib.TOMLDecodeError, UnicodeDecodeError):
        return False
    return True


def load(path: Path) -> Config:
    try:
        with path.open("rb") as fh:
            data = tomllib.load(fh)
    except FileNotFoundError:
        return Config()
    except (OSError, tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
        log.error("config: cannot read %s (%s) – using defaults", path, exc)
        return Config()
    return from_dict(data)


def save(cfg: Config, path: Path) -> None:
    """Write atomically, so that the display never reads a half-written file. A file that
    cannot be parsed is kept as ``config.toml.broken`` first: it may hold the only copy of
    the sources, cards and queries of the frame."""
    if not readable(path):
        broken = path.with_name(path.name + ".broken")
        if not broken.exists():
            with contextlib.suppress(OSError):
                broken.write_bytes(path.read_bytes())
                os.chmod(broken, 0o640)
                log.error("config: %s could not be read; kept as %s", path, broken)
    write_toml_atomic(path, cfg.to_dict(), mode=0o640)


def write_toml_atomic(path: Path, data: dict[str, Any], mode: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "wb") as fh:
            tomli_w.dump(data, fh)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
