# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
import random
from datetime import date

from pishow.playlist import Candidate, Playlist


def cands(n, dated=True):
    return [Candidate(i, f"20{10 + i % 10}-0{1 + i % 9}-1{i % 9}T10:00:00" if dated else None,
                      f"src/{i:03d}.jpg") for i in range(1, n + 1)]


def test_shuffle_shows_every_image_once_per_round():
    items = cands(20)
    pl = Playlist(lambda: items, "shuffle", rng=random.Random(1))
    first = [pl.next() for _ in range(20)]
    assert sorted(first) == list(range(1, 21))
    second = [pl.next() for _ in range(20)]
    assert sorted(second) == list(range(1, 21))
    assert first[-1] != second[0]


def test_previous_and_next_walk_history():
    pl = Playlist(lambda: cands(10), "shuffle", rng=random.Random(2))
    a, b, c = pl.next(), pl.next(), pl.next()
    assert pl.previous() == b
    assert pl.previous() == a
    assert pl.previous() == a  # start of history
    assert pl.next() == b
    assert pl.next() == c
    assert pl.next() not in (a, b, c)


def test_newest_and_oldest():
    items = [Candidate(1, "2020-01-01T00:00:00", "a"), Candidate(2, None, "b"),
             Candidate(3, "2024-01-01T00:00:00", "c")]
    assert [Playlist(lambda: items, "newest").next() for _ in range(1)] == [3]
    pl = Playlist(lambda: items, "oldest")
    assert [pl.next() for _ in range(4)] == [1, 3, 2, 1]


def test_on_this_day_first():
    items = [Candidate(i, "2019-03-05T10:00:00" if i in (4, 7) else "2019-01-01T10:00:00", str(i))
             for i in range(1, 11)]
    pl = Playlist(lambda: items, "on_this_day", today=lambda: date(2026, 3, 5),
                  rng=random.Random(3))
    assert {pl.next(), pl.next()} == {4, 7}


def test_refresh_keeps_place_and_drops_removed():
    items = cands(5)
    pl = Playlist(lambda: items, "folder")
    assert [pl.next() for _ in range(3)] == [1, 2, 3]
    items[:] = [c for c in items if c.id != 2]
    pl.refresh()
    assert pl.current == 3
    assert pl.next() == 4


def test_empty():
    pl = Playlist(lambda: [], "shuffle")
    assert pl.next() is None
    assert pl.previous() is None
