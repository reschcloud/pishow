# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""Settings forms generated from the configuration dataclasses.

A field's label is the text ``f_<section>_<name>``, its help ``h_<section>_<name>`` (if
present) and its options ``o_<name>_<value>``. The widget follows from the type: choices
become a select, bool a checkbox, numbers a number input with the allowed range.
"""

from __future__ import annotations

from dataclasses import dataclass, fields
from typing import Any

from starlette.datastructures import FormData

from pishow import config as config_mod

# several lines: the time windows of a schedule are one per line
TEXTAREAS = {"template", "exclude", "text", "headers", "values", "schedule"}
SOURCE_FIELDS = {
    "local": ["name", "path", "min_rating"],
    "nextcloud_share": ["name", "url", "password", "path", "interval_min",
                        "min_rating"],
    "dropbox_link": ["name", "url", "mode", "interval_min", "min_rating"],
    "image_url": ["name", "url", "user", "password", "verify_tls", "caption"],
    "webdav": ["name", "url", "vendor", "user", "password", "path", "interval_min",
               "min_rating"],
    "sftp": ["name", "host", "port", "user", "password", "key_file", "path", "interval_min",
             "min_rating"],
    "smb": ["name", "host", "share", "path", "user", "password", "domain", "port",
            "interval_min", "min_rating"],
    "immich": ["name", "url", "path", "password", "interval_min", "min_rating"],
    "photoprism": ["name", "url", "path", "user", "password", "interval_min", "min_rating"],
    "webcams": ["name", "directory", "path", "password", "interval_min"],
}


@dataclass
class Field:
    name: str
    widget: str  # select, checkbox, number, text, textarea, time, password, multi, week
    value: Any
    choices: tuple[Any, ...] = ()
    minimum: float | None = None
    maximum: float | None = None
    step: str = "1"
    error: str = ""
    unit: str = ""  # shown after a number: %, s, min, MB, GB


UNITS = {"_pct": "%", "_s": "s", "_min": "min", "_mb": "MB", "_gb": "GB"}


def _widget(f: Any) -> Field:
    kind = f.type if isinstance(f.type, str) else f.type.__name__
    meta = f.metadata
    if "choices" in meta:
        return Field(f.name, "select", None, choices=meta["choices"])
    if kind == "bool":
        return Field(f.name, "checkbox", None)
    if kind in ("int", "float"):
        lo, hi = meta.get("range", (None, None))
        unit = next((u for suffix, u in UNITS.items() if f.name.endswith(suffix)), "")
        return Field(f.name, "number", None, minimum=lo, maximum=hi,
                     step="1" if kind == "int" else "0.1", unit=unit)
    if kind == "list[str]":
        return Field(f.name, "multi", None)
    if f.name == "schedule":  # a week of time windows: a timeline (ADR 0072)
        return Field(f.name, "week", None)
    if "pattern" in meta and meta["pattern"] is config_mod.TIME_RE:
        return Field(f.name, "time", None)
    return Field(f.name, "textarea" if f.name in TEXTAREAS else "text", None)


def section_fields(obj: Any, only: list[str] | None = None) -> list[Field]:
    by_name = {f.name: f for f in fields(obj)}
    names = only or [f.name for f in fields(obj)]
    out = []
    for name in names:
        if name == "password":
            out.append(Field("password", "password", ""))
            continue
        field = _widget(by_name[name])
        field.value = getattr(obj, name)
        out.append(field)
    return out


def parse(form: FormData, cls: type, names: list[str], base: Any) -> tuple[Any, dict[str, str]]:
    """Read ``names`` from the form into a copy of ``base``. Returns (object, errors)."""
    by_name = {f.name: f for f in fields(cls)}
    data: dict[str, Any] = {}
    for name in names:
        if name == "password":
            continue
        f = by_name[name]
        kind = f.type if isinstance(f.type, str) else f.type.__name__
        if kind == "bool":
            data[name] = form.get(name) == "on"
        elif kind == "list[str]":
            data[name] = form.getlist(name)
        elif name not in form:
            continue  # not sent at all (older page or script): keep the current value
        else:
            data[name] = str(form.get(name, "")).strip() if f.name not in TEXTAREAS else str(
                form.get(name, ""))
    obj = cls(**{f.name: getattr(base, f.name) for f in fields(cls)})
    errors: dict[str, str] = {}
    for name, value in data.items():
        try:
            setattr(obj, name, config_mod.coerce(by_name[name], value, name))
        except config_mod.ConfigError as exc:
            errors[name] = exc.message
    return obj, errors
