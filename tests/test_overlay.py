# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
from datetime import date

from pishow import overlay

ROW = {"title": "Sommer", "taken_at": "2021-07-04T15:30:00", "camera": "",
       "relpath": "2021/Urlaub/a.jpg",
       "exposure_time": "1/250", "f_number": 2.8, "iso": 100, "focal_length": 35.0, "rating": 3}


def test_values_german():
    v = overlay.values(ROW, "de", "NAS", today=date(2026, 7, 5))
    assert v["date"] == "4. Juli 2021"
    assert v["time"] == "15:30"
    assert v["years_ago"] == "vor 5 Jahren"
    assert v["folder"] == "Urlaub"
    assert v["exposure"] == "1/250 s · f/2.8 · ISO 100 · 35 mm"
    assert v["rating"] == "★★★"


def test_values_english():
    v = overlay.values(ROW, "en", today=date(2026, 7, 3))
    assert v["date"] == "4 July 2021"
    assert v["years_ago"] == "4 years ago"


def test_render_drops_empty_lines_and_dangling_separators():
    v = overlay.values(ROW, "de", today=date(2026, 1, 1))
    lines = overlay.render("{title}\n{camera}\n{date} · {camera} · {folder}\n{camera} – {lens}", v)
    assert lines == ["Sommer", "4. Juli 2021 · Urlaub"]


def test_render_refuses_attribute_access():
    assert overlay.render("{title.__class__}", {"title": "x"}) == []
    assert overlay.render("{title!r:>20}", {"title": "x"}) == ["x"]


def test_unknown_and_broken_placeholders():
    assert overlay.render("{nope} a", {}) == ["a"]
    assert overlay.render("50{ %", {}) == ["50{ %"]


def test_line_breaks_in_values_become_spaces():
    """XMP descriptions often hold line breaks; Pillow cannot draw them on one baseline,
    and the whole picture info was lost."""
    lines = overlay.render("{title}", {"title": "Sunset\nat the\r\nlake"})
    assert lines == ["Sunset at the lake"]
    from pishow.display import render
    assert render.overlay_box(lines, (1920, 1080), 3.0, 0, 3, False) is not None
