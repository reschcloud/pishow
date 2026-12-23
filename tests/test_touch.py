# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""Gestures on a touchscreen (ADR 0085)."""

import pytest

from pishow.display.render import rotate_rect
from pishow.display.touch import Gestures, upright

SIZE = (800, 480)


def tap(g, x, y=0.5, held=0.1):
    g.down(1, x, y, 10.0)
    return g.up(1, x + 0.005, y, 10.0 + held, SIZE)


def test_a_tap_counts_for_its_half():
    g = Gestures()
    assert tap(g, 0.1) == "left" and tap(g, 0.9) == "right"
    assert tap(g, 0.9, held=3) is None  # cleaning, leaning on the frame
    assert tap(g, 0.9) == "right"


def test_a_swipe_counts_once_and_by_its_direction():
    g = Gestures()
    g.down(1, 0.5, 0.5, 1.0)
    assert g.active(1.1)
    assert g.move(1, 0.48, 0.5, 1.1, SIZE) is None
    assert g.move(1, 0.4, 0.5, 1.2, SIZE) == "right"  # to the left: the next picture
    assert g.move(1, 0.2, 0.5, 1.3, SIZE) is None and g.up(1, 0.1, 0.5, 1.4, SIZE) is None
    assert not g.active(1.4)
    g.down(1, 0.2, 0.5, 2.0)
    assert g.up(1, 0.6, 0.5, 2.1, SIZE) == "left"  # so fast that no motion was reported


def test_vertical_movement_and_two_fingers_do_nothing():
    g = Gestures()
    g.down(1, 0.5, 0.2, 1.0)
    assert g.move(1, 0.52, 0.8, 1.1, SIZE) is None and g.up(1, 0.52, 0.8, 1.2, SIZE) is None
    g.down(1, 0.2, 0.5, 2.0)
    g.down(2, 0.8, 0.5, 2.0)
    assert g.up(1, 0.2, 0.5, 2.1, SIZE) is None and g.up(2, 0.8, 0.5, 2.1, SIZE) is None
    assert g.up(3, 0.8, 0.5, 2.2, SIZE) is None  # went down before anyone listened
    assert tap(g, 0.8) == "right"


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_a_point_of_the_panel_is_found_on_the_turned_picture(rotation):
    size = (480, 800) if rotation in (90, 270) else SIZE
    x, y, w, h = rotate_rect((40, 100, 0, 0), size, rotation)
    found = upright(x / SIZE[0], y / SIZE[1], rotation)
    assert found == pytest.approx((40 / size[0], 100 / size[1]))
