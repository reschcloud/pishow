# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""Daily on/off times of the display."""

from __future__ import annotations

from datetime import datetime, time, timedelta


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


MIN_SLEEP_S = 5 * 60  # shorter gaps are not worth a suspend


def next_at(now: datetime, hhmm: str) -> datetime:
    """The next local time ``hhmm`` after ``now`` (naive local datetimes)."""
    at = datetime.combine(now.date(), _parse(hhmm))
    return at if at > now else at + timedelta(days=1)


def sleep_seconds(now: datetime, on_time: str, off_time: str,
                  window: tuple[str, str] | None = None) -> int | None:
    """How long the Pi may sleep from ``now`` (ADR 0011), or None to stay awake.

    It sleeps only while the schedule wants the display off and outside the update
    window, and wakes at the next on time or at the start of the update window, whichever
    comes first. Seconds are measured on the real clock, so a change to or from summer
    time in between is taken into account."""
    if wanted_on(now.time(), on_time, off_time):
        return None
    if window is not None and wanted_on(now.time(), *window):
        return None
    wake = next_at(now, on_time)
    if window is not None:
        wake = min(wake, next_at(now, window[0]))
    seconds = int(wake.timestamp() - now.timestamp())
    return seconds if seconds >= MIN_SLEEP_S else None
