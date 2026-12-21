# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
from pishow.server import charts


def test_nice_max_and_bytes_axis():
    assert charts.nice_max(0) == 1.0
    assert [charts.nice_max(v) for v in (0.9, 1.1, 2.4, 3, 7, 11)] == [1, 2, 2.5, 5, 10, 20]
    assert charts.bytes_axis(3 * 1024**3) == (1024**3, "GB", 5)
    div, unit, top = charts.bytes_axis(2.3 * 1024**2)  # 2.5 would give 1.25 in the middle
    assert (div, unit, top) == (1024**2, "MB", 5)
    assert charts.bytes_axis(10)[1] == "KB"


def test_line_breaks_at_gaps_and_stays_in_the_plot():
    start, step = 0, 300
    points = [(0, 1.0), (300, 2.0), (600, None), (1800, 4.0), (2100, 50.0)]
    chart = charts.line("t", "u", points, start, 3600, step, "24h", str, str, top=10)
    assert not chart.empty
    assert chart.path.count("M") == 2  # the gap of 4 steps breaks the line
    ys = [y for _, y, *_ in chart.hits]
    assert min(ys) >= charts.TOP  # 50 is drawn at the top, not above it
    assert len(chart.hits) == 4 and chart.hits[-1][4] == "2100: 50.0"
    assert charts.line("t", "u", [(0, None)], 0, 3600, step, "24h", str, str).empty


def test_bars_have_one_bar_per_value_with_its_tooltip():
    chart = charts.bars("t", "u", [(0, 2.0, "3 loads"), (3600, None, ""), (7200, 4.0, "")],
                        0, 86400, 3600, "24h", str, str)
    assert len(chart.bars) == 2 and chart.bars[0][4] == "0: 2.0 · 3 loads"
    x, y, w, h, _ = chart.bars[1]
    assert w > 0 and abs(y + h - chart.base) < 1e-6  # stands on the axis


def test_usage_bar():
    assert charts.usage(None, 10) is None and charts.usage(5, 0) is None
    assert charts.usage(5, 10) == {"share": 0.5, "pct": 50, "width": 50.0}
    assert charts.usage(20, 10)["share"] == 1.0
