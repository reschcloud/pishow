# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""Daily on/off times of the display."""

from __future__ import annotations

from datetime import time


def _parse(value: str) -> time:
    hours, minutes = value.split(":")
    return time(int(hours), int(minutes))


def wanted_on(now: time, on_time: str, off_time: str) -> bool:
    """Whether the display should be on at ``now``. Handles off times after midnight
    (on 07:00, off 01:00). Equal times mean: always on."""
    on, off = _parse(on_time), _parse(off_time)
    if on == off:
        return True
    if on < off:
        return on <= now < off
    return now >= on or now < off
