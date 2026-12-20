# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""Weekly schedules of the display and of the info cards (ADR 0072), and the simple
daily windows of the night dimming and the update window.

A week is one line per day or range of days, each with its time windows::

    mon-fri 06:30-08:00 17:00-23:00
    sat-sun 08:00-24:00

A window lies inside its day (start before end, end at the latest 24:00); a day without a
line is off. ``format_week`` writes the shortest form: equal neighbouring days share a line.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
DAY_MIN = 24 * 60
Week = list[list[tuple[int, int]]]  # 7 days of (start, end) in minutes, sorted, apart


def _parse(value: str) -> time:
    hours, minutes = value.split(":")
    return time(int(hours), int(minutes))


def re_time(value: str) -> bool:
    if len(value) != 5 or value[2] != ":" or not value[:2].isdigit() \
            or not value[3:].isdigit():
        return False
    return 0 <= int(value[:2]) <= 23 and 0 <= int(value[3:]) <= 59


def _minutes(value: str, end: bool = False) -> int:
    if end and value == "24:00":
        return DAY_MIN
    if not re_time(value):
        raise ValueError(value)
    return int(value[:2]) * 60 + int(value[3:])


def _hhmm(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def _days(spec: str) -> list[int]:
    out: list[int] = []
    for part in spec.lower().split(","):
        first, _, last = part.partition("-")
        if first not in DAYS or (last and last not in DAYS):
            raise ValueError(spec)
        a, b = DAYS.index(first), DAYS.index(last or first)
        if b < a:
            raise ValueError(spec)
        out.extend(range(a, b + 1))
    return out


def _merge(windows: list[tuple[int, int]]) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for start, end in sorted(windows):
        if out and start <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], end))
        else:
            out.append((start, end))
    return out


def parse_week(text: str) -> Week:
    """The week of ``text``. A line that does not fit raises ValueError."""
    week: Week = [[] for _ in DAYS]
    for line in text.splitlines():
        parts = line.split()
        if not parts:
            continue
        days = _days(parts[0])
        for part in parts[1:]:
            start, sep, end = part.partition("-")
            if not sep:
                raise ValueError(line)
            a, b = _minutes(start), _minutes(end, end=True)
            if a >= b:
                raise ValueError(line)
            for day in days:
                week[day].append((a, b))
    return [_merge(day) for day in week]


def format_week(week: Week) -> str:
    """The shortest text of ``week``; days without windows are left out."""
    lines = []
    day = 0
    while day < len(DAYS):
        last = day
        while last + 1 < len(DAYS) and week[last + 1] == week[day]:
            last += 1
        if week[day]:
            span = DAYS[day] if last == day else f"{DAYS[day]}-{DAYS[last]}"
            lines.append(" ".join([span, *(f"{_hhmm(a)}-{_hhmm(b)}" for a, b in week[day])]))
        day = last + 1
    return "\n".join(lines)


def normalize(text: str) -> str:
    """``text`` in the shortest form; raises ValueError like ``parse_week``."""
    return format_week(parse_week(text))


def parse_windows(text: str) -> list[tuple[time, time]]:
    """Time windows ``HH:MM-HH:MM``, one per line (the format before ADR 0072)."""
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


def from_weekdays_weekend(weekdays: str, weekend: str) -> str:
    """The week of the two fields before ADR 0072: a window across midnight goes on the
    next morning, equal times meant the whole day."""
    week: Week = [[] for _ in DAYS]
    for days, text in ((range(5), weekdays), (range(5, 7), weekend)):
        for on, off in parse_windows(text):
            a, b = on.hour * 60 + on.minute, off.hour * 60 + off.minute
            for day in days:
                if a == b:
                    week[day].append((0, DAY_MIN))
                elif a < b:
                    week[day].append((a, b))
                else:
                    week[day].append((a, DAY_MIN))
                    if b:
                        week[(day + 1) % 7].append((0, b))
    return format_week([_merge(day) for day in week])


def _day_windows(week: Week, day: date) -> list[tuple[int, int]]:
    return week[day.weekday()]


def wanted_on_week(now: datetime, text: str) -> bool:
    """Whether the week ``text`` wants the screen (or the card) on at ``now``."""
    week = parse_week(text)
    minute = now.hour * 60 + now.minute
    return any(a <= minute < b for a, b in _day_windows(week, now.date()))


def next_on_week(now: datetime, text: str) -> datetime | None:
    """The next start of a window after ``now``, within a week; None without windows."""
    week = parse_week(text)
    for days in range(8):
        day = now.date() + timedelta(days=days)
        for a, _b in _day_windows(week, day):
            at = datetime.combine(day, time()) + timedelta(minutes=a)
            if at > now:
                return at
    return None


def wanted_on(now: time, on_time: str, off_time: str) -> bool:
    """Whether the daily window ``on_time``–``off_time`` holds ``now``. Handles off times
    after midnight (on 22:00, off 07:00). Equal times mean: always."""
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


def sleep_seconds_week(now: datetime, text: str,
                       window: tuple[str, str] | None = None) -> int | None:
    """How long the Pi may sleep from ``now`` (ADR 0011), or None to stay awake.

    It sleeps only while the week wants the display off and outside the update window,
    and wakes at the next start of a window or of the update window, whichever comes
    first. Seconds are measured on the real clock, so a change to or from summer time in
    between is taken into account."""
    if wanted_on_week(now, text):
        return None
    if window is not None and wanted_on(now.time(), *window):
        return None
    wake = next_on_week(now, text)
    if wake is None:
        return None
    if window is not None:
        wake = min(wake, next_at(now, window[0]))
    seconds = int(wake.timestamp() - now.timestamp())
    return seconds if seconds >= MIN_SLEEP_S else None
