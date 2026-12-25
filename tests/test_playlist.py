# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
import random
from datetime import date
from itertools import pairwise

from pishow.playlist import Candidate, Playlist, collapse_duplicates, shares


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


def test_around_this_time_of_year_grows_from_days_to_weeks():
    dates = {
        1: "2019-03-15T10:00:00",  # exact day
        2: "2020-03-08T10:00:00",  # one week before
        3: "2021-03-22T10:00:00",  # one week after
        4: "2018-03-01T10:00:00",  # two weeks before
        5: "2017-03-29T10:00:00",  # two weeks after
        6: "2016-01-01T10:00:00",  # far away
    }
    items = [Candidate(i, taken, str(i)) for i, taken in dates.items()]
    pl = Playlist(lambda: items, "on_this_day", today=lambda: date(2026, 3, 15),
                  rng=random.Random(4))
    assert pl.next() == 1
    assert {pl.next(), pl.next()} == {2, 3}
    assert {pl.next(), pl.next()} == {4, 5}
    assert pl.next() == 6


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


def mixed(counts):
    out, n = [], 0
    for source_id, count in counts.items():
        for _ in range(count):
            n += 1
            out.append(Candidate(n, None, f"{source_id}/{n}", source_id))
    return out


def test_weights_give_small_sources_their_share():
    items = mixed({"big": 200, "small": 5})
    pl = Playlist(lambda: items, "shuffle", rng=random.Random(3), mix="weights",
                  weights={"big": 3.0, "small": 9.0})
    seen = [items[pl.next() - 1].source_id for _ in range(400)]
    assert 0.65 < seen.count("small") / len(seen) < 0.85  # 9 / 12
    assert all(a != b for a, b in pairwise(pl.history))  # never twice in a row
    by_pictures = Playlist(lambda: items, "shuffle", rng=random.Random(3))
    seen = [items[by_pictures.next() - 1].source_id for _ in range(205)]
    assert seen.count("small") == 5  # one round: every picture once


def test_every_n_shows_the_picture_and_peek_agrees():
    items = mixed({"a": 10, "cam": 1})
    for order in ("shuffle", "oldest", "folder"):
        pl = Playlist(lambda: items, order, rng=random.Random(4), every={"cam": 4})
        picks = []
        for _ in range(15):
            peeked = pl.peek_next()
            picks.append(pl.next())
            assert picks[-1] == peeked
        assert [i for i, p in enumerate(picks) if p > 10] == [4, 9, 14]
        assert {p for p in picks if p > 10} == {11}


def test_every_n_is_ignored_for_a_source_with_several_pictures():
    items = mixed({"a": 10, "cam": 3})
    for order in ("shuffle", "oldest", "folder"):
        pl = Playlist(lambda: items, order, rng=random.Random(4), every={"cam": 4})
        picks = [pl.next() for _ in range(45)]
        assert {p for p in picks if p > 10} == {11, 12, 13}


def test_long_unseen_puts_never_and_oldest_shown_first():
    items = [
        Candidate(1, None, "a/1.jpg", last_shown="2026-12-17T10:00:00+00:00"),
        Candidate(2, None, "a/2.jpg", last_shown=None),
        Candidate(3, None, "a/3.jpg", last_shown="2026-12-15T10:00:00+00:00"),
    ]
    pl = Playlist(lambda: items, "long_unseen")
    assert [pl.next() for _ in range(3)] == [2, 3, 1]


def test_duplicate_fingerprints_are_shown_once_and_favorites_win():
    items = [
        Candidate(1, None, "a/1.jpg", "local", fingerprint="0000000000000000"),
        Candidate(2, None, "b/2.jpg", "cloud", fingerprint="0000000000000000", remote=True),
        Candidate(3, None, "a/3.jpg", "local", favorite=True,
                  fingerprint="ffffffffffffffff"),
        Candidate(4, None, "a/4.jpg", "local", fingerprint="fffffffffffffffe"),
        Candidate(5, None, "a/5.jpg", "local", fingerprint=None),
    ]
    kept = collapse_duplicates(items)
    assert sorted(c.id for c in kept) == [1, 3, 5]
    pl = Playlist(lambda: kept, "folder")
    assert sorted(pl.next() for _ in range(3)) == [1, 3, 5]


def test_similar_pictures_with_their_mean_colour_are_found():
    base = 0x0123456789ABCDEF
    near = base ^ (1 << 35 | 1 << 20 | 1 << 5)  # 3 bits apart
    items = [
        Candidate(1, None, "a/1.jpg", "local", fingerprint=f"{base:016x}808080"),
        Candidate(2, None, "a/2.jpg", "local", fingerprint=f"{near:016x}848a80"),
        Candidate(3, None, "a/3.jpg", "local", fingerprint=f"{near:016x}f08080"),  # other colour
        Candidate(4, None, "a/4.jpg", "local", fingerprint=f"{base ^ 0xF:016x}808080"),  # 4 bits
    ]
    assert sorted(c.id for c in collapse_duplicates(items)) == [1, 3, 4]


def test_duplicates_can_be_switched_off(paths, tmp_path):
    from pishow import config, db
    from pishow.indexer import Indexer
    from pishow.playlist import load_candidates

    from .conftest import make_jpeg

    folder = tmp_path / "pics"
    make_jpeg(folder / "a.jpg", size=(100, 80), color=(10, 100, 200))
    (folder / "b.jpg").write_bytes((folder / "a.jpg").read_bytes())
    cfg = config.Config(sources=[config.Source(id="local", name="L", path=str(folder))])
    conn = db.open_db(paths.database)
    Indexer(paths, conn).scan(cfg)
    rows = {r["relpath"]: r for r in conn.execute(
        "SELECT id, relpath, favorite, fingerprint FROM images")}
    assert rows["a.jpg"]["fingerprint"] == rows["b.jpg"]["fingerprint"]
    assert len(load_candidates(conn, ["local"])) == 1
    assert len(load_candidates(conn, ["local"], duplicates=False)) == 2
    conn.execute("UPDATE images SET favorite = 1 WHERE id = ?", (rows["b.jpg"]["id"],))
    kept = load_candidates(conn, ["local"])
    assert [c.id for c in kept] == [rows["b.jpg"]["id"]]


def test_adhoc_modes_filter_and_override_order():
    items = [
        Candidate(1, "2020-01-01T00:00:00", "a/1.jpg", "local", favorite=False, rating=5),
        Candidate(2, "2022-01-01T00:00:00", "a/2.jpg", "local", favorite=True, rating=2),
        Candidate(3, "2021-01-01T00:00:00", "a/3.jpg", "local", favorite=True, rating=4),
    ]

    def fresh(mode):
        pl = Playlist(lambda: items, "shuffle", rng=random.Random(4))
        pl.set_adhoc(mode)
        return pl

    fav = fresh("favorites")
    assert sorted(fav.next() for _ in range(2)) == [2, 3]
    top = fresh("top_rated")
    assert sorted(top.next() for _ in range(2)) == [1, 3]
    pl = fresh("newest")
    assert [pl.next() for _ in range(3)] == [2, 3, 1]
    pl = fresh("oldest")
    assert [pl.next() for _ in range(3)] == [1, 3, 2]
    pl = fresh("newest")
    pl.set_adhoc(None)
    assert sorted(pl.next() for _ in range(3)) == [1, 2, 3]


def test_adhoc_session_shows_each_picture_once_then_ends():
    items = [
        Candidate(1, "2020-01-01T00:00:00", "a/1.jpg", "local", favorite=True),
        Candidate(2, "2021-01-01T00:00:00", "a/2.jpg", "local", favorite=True),
        Candidate(3, "2022-01-01T00:00:00", "a/3.jpg", "local"),
    ]
    for mode, expected in (("favorites", {1, 2}), ("newest", {1, 2, 3}),
                           ("oldest", {1, 2, 3})):
        pl = Playlist(lambda: items, "shuffle", rng=random.Random(4))
        pl.set_adhoc(mode)
        assert pl.adhoc_remaining() == len(expected)
        shown = []
        for _ in range(len(expected)):
            image_id = pl.next()
            assert image_id is not None and image_id not in shown
            shown.append(image_id)
        assert set(shown) == expected
        assert pl.adhoc_remaining() == 0
        assert pl.next() is None  # the session is exhausted
        pl.set_adhoc(None)
        assert pl.adhoc_remaining() == 0
        assert pl.next() in {1, 2, 3}


def test_adhoc_mode_starts_with_its_own_order_not_the_forward_history():
    items = [Candidate(i, f"202{i}-01-01T00:00:00", f"a/{i}.jpg", "local") for i in range(1, 5)]
    pl = Playlist(lambda: items, "sequential")
    shown = [pl.next() for _ in range(3)]
    pl.previous()
    pl.previous()
    pl.set_adhoc("newest")
    assert pl.peek_ahead(1) == [4]
    assert pl.next() == 4 and pl.history == [shown[0], 4]


def test_weighted_adhoc_session_does_not_repeat_planned_pictures():
    items = [Candidate(i, None, f"s/{i}", "a" if i <= 3 else "b") for i in range(1, 7)]
    pl = Playlist(lambda: items, "shuffle", rng=random.Random(5), mix="weights",
                  weights={"a": 9.0, "b": 3.0})
    pl.set_adhoc("favorites")  # no favorites: empty
    assert pl.adhoc_remaining() == 0 and pl.next() is None
    pl.set_adhoc("top_rated")
    assert pl.adhoc_remaining() == 0 and pl.next() is None
    pl.set_adhoc(None)
    pl.set_adhoc("newest")
    shown = [pl.next() for _ in range(6)]
    assert len([i for i in shown if i is not None]) == 6 and len(set(shown)) == 6
    assert pl.adhoc_remaining() == 6 - len(set(shown))


def test_shares():
    assert shares({"a": 90, "b": 10}, {}, {}, weighted=False) == {"a": 0.9, "b": 0.1}
    s = shares({"a": 90, "b": 10, "cam": 1}, {"a": 3.0, "b": 9.0}, {"cam": 3}, weighted=True)
    assert round(s["cam"], 3) == 0.25 and round(s["b"], 3) == 0.562
    assert shares({"cam": 1}, {}, {"cam": 3}, weighted=False) == {"cam": 1.0}
    ignored = shares({"a": 3, "cam": 2}, {}, {"cam": 3}, weighted=False)
    assert ignored == {"a": 0.6, "cam": 0.4}


def test_favorites_and_new_pictures_come_more_often():
    items = [Candidate(i, None, f"src/{i:03d}.jpg", "src", favorite=i <= 5) for i in range(1, 51)]
    pl = Playlist(lambda: items, "shuffle", rng=random.Random(4), favorite=4.0)
    shown = [pl.next() for _ in range(2000)]
    fav = sum(1 for i in shown if i <= 5) / 5
    other = sum(1 for i in shown if i > 5) / 45
    assert 3 < fav / other < 5
    assert all(a != b for a, b in pairwise(shown))
    # every picture still comes once per round
    assert set(shown[:200]) == set(range(1, 51))
    # new: came to the frame within the last days
    today = date(2026, 12, 17)
    items = [Candidate(i, None, f"src/{i:03d}.jpg", "src",
                       added_at="2026-12-10T08:00:00+00:00" if i <= 5 else "2025-01-01T00:00:00")
             for i in range(1, 51)]
    pl = Playlist(lambda: items, "shuffle", rng=random.Random(5), new=2.0, today=lambda: today)
    shown = [pl.next() for _ in range(2000)]
    ratio = (sum(1 for i in shown if i <= 5) / 5) / (sum(1 for i in shown if i > 5) / 45)
    assert 1.6 < ratio < 2.5
    # not in the sequential orders, and nothing to prefer when all are alike
    pl.set_order("folder")
    assert [pl.next() for _ in range(50)] == list(range(1, 51))
    pl = Playlist(lambda: items[:5], "shuffle", rng=random.Random(6), new=4.0,
                  today=lambda: today)
    assert sorted(pl.next() for _ in range(5)) == [1, 2, 3, 4, 5]


def test_hidden_pictures_are_not_candidates(tmp_path):
    from pishow import db
    from pishow.playlist import load_candidates

    conn = db.open_db(tmp_path / "x.db")
    for i, hidden in enumerate((0, 1, 0)):
        conn.execute("INSERT INTO images (source_id, path, relpath, size, mtime, status, "
                     "indexed_at, hidden, favorite) VALUES ('s', ?, ?, 1, 0, 'ok', '', ?, ?)",
                     (f"/p/{i}", f"{i}.jpg", hidden, i == 2))
    got = load_candidates(conn, ["s"])
    assert [c.folder_key for c in got] == ["s/0.jpg", "s/2.jpg"]
    assert [c.favorite for c in got] == [False, True]


def test_picture_addresses_are_exempt_from_the_word_filter(tmp_path):
    from pishow import db
    from pishow.playlist import load_candidates

    conn = db.open_db(tmp_path / "x.db")
    conn.execute("INSERT INTO images (source_id, path, relpath, size, mtime, status, "
                 "indexed_at, title) VALUES ('cam', '/var/lib/pishow/cam', "
                 "'https://cam.example/webcam.jpg', 1, 0, 'ok', '', 'Webcam')")
    assert load_candidates(conn, ["cam"], ["webcam"]) == []
    got = load_candidates(conn, ["cam"], ["webcam"], on_demand={"cam"})
    assert [c.source_id for c in got] == ["cam"]
    # only the address source is exempt, not a local folder with the same word
    conn.execute("INSERT INTO images (source_id, path, relpath, size, mtime, status, "
                 "indexed_at, title) VALUES ('local', '/p/x.jpg', 'x.jpg', 1, 0, 'ok', '', "
                 "'Webcam local')")
    assert [c.source_id for c in load_candidates(
        conn, ["cam", "local"], ["webcam"], on_demand={"cam"})] == ["cam"]


def test_only_matching_formats_and_square_pictures_are_candidates(tmp_path):
    """ADR 0065: fit "matching" keeps the orientation of the screen and square pictures;
    pictures of unknown size and picture addresses stay."""
    from pishow import db
    from pishow.playlist import load_candidates

    conn = db.open_db(tmp_path / "x.db")
    sizes = {"wide": (400, 300), "tall": (300, 400), "square": (500, 490), "unknown": None}
    for name, size in sizes.items():
        conn.execute("INSERT INTO images (source_id, path, relpath, size, mtime, status, "
                     "indexed_at, width, height) VALUES ('s', ?, ?, 1, 0, 'ok', '', ?, ?)",
                     (f"/p/{name}", f"{name}.jpg", *(size or (None, None))))
    conn.execute("INSERT INTO images (source_id, path, relpath, size, mtime, status, "
                 "indexed_at, width, height) VALUES ('cam', '/c', 'cam.jpg', 1, 0, 'ok', '', "
                 "300, 400)")

    def names(orientation):
        return sorted(c.folder_key for c in load_candidates(
            conn, ["s", "cam"], on_demand={"cam"}, orientation=orientation))

    assert names(None) == ["cam/cam.jpg", "s/square.jpg", "s/tall.jpg", "s/unknown.jpg",
                           "s/wide.jpg"]
    assert names("landscape") == ["cam/cam.jpg", "s/square.jpg", "s/unknown.jpg",
                                  "s/wide.jpg"]
    assert names("portrait") == ["cam/cam.jpg", "s/square.jpg", "s/tall.jpg",
                                 "s/unknown.jpg"]


def test_slideshow_page_counts_follow_the_index(paths):
    from types import SimpleNamespace

    from pishow import config, db
    from pishow.server import web

    conn = db.open_db(paths.database)

    def add(i: int) -> None:
        conn.execute("INSERT INTO images(source_id, path, relpath, size, mtime, indexed_at) "
                     "VALUES ('local', ?, ?, 1, 0, 't')", (f"/p/{i}.jpg", f"{i}.jpg"))

    add(1)
    add(2)
    c = SimpleNamespace(conn=conn)
    cfg = config.Config(sources=[config.Source(id="local", name="L", path="/p")])
    show = config.Slideshow()
    assert web._source_counts(c, cfg, show) == {"local": 2}
    assert web._source_counts(c, cfg, show) == {"local": 2}  # from the cache
    add(3)
    assert web._source_counts(c, cfg, show) == {"local": 3}
    conn.execute("UPDATE images SET hidden = 1 WHERE id = 1")
    assert web._source_counts(c, cfg, show) == {"local": 2}
    show = config.Slideshow(exclude="2.jpg")
    assert web._source_counts(c, cfg, show) == {"local": 1}


def test_live_pictures_come_only_in_the_webcam_spotlight():
    """Their date is the time of the last loading: always the newest (ADR 0086)."""
    today = date(2026, 12, 23)
    items = [
        Candidate(1, "2019-12-23T10:00:00", "a/1.jpg", "local", rating=5, favorite=True),
        Candidate(2, "2021-07-01T10:00:00", "a/2.jpg", "local", rating=5, favorite=True),
        *(Candidate(i, "2026-12-23T09:00:00", f"c/{i}", "cams", rating=5, favorite=True,
                    added_at="2026-12-22T00:00:00+00:00", live=True) for i in range(3, 9))]
    for mode in ("newest", "oldest", "on_this_day", "long_unseen", "favorites", "top_rated"):
        pl = Playlist(lambda: items, "shuffle", today=lambda: today, rng=random.Random(1))
        assert pl.adhoc_count(mode) == 2
        pl.set_adhoc(mode)
        shown = [pl.next(), pl.next()]
        assert sorted(shown) == [1, 2] and pl.next() is None and pl.adhoc_remaining() == 0
        if mode == "on_this_day":
            assert shown == [1, 2]
        assert pl.known(3)  # not taken for a deleted picture
    pl = Playlist(lambda: items, "shuffle", rng=random.Random(1))
    assert len(pl) == 8 and pl.adhoc_count("webcams") == 8  # the slideshow still has them
    pl = Playlist(lambda: items, "shuffle", today=lambda: today, favorite=4, new=4)
    assert set(pl._boosted) == {1, 2}  # neither favorites nor new pictures


def test_around_this_time_of_year_shows_only_earlier_years():
    """ADR 0089: at least about 1 year old; across the turn of the year too."""
    items = [
        Candidate(1, "2026-12-24T10:00:00", "1"),  # yesterday
        Candidate(2, "2026-02-01T10:00:00", "2"),  # this year
        Candidate(3, "2025-12-25T10:00:00", "3"),  # 1 year ago
        Candidate(4, "2026-01-05T10:00:00", "4"),  # 11 days after the date, last winter
        Candidate(5, "2019-07-01T10:00:00", "5"),  # old, another season: at the end
        Candidate(6, None, "6"),  # age not known
    ]
    pl = Playlist(lambda: items, "shuffle", today=lambda: date(2026, 12, 25),
                  rng=random.Random(1))
    assert pl.adhoc_count("on_this_day") == 3
    pl.set_adhoc("on_this_day")
    assert [pl.next() for _ in range(3)] == [3, 4, 5] and pl.adhoc_remaining() == 0
    pl.set_adhoc(None)
    assert len(pl) == 6  # the slideshow still has them all
    pl = Playlist(lambda: items, "shuffle", today=lambda: date(2026, 1, 3))
    assert pl.adhoc_count("on_this_day") == 1  # 9 days old, but of another calendar year: no


def test_reloading_keeps_unchanged_candidates(tmp_path):
    """No second copy of 20,000 pictures in memory at every reload (ADR 0090)."""
    from pishow import db
    from pishow.playlist import load_candidates

    conn = db.connect(tmp_path / "x.db")
    db.migrate(conn)
    for name in ("a", "b"):
        conn.execute("INSERT INTO images (source_id, path, relpath, size, mtime, status, "
                     "indexed_at) VALUES ('s', ?, ?, 1, 1, 'ok', 'x')", (name, name))
    first = {c.id: c for c in load_candidates(conn, ["s"])}
    conn.execute("UPDATE images SET favorite = 1 WHERE relpath = 'b'")
    a, b = load_candidates(conn, ["s"], known=first)
    assert a is first[a.id]
    assert b is not first[b.id] and b.favorite
