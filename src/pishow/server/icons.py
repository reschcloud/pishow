# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""Icons used by the web pages: our name → Material Design Icons name.

New icon: add it here, then run tools/mdi_icons.py to regenerate icons_mdi.py.
"""

from __future__ import annotations

from markupsafe import Markup, escape

from pishow.server.icons_mdi import PATHS

ICONS = {
    "previous": "skip-previous",
    "next": "skip-next",
    "pause": "pause",
    "play": "play",
    "display_on": "monitor",
    "display_off": "monitor-off",
    "images": "image-multiple-outline",
    "image": "image-outline",
    "power": "power",
    "reboot": "restart",
    "sync": "sync",
    "folder": "folder-outline",
    "cloud": "cloud-outline",
    "server": "server-network",
    "delete": "delete-outline",
    "edit": "pencil-outline",
    "add": "plus",
    "check": "check",
    "alert": "alert-outline",
    "info": "information-outline",
    "theme": "theme-light-dark",
    "logout": "logout",
    "login": "login",
    "open": "open-in-new",
    "download": "download",
    "back": "arrow-left",
    "reset": "restore",
    "close": "close",
    "slideshow": "play-box-outline",
    "text": "text-box-outline",
    "clock": "clock-outline",
    "key": "key-outline",
    "map": "map-marker-outline",
    "upload": "upload",
    "wifi": "wifi",
    "lock": "lock-outline",
    "storage": "sd",
    "hide": "eye-off-outline",
    "up": "arrow-up",
    "code": "code-tags",
    "minus": "minus",
    "usb": "usb-flash-drive-outline",
    "webcam": "webcam",
    "nas": "nas",
    "favorite": "heart",
    "favorite_off": "heart-outline",
    "unhide": "eye-outline",
    "adhoc": "spotlight-beam",  # "Spotlight" (ADR 0078); the same on the screen
    "logs": "format-list-bulleted",
    # one icon per action (ADR 0057)
    "test": "test-tube",
    "send": "send",
    "more": "chevron-down",
    "eject": "eject",
    "update": "update",
    "scan": "wifi-refresh",
    "stop": "stop",
    "switch_off": "toggle-switch-off-outline",
    "cards": "card-text-outline",
    "query": "api",
    "down": "arrow-down",
    "forward": "arrow-right",
    "copy": "content-copy",
    "retry": "refresh",
    "example": "lightbulb-outline",
    "password": "form-textbox-password",
    # states (ADR 0078): an icon before the word, or alone where it says it as clearly
    "state_ok": "check-circle-outline",
    "state_warn": "alert-outline",
    "state_err": "alert-circle-outline",
    "state_idle": "minus-circle-outline",
    "state_accent": "information-outline",
    # ad-hoc modes (ADR 0047)
    "mode_newest": "creation",
    "mode_long_unseen": "timer-sand",
    "mode_oldest": "history",
    "mode_favorites": "heart-outline",
    "mode_on_this_day": "calendar-heart",
    "mode_top_rated": "star-outline",
    "mode_webcams": "webcam",
}


def icon(name: str, label: str = "") -> Markup:
    path = PATHS[ICONS[name]]
    aria = f' role="img" aria-label="{escape(label)}"' if label else ' aria-hidden="true"'
    return Markup(
        f'<svg class="icon" viewBox="0 0 24 24"{aria}><path d="{path}"/></svg>'
    )
