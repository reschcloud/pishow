# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""Geometry of the small charts on Settings › System (ADR 0028), drawn as SVG by
``_charts.html``: no script and no style attribute, so they work under the strict CSP.

One measure per chart (no second axis). Lines for sampled values, bars for sums and
averages per hour or day. Every point and bar has a hit target with a ``<title>``: the
browser shows the value on hover and on long press.
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

W, H = 600, 150  # viewBox
LEFT, RIGHT, TOP, BOTTOM = 68, 20, 10, 28  # plot margins (room for 15-unit labels)


@dataclass
class Chart:
    title: str
    unit: str
    summary: str = ""  # the headline value above the chart
    empty: bool = True
    path: str = ""  # line charts: the line, broken at gaps
    area: str = ""
    bars: list[tuple[float, float, float, float, str]] = field(default_factory=list)
    hits: list[tuple[float, float, float, float, str]] = field(default_factory=list)
    yticks: list[tuple[float, str]] = field(default_factory=list)
    xticks: list[tuple[float, str]] = field(default_factory=list)
    base: float = H - BOTTOM
    left: int = LEFT
    right: int = W - RIGHT
    width: int = W
    height: int = H
    rows: list[tuple[str, str]] = field(default_factory=list)  # table view: time, value


def nice_max(value: float) -> float:
    """A round upper end of the axis at or above ``value``."""
    if value <= 0:
        return 1.0
    exp = 10 ** math.floor(math.log10(value))
    for step in (1, 2, 2.5, 5, 10):
        if value <= step * exp:
            return step * exp
    return 10 * exp


def _x(ts: float, start: float, end: float) -> float:
    return LEFT + (ts - start) / (end - start) * (W - LEFT - RIGHT)


def _y(value: float, top: float) -> float:
    return TOP + (1 - value / top) * (H - TOP - BOTTOM)


def _xticks(start: int, end: int, span: str,
            label: Callable[[int], str]) -> list[tuple[float, str]]:
    step = 6 * 3600 if span == "24h" else 7 * 86400
    offset = time.localtime(start).tm_gmtoff
    first = ((start + offset) // step + 1) * step - offset
    return [(_x(t, start, end), label(t)) for t in range(first, end, step)]


def _yticks(top: float, fmt: Callable[[float], str]) -> list[tuple[float, str]]:
    return [(_y(v, top), fmt(v)) for v in (0, top / 2, top)]


def line(title: str, unit: str, points: Sequence[tuple[int, float | None]], start: int,
         end: int, step: int, span: str, fmt: Callable[[float], str],
         when: Callable[[int], str], top: float | None = None) -> Chart:
    """A line through ``points`` (time, value); a gap longer than 2 steps breaks it."""
    chart = Chart(title, unit)
    pts = [(t, v) for t, v in points if v is not None]
    if not pts:
        return chart
    top = top or nice_max(max(v for _, v in pts) * 1.1)
    chart.empty = False
    segments: list[list[tuple[float, float]]] = []
    last = None
    for t, v in pts:
        xy = (_x(t + step / 2, start, end), _y(min(v, top), top))
        if last is None or t - last > 2 * step:
            segments.append([])
        segments[-1].append(xy)
        last = t
        label = f"{when(t)}: {fmt(v)}"
        chart.rows.append((when(t), fmt(v)))
        chart.hits.append((xy[0], xy[1], 0, 0, label))
    chart.path = " ".join("M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in seg) for seg in segments)
    chart.area = " ".join(
        f"M{seg[0][0]:.1f},{chart.base:.1f} L" + " L".join(f"{x:.1f},{y:.1f}" for x, y in seg)
        + f" L{seg[-1][0]:.1f},{chart.base:.1f} Z" for seg in segments)
    chart.yticks = _yticks(top, fmt)
    chart.xticks = _xticks(start, end, span, _axis_label(span))
    return chart


def bars(title: str, unit: str, values: Sequence[tuple[int, float | None, str]], start: int,
         end: int, bucket: int, span: str, fmt: Callable[[float], str],
         when: Callable[[int], str], top: float | None = None,
         tick: Callable[[float], str] | None = None) -> Chart:
    """One bar per bucket; ``values``: (bucket start, value, extra text for the tooltip).
    ``tick`` labels the axis when it needs another format than the tooltips."""
    chart = Chart(title, unit)
    vals = [(t, v, extra) for t, v, extra in values if v is not None]
    if not vals:
        return chart
    top = top or nice_max(max(v for _, v, _ in vals) * 1.05)
    chart.empty = False
    slot = (W - LEFT - RIGHT) * bucket / (end - start)
    gap = max(1.0, min(4.0, slot * 0.2))
    for t, v, extra in vals:
        x = _x(t, start, end) + gap / 2
        y = _y(v, top)
        label = f"{when(t)}: {fmt(v)}" + (f" · {extra}" if extra else "")
        chart.bars.append((x, y, max(slot - gap, 1.0), chart.base - y, label))
        chart.hits.append((x, TOP, max(slot - gap, 1.0), chart.base - TOP, label))
        chart.rows.append((when(t), fmt(v) + (f" · {extra}" if extra else "")))
    chart.yticks = _yticks(top, tick or fmt)
    chart.xticks = _xticks(start, end, span, _axis_label(span))
    return chart


def bytes_axis(peak: float) -> tuple[int, str, float]:
    """One unit for a whole axis of bytes: (divisor, unit, upper end in that unit). The
    middle line gets at most one decimal, so that the labels stay short."""
    div, unit = next(((d, u) for d, u in ((1024**3, "GB"), (1024**2, "MB"))
                      if peak >= d / 2), (1024, "KB"))
    top = nice_max(peak / div * 1.05)
    if round(top / 2, 1) != top / 2:  # 2.5 -> 5: the middle is 2.5, not 1.25
        top *= 2
    return div, unit, top


def _axis_label(span: str) -> Callable[[int], str]:
    if span == "24h":
        return lambda t: time.strftime("%H:%M", time.localtime(t))
    return lambda t: time.strftime("%d.%m.", time.localtime(t))


def when_label(span: str) -> Callable[[int], str]:
    if span == "24h":
        return lambda t: time.strftime("%H:%M", time.localtime(t))
    return lambda t: time.strftime("%d.%m. %H:%M", time.localtime(t))


def day_label(span: str) -> Callable[[int], str]:
    """Label of a bar: an hour in 24 h, a day in 30 days."""
    if span == "24h":
        return lambda t: time.strftime("%H:00", time.localtime(t))
    return lambda t: time.strftime("%d.%m.", time.localtime(t))


def usage(used: float | None, total: float | None) -> dict[str, Any] | None:
    """A usage bar: share 0..1 and the width of the filled part in the 100-wide viewBox."""
    if used is None or not total:
        return None
    share = max(0.0, min(1.0, used / total))
    return {"share": share, "pct": round(share * 100), "width": round(share * 100, 2)}
