# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""Gestures on a touchscreen (ADR 0085): pure logic, without pygame.

SDL reports fingers in 0…1 of the panel. A tap counts for the half of the picture it is
on, a swipe for its direction, both as somebody in front of the turned picture sees them.
"""

from __future__ import annotations

SWIPE = 0.08  # of the shorter side; a swipe counts as soon as the finger moved this far
TAP = 0.03  # a finger that moves more than this does not tap
MAX_S = 1.5  # a finger that stays longer (cleaning, leaning on the frame) does nothing


def upright(x: float, y: float, rotation: int) -> tuple[float, float]:
    """A point of the panel on the picture, which ``rotation`` turned clockwise."""
    if rotation == 90:
        return y, 1 - x
    if rotation == 180:
        return 1 - x, 1 - y
    if rotation == 270:
        return 1 - y, x
    return x, y


class Gestures:
    """One finger at a time. ``down``, ``move`` and ``up`` take points of the upright
    picture; ``move`` and ``up`` return "left" or "right", the half of the picture that a
    tap touched or that a swipe uncovers (a swipe to the left: "right"), else None."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self._fingers: set[object] = set()
        self._start: tuple[object, float, float, float] | None = None  # finger, x, y, at

    def down(self, finger: object, x: float, y: float, now: float) -> None:
        self._fingers.add(finger)
        # a second finger ends the gesture, until all are gone
        self._start = (finger, x, y, now) if len(self._fingers) == 1 else None

    def move(self, finger: object, x: float, y: float, now: float,
             size: tuple[int, int]) -> str | None:
        moved = self._moved(finger, x, y, now, size)
        if moved is None:
            return None
        dx, dy = moved
        if abs(dx) < SWIPE or abs(dx) < 1.5 * abs(dy):
            return None
        self._start = None  # one gesture per touch
        return "right" if dx < 0 else "left"

    def up(self, finger: object, x: float, y: float, now: float,
           size: tuple[int, int]) -> str | None:
        found = self.move(finger, x, y, now, size)
        moved = self._moved(finger, x, y, now, size)
        self._fingers.discard(finger)
        if moved is not None:
            self._start = None
            if max(map(abs, moved)) < TAP:
                found = "left" if x < 0.5 else "right"
        return found

    def active(self, now: float) -> bool:
        """A finger is on the screen that may still become a gesture."""
        return self._start is not None and now - self._start[3] <= MAX_S

    def _moved(self, finger: object, x: float, y: float, now: float,
               size: tuple[int, int]) -> tuple[float, float] | None:
        """How far the finger is from its start, in parts of the shorter side."""
        if self._start is None or self._start[0] != finger or now - self._start[3] > MAX_S:
            return None
        short = max(1, min(size))
        return ((x - self._start[1]) * size[0] / short, (y - self._start[2]) * size[1] / short)
