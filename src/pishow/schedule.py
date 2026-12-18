# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""Daily on/off times of the display."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta


def _parse(value: str) -> time:
    hours, minutes = value.split(":")
    return time(int(hours), int(minutes))


def parse_windows(text: str) -> list[tuple[time, time]]:
    """Time windows ``HH:MM-HH:MM``, one per line. Invalid lines raise ValueError."""
    out: list[tuple[time, time]] = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if "-" not in line:
            raise ValueError(line)
        start, end = (part.strip() for part in line.split("-", 1))
        if not re_time(start) or not re_time(end):
            raise ValueError(line)
        out.append((_parse(start), _parse(end)))
    return out


def re_time(value: str) -> bool:
    if len(value) != 5 or value[2] != ":" or not value[:2].isdigit() \
            or not value[3:].isdigit():
        return False
    return 0 <= int(value[:2]) <= 23 and 0 <= int(value[3:]) <= 59


def _windows_for(day: date, weekdays: str, weekend: str) -> list[tuple[time, time]]:
    return parse_windows(weekend if day.weekday() >= 5 else weekdays)


def wanted_on_schedule(now: datetime, weekdays: str, weekend: str) -> bool:
    """Whether the schedule (weekday and weekend windows) wants the display on now."""
    t = now.time()
    for on, off in _windows_for(now.date(), weekdays, weekend):
        if on == off or (on < off and on <= t < off) or (on > off and t >= on):
            return True
    yesterday = now.date() - timedelta(days=1)
    return any(on > off and t < off for on, off in _windows_for(yesterday, weekdays, weekend))


def next_on_schedule(now: datetime, weekdays: str, weekend: str) -> datetime | None:
    """The next start of a schedule window after ``now``."""
    best: datetime | None = None
    for days in range(8):
        day = (now + timedelta(days=days)).date()
        for on, _off in _windows_for(day, weekdays, weekend):
            candidate = datetime.combine(day, on)
            if candidate > now and (best is None or candidate < best):
                best = candidate
        if best is not None and days >= 0:
            break
    return best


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


def sleep_seconds_schedule(now: datetime, weekdays: str, weekend: str,
                           window: tuple[str, str] | None = None) -> int | None:
    """Like ``sleep_seconds`` for the weekday/weekend multi-window schedule."""
    if wanted_on_schedule(now, weekdays, weekend):
        return None
    if window is not None and wanted_on(now.time(), *window):
        return None
    wake = next_on_schedule(now, weekdays, weekend)
    if wake is None:
        return None
    if window is not None:
        wake = min(wake, next_at(now, window[0]))
    seconds = int(wake.timestamp() - now.timestamp())
    return seconds if seconds >= MIN_SLEEP_S else None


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
