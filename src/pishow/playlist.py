# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""Which image comes next.

Shuffle shows every image once before any image repeats. ``previous`` and ``next`` move
through the history of this session first, like the back and forward buttons of a
browser; only at its end does ``next`` pick a new image.

Mix (ADR 0017): with ``mix = "weights"`` shuffle first picks a source by its weight, then
the next picture of that source's round, so a small source gets its share of the time.
A source with one picture and ``every`` = N is left out of that and its picture
comes after every N other pictures (webcams), in every order.

Favorites and new pictures (ADR 0027): in shuffle they come ``favorite`` or ``new`` times
as often as the other pictures. They keep their place in the round and come again in
between, from a bag of their own.
"""

from __future__ import annotations

import random
import sqlite3
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

from pishow.config import shape

HISTORY_LIMIT = 500
# "Around this time of year": about a year old. 2 weeks less, so that last year's pictures
# from the 2 weeks after today's date count too (ADR 0089)
EARLIER_YEARS_DAYS = 350


@dataclass(frozen=True, slots=True)  # 100 000 of them on a Pi Zero: no __dict__ each
class Candidate:
    id: int
    taken_at: str | None  # ISO date-time or None
    folder_key: str  # source id + relative path
    source_id: str = ""
    favorite: bool = False
    added_at: str | None = None  # ISO date-time when it came to the frame; None: long ago
    fingerprint: str | None = None  # perceptual hash for duplicate detection
    last_shown: str | None = None  # ISO date-time of the last showing
    remote: bool = False  # from the cache rather than a local folder
    rating: int = 0  # stars (0: none)
    live: bool = False  # webcam or picture address: loaded fresh, always "taken now"


def in_spotlight(c: Candidate, mode: str, today: date) -> bool:
    """Whether a spotlight shows the picture. Live pictures only come in "webcams": their
    date is the time of the last loading, so they would always be the newest and always
    from this time of year (ADR 0086). "Around this time of year" looks back at earlier
    years: no picture of the last months and none without a date (ADR 0089)."""
    if mode == "webcams":
        return True
    if c.live:
        return False
    if mode == "on_this_day":
        latest = (today - timedelta(days=EARLIER_YEARS_DAYS)).isoformat()
        return bool(c.taken_at) and str(c.taken_at)[:10] <= latest
    return c.favorite if mode == "favorites" else c.rating >= 4 if mode == "top_rated" else True


def shares(counts: Mapping[str, int], weights: Mapping[str, float],
           every: Mapping[str, int], weighted: bool) -> dict[str, float]:
    """Expected share of the pictures shown per source (0..1), as the Playlist picks them.
    ``counts``: pictures per source; ``weighted``: shuffle with mix by weight."""
    counts = {s: n for s, n in counts.items() if n > 0}
    ev = {s: n for s, n in every.items() if n > 0 and counts.get(s) == 1}
    pool = [s for s in counts if s not in ev]
    if not pool:
        pool, ev = list(counts), {}
    base = {s: (weights.get(s, 3.0) if weighted else counts[s]) for s in pool}
    total = sum(base.values()) or 1.0
    extra = sum(1 / n for n in ev.values())
    out = {s: base[s] / total / (1 + extra) for s in pool}
    out.update({s: (1 / n) / (1 + extra) for s, n in ev.items()})
    return out


EXCLUDE_COLUMNS = ("relpath", "title", "description", "keywords", "place", "camera", "lens")


def excluded(row: Mapping[str, Any] | sqlite3.Row, terms: Sequence[str]) -> bool:
    """A picture whose path, name or metadata hold one of ``terms`` (lower case)."""
    if not terms:
        return False
    text = "\n".join(str(row[c]) for c in EXCLUDE_COLUMNS if row[c]).casefold()
    return any(term in text for term in terms)


def _fits_orientation(width: int | None, height: int | None, orientation: str) -> bool:
    """Square pictures and those of ``orientation`` fit; unknown sizes too."""
    if not width or not height:
        return True
    return shape(width, height) in ("square", orientation)


def load_candidates(conn: sqlite3.Connection,
                    sources: Mapping[str, int] | Sequence[str],
                    exclude: Sequence[str] = (),
                    offline: Collection[str] = (),
                    on_demand: Collection[str] = (),
                    duplicates: bool = True,
                    orientation: str | None = None,
                    last_shown: bool = True,
                    live: Collection[str] = (),
                    known: Mapping[int, Candidate] | None = None) -> list[Candidate]:
    """Shown pictures of ``sources``: source id -> minimum rating in stars (0: all).

    ``exclude``: texts (lower case) that keep a picture out (``excluded``). ``offline``:
    sources that do not answer now; of these only pictures in the cache come. A picture of
    a remote folder whose file was never read (``meta_rev`` 0) passes the rating filter
    until its rating is known (ADR 0018). Sources in ``on_demand`` (picture addresses) are
    exempt from the word filter (ADR 0038). ``orientation`` ("landscape" or "portrait",
    the screen's) keeps only pictures of that orientation and square ones (fit
    "matching", ADR 0065); pictures whose size is not known yet and picture addresses
    stay. ``last_shown`` False leaves out the last showing (``history``), which only the
    order "long unseen" needs; counting is then much faster. ``live``: sources whose
    pictures are loaded fresh each time (``Source.live``). ``known``: the candidates of the
    last loading; those that did not change are used again instead of a second copy."""
    if not isinstance(sources, Mapping):
        sources = dict.fromkeys(sources, 0)
    if not sources:
        return []
    clauses = " OR ".join(
        "i.source_id = ?" if stars <= 0 else
        "(i.source_id = ? AND (COALESCE(i.rating, 0) >= ? OR (i.remote = 1 AND i.meta_rev = 0)))"
        for stars in sources.values())
    params: list[Any] = []
    for source_id, stars in sources.items():
        params += [source_id] if stars <= 0 else [source_id, stars]
    known = known or {}
    shared: dict[str, str] = {}  # many pictures have the same source and time of arrival
    rows = conn.execute(  # read one by one: all rows with their texts take 20 MB and more
        f"SELECT i.id, i.taken_at, i.source_id, i.remote, i.cached_at, i.favorite, "
        f"i.rating, i.added_at, i.fingerprint, {'h.' if last_shown else 'NULL AS '}last_shown, "
        f"i.width, i.height, {', '.join('i.' + c for c in EXCLUDE_COLUMNS)} FROM images i "
        + ("LEFT JOIN (SELECT image_id, MAX(shown_at) AS last_shown FROM history "
           "GROUP BY image_id) h ON h.image_id = i.id " if last_shown else "")
        + f"WHERE i.status = 'ok' AND i.hidden = 0 AND ({clauses})",
        params,
    )

    def candidate(r: sqlite3.Row) -> Candidate:
        source_id, added_at = r["source_id"], r["added_at"]
        new = Candidate(r["id"], r["taken_at"], f"{source_id}/{r['relpath']}",
                        shared.setdefault(source_id, source_id), bool(r["favorite"]),
                        shared.setdefault(added_at, added_at) if added_at else None,
                        r["fingerprint"], r["last_shown"], bool(r["remote"]),
                        int(r["rating"] or 0), source_id in live)
        old = known.get(new.id)
        return old if old == new else new

    out = [candidate(r) for r in rows
           if (r["source_id"] in on_demand or not excluded(r, exclude))
           and not (r["source_id"] in offline and r["remote"] and r["cached_at"] is None)
           and (orientation is None or r["source_id"] in on_demand
                or _fits_orientation(r["width"], r["height"], orientation))]
    return collapse_duplicates(out) if duplicates else out


def _colour(fp: str) -> tuple[int, int, int] | None:
    """The mean colour part of a fingerprint (None for a bare 16-digit hash)."""
    if len(fp) < 22:
        return None
    try:
        return int(fp[16:18], 16), int(fp[18:20], 16), int(fp[20:22], 16)
    except ValueError:
        return None


def _colour_near(a: tuple[int, int, int] | None, b: tuple[int, int, int] | None) -> bool:
    """Pictures with a very different mean colour are not similar, whatever their hash."""
    return a is None or b is None or all(abs(x - y) <= 12 for x, y in zip(a, b, strict=True))


def _preferred(c: Candidate) -> tuple[Any, ...]:
    """Which copy stays in the slideshow when pictures are duplicates."""
    return (not c.favorite, c.remote, c.source_id.casefold(), c.folder_key.casefold(), c.id)


def collapse_duplicates(candidates: list[Candidate]) -> list[Candidate]:
    """Keep one picture per group of equal or similar fingerprints (Hamming <= 3)."""
    if len(candidates) < 2:
        return candidates
    by_fp: dict[str, list[Candidate]] = {}
    rest: list[Candidate] = []
    for c in candidates:
        if c.fingerprint:
            by_fp.setdefault(c.fingerprint, []).append(c)
        else:
            rest.append(c)
    if not by_fp:
        return candidates
    fps = list(by_fp)
    parent = list(range(len(fps)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    # Hashes at distance <= 3 are equal in at least one of four 16-bit chunks, so only
    # hashes that share a chunk are compared. The chunks cover the 64 bits of the
    # difference hash, not the mean colour after it.
    buckets: list[dict[int, list[int]]] = [{}, {}, {}, {}]
    hashes = [int(fp[:16], 16) for fp in fps]
    colours = [_colour(fp) for fp in fps]
    for i, value in enumerate(hashes):
        for b in range(4):
            buckets[b].setdefault((value >> (16 * b)) & 0xFFFF, []).append(i)
    for i, value in enumerate(hashes):
        colour = colours[i]
        for b in range(4):
            for j in buckets[b][(value >> (16 * b)) & 0xFFFF]:
                if j > i and (value ^ hashes[j]).bit_count() <= 3 \
                        and _colour_near(colour, colours[j]):
                    union(i, j)
    groups: dict[int, list[Candidate]] = {}
    for i, fp in enumerate(fps):
        groups.setdefault(find(i), []).extend(by_fp[fp])
    kept = rest + [min(group, key=_preferred) for group in groups.values()]
    order = {c.id: i for i, c in enumerate(candidates)}
    kept.sort(key=lambda c: order[c.id])
    return kept


def _season_distance(taken_at: str | None, today: date) -> int | None:
    """Days between the picture's month and day and today's month and day, across the
    year (0: same day). A leap year makes 29 February a normal day for the comparison."""
    if not taken_at:
        return None
    try:
        taken = date.fromisoformat(str(taken_at)[:10])
        base = date(2000, today.month, today.day)
        target = date(2000, taken.month, taken.day)
    except ValueError:
        return None
    diff = abs((target - base).days)
    return min(diff, 366 - diff)


def _ordered(cands: list[Candidate], order: str) -> list[Candidate]:
    if order == "long_unseen":
        return sorted(cands, key=lambda c: (c.last_shown is not None, c.last_shown or "",
                                            c.folder_key.casefold()))
    if order == "newest":
        dated = sorted((c for c in cands if c.taken_at), key=lambda c: c.taken_at or "",
                       reverse=True)
        return dated + sorted((c for c in cands if not c.taken_at), key=lambda c: c.folder_key)
    if order == "oldest":
        dated = sorted((c for c in cands if c.taken_at), key=lambda c: c.taken_at or "")
        return dated + sorted((c for c in cands if not c.taken_at), key=lambda c: c.folder_key)
    return sorted(cands, key=lambda c: c.folder_key.lower())  # folder


class Playlist:
    def __init__(self, loader: Callable[[], list[Candidate]], order: str,
                 today: Callable[[], date] = date.today, rng: random.Random | None = None,
                 mix: str = "pictures", weights: Mapping[str, float] | None = None,
                 every: Mapping[str, int] | None = None, favorite: float = 1.0,
                 new: float = 1.0, new_days: int = 30,
                 adhoc: str | None = None) -> None:
        self._loader = loader
        self.order = order
        self.adhoc = adhoc
        self._adhoc_seen: set[int] = set()  # shown in the current ad-hoc session
        self._today = today
        self._rng = rng or random.Random()
        self.mix = mix
        self.weights: dict[str, float] = dict(weights or {})
        self.every: dict[str, int] = dict(every or {})
        self.boost = (favorite, new, new_days)
        self._boosted: dict[int, float] = {}  # shuffle: picture -> how many times as often
        self._boost_bag: list[int] = []
        self._cands: dict[int, Candidate] = {}
        self._known: set[int] = set()
        self._sources: dict[str, list[int]] = {}  # source id -> its candidates
        self._active_every: dict[str, int] = {}  # every-N sources that have pictures
        self._pool: list[int] = []  # candidates of the normal pick (not every-N)
        self._since: dict[str, int] = {}  # every-N source -> pictures since its last one
        self._sequence: list[int] = []  # sequential orders
        self._seq_last: int | None = None  # last picture taken from the sequence
        self._bag: list[int] = []  # shuffle orders: still to show in this round, popped from end
        self._source_bags: dict[str, list[int]] = {}  # shuffle by weight: per source
        self._round: set[int] = set()  # shuffle orders: shown in this round
        self._planned: list[int] = []  # picked by peek_ahead, returned by next in order
        self.history: list[int] = []
        self.cursor = -1
        self.refresh()

    # ------------------------------------------------------------------ candidates
    @property
    def candidates(self) -> Mapping[int, Candidate]:
        return self._cands

    def _order_now(self) -> str:
        if self.adhoc in ("favorites", "top_rated", "webcams"):
            return "shuffle"
        return self.adhoc or self.order

    def refresh(self) -> None:
        """Reload the candidates (after a scan or a settings change) without losing place."""
        all_cands = {c.id: c for c in self._loader()}
        self._known = set(all_cands)  # also the pictures a spotlight leaves out
        if self.adhoc:
            today = self._today()
            all_cands = {i: c for i, c in all_cands.items()
                         if in_spotlight(c, self.adhoc, today)}
        self._cands = all_cands
        self._sources = {}
        for c in self._cands.values():
            self._sources.setdefault(c.source_id, []).append(c.id)
        self._active_every = {s: n for s, n in self.every.items()
                              if n > 0 and len(self._sources.get(s, ())) == 1}
        if self.adhoc:  # an ad-hoc session shows every eligible picture once
            self._active_every = {}
        self._pool = [i for i, c in self._cands.items() if c.source_id not in self._active_every]
        if not self._pool:  # only every-N sources: show them like any other
            self._active_every, self._pool = {}, list(self._cands)
        self._adhoc_seen &= set(self._cands)
        self.history = [i for i in self.history if i in self._cands]
        self.cursor = min(self.cursor, len(self.history) - 1)
        if any(i not in self._cands for i in self._planned):
            self._discard_planned()
        self._boosted = self._boosts()
        self._boost_bag = [i for i in self._boost_bag if i in self._boosted]
        if self._order_now() in ("shuffle", "on_this_day"):
            self._round &= set(self._pool)
            self._source_bags.clear()
            self._fill_bag()
        else:
            pool = [self._cands[i] for i in self._pool]
            self._sequence = [c.id for c in _ordered(pool, self._order_now())]

    def _boosts(self) -> dict[int, float]:
        favorite, new, days = self.boost
        if self.adhoc or self._order_now() != "shuffle" or (favorite <= 1 and new <= 1):
            return {}
        since = (datetime.combine(self._today(), datetime.min.time(), UTC)
                 - timedelta(days=days)).isoformat()
        out = {}
        for i in self._pool:
            c = self._cands[i]
            if c.live:  # neither a favorite nor a new picture (ADR 0086)
                continue
            factor = max(favorite if c.favorite else 1.0,
                         new if c.added_at and c.added_at >= since else 1.0)
            if factor > 1:
                out[i] = factor
        if len(out) == len(self._pool):  # all alike: nothing to prefer
            return {}
        return out

    def set_boost(self, favorite: float, new: float, new_days: int = 30) -> None:
        if (favorite, new, new_days) != self.boost:
            self.boost = (favorite, new, new_days)
            self._discard_planned()
            self._boost_bag = []
            self.refresh()

    def set_order(self, order: str) -> None:
        if order != self.order:
            self.order = order
            self._discard_planned()
            self._round.clear()
            self._bag.clear()
            self.refresh()

    def set_adhoc(self, mode: str | None) -> None:
        if mode == self.adhoc:
            return
        self.adhoc = mode
        if mode is not None:
            # a new mode starts with its own order, not with pictures the user went back from
            del self.history[self.cursor + 1 :]
        self._adhoc_seen = set()
        self._seq_last = None
        self._discard_planned()
        self._round.clear()
        self._bag.clear()
        self._source_bags.clear()
        self.refresh()

    def adhoc_remaining(self) -> int:
        """Pictures of the running ad-hoc mode that were not shown in its session yet."""
        if not self.adhoc:
            return 0
        return sum(1 for image_id in self._cands if image_id not in self._adhoc_seen)

    def adhoc_count(self, mode: str) -> int:
        """How many pictures of the current candidate set a new ad-hoc mode has."""
        today = self._today()
        return sum(1 for c in self._cands.values() if in_spotlight(c, mode, today))

    def set_mix(self, mix: str, weights: Mapping[str, float], every: Mapping[str, int]) -> None:
        if (mix, dict(weights), dict(every)) != (self.mix, self.weights, self.every):
            self.mix, self.weights, self.every = mix, dict(weights), dict(every)
            self._discard_planned()
            self._bag.clear()
            self.refresh()

    def _discard_planned(self) -> None:
        for image_id in self._planned:
            self._round.discard(image_id)  # it comes again in this round
        self._planned = []

    def __len__(self) -> int:
        return len(self._cands)

    def _fill_bag(self) -> None:
        remaining = [i for i in self._pool if i not in self._round
                     and (not self.adhoc or i not in self._adhoc_seen)]
        if not remaining:
            if self.adhoc:  # every eligible picture was shown in this session
                self._bag = []
                return
            self._round.clear()  # round complete: start a new one
            remaining = list(self._pool)
        if self._order_now() == "on_this_day":
            # same day first, then one week around it, then two weeks, then the rest
            today = self._today()
            groups: list[list[int]] = [[], [], [], []]
            for image_id in remaining:
                distance = _season_distance(self._cands[image_id].taken_at, today)
                tier = 3 if distance is None or distance > 14 else (
                    2 if distance > 7 else 1 if distance > 0 else 0)
                groups[tier].append(image_id)
            for group in groups:
                self._rng.shuffle(group)
            remaining = groups[3] + groups[2] + groups[1] + groups[0]  # popped from end
        else:
            self._rng.shuffle(remaining)
        current = self._last()
        if len(remaining) > 1 and remaining[-1] == current:  # never the same image twice
            remaining[0], remaining[-1] = remaining[-1], remaining[0]
        self._bag = remaining

    def _pick_new(self) -> int | None:
        while self._planned:
            planned = self._planned.pop(0)
            if planned in self._cands:
                return planned
        return self._choose()

    def _choose(self) -> int | None:
        if not self._cands:
            return None
        if self.adhoc:
            return self._pick_normal()
        for source_id, n in sorted(self._active_every.items()):
            if self._since.get(source_id, 0) >= n:
                self._since[source_id] = 0
                return max(self._sources[source_id])  # the newest picture of that source
        image_id = self._pick_boosted()
        if image_id is None:
            image_id = self._pick_normal()
        for source_id in self._active_every:
            self._since[source_id] = self._since.get(source_id, 0) + 1
        return image_id

    def _pick_boosted(self) -> int | None:
        """An extra appearance of a favorite or new picture, or None for the normal pick.

        A picture with factor f comes f - 1 times more in between its normal turns: the
        extra picks are that share of all picks."""
        if not self._boosted:
            return None
        extra = sum(f - 1 for f in self._boosted.values())
        if self._rng.random() >= extra / (extra + len(self._pool)):
            return None
        current = self._last()
        if not self._boost_bag:
            bag = [i for i, f in self._boosted.items() for _ in range(max(1, round(f - 1)))]
            self._rng.shuffle(bag)
            self._boost_bag = bag
        for pos in range(len(self._boost_bag) - 1, -1, -1):
            if self._boost_bag[pos] != current:
                return self._boost_bag.pop(pos)
        return None  # only the picture on the screen is left

    def _pick_normal(self) -> int | None:
        if self._order_now() == "shuffle" and self.mix == "weights":
            return self._pick_weighted()
        if self._order_now() in ("shuffle", "on_this_day"):
            while True:
                if not self._bag:
                    self._fill_bag()
                    if not self._bag:
                        return None
                image_id = self._bag.pop()
                if image_id == self._last() and self._bag:  # after an extra pick of it
                    self._bag.insert(0, image_id)
                    image_id = self._bag.pop()
                if image_id in self._cands and image_id not in self._round:
                    self._round.add(image_id)
                    return image_id
        if not self._sequence:
            return None
        count = len(self._sequence)
        try:
            start = self._sequence.index(self._seq_last) + 1 if self._seq_last is not None else 0
        except ValueError:
            start = 0
        for step in range(count):
            image_id = self._sequence[(start + step) % count]
            if self.adhoc and image_id in self._adhoc_seen:
                continue
            self._seq_last = image_id
            return image_id
        return None

    def _pick_weighted(self) -> int | None:
        """A source by weight, then the next picture of its own round."""
        if self.adhoc:
            def unused(image_id: int) -> bool:
                return (image_id in self._cands and image_id not in self._adhoc_seen
                        and image_id not in self._planned)

            sources = [s for s, ids in self._sources.items() if any(unused(i) for i in ids)]
            if not sources:
                return None
            current = self._last()
            choice = sources
            for _ in range(3):
                source_id = self._rng.choices(
                    choice, [self.weights.get(s, 3.0) for s in choice])[0]
                bag = [i for i in self._sources[source_id] if unused(i)]
                if current in bag and len(bag) > 1:
                    bag.remove(current)
                if bag:
                    return self._rng.choice(bag)
                choice = [s for s in choice if s != source_id]
                if not choice:
                    break
            return None
        pool = set(self._pool)
        sources = [s for s, ids in self._sources.items() if s not in self._active_every
                   and any(i in pool for i in ids)]
        if not sources:
            return None
        current = self._last()
        choice = sources
        for _ in range(3):  # avoid showing the same picture twice in a row
            source_id = self._rng.choices(choice, [self.weights.get(s, 3.0) for s in choice])[0]
            bag = [i for i in self._source_bags.get(source_id, [])
                   if i in self._cands and i not in self._round]
            if not bag:
                ids = self._sources[source_id]
                bag = [i for i in ids if i not in self._round]
                if not bag:  # round of this source complete
                    self._round -= set(ids)
                    bag = list(ids)
                self._rng.shuffle(bag)
                if len(bag) > 1 and bag[-1] == current:
                    bag[0], bag[-1] = bag[-1], bag[0]
            image_id = bag.pop()
            self._source_bags[source_id] = bag
            self._round.add(image_id)
            if image_id != current or len(choice) == 1:
                return image_id
            choice = [s for s in choice if s != source_id]
        return image_id

    def _last(self) -> int | None:
        """The picture before the one being picked: the last planned one, or the current."""
        return self._planned[-1] if self._planned else self.current

    # ------------------------------------------------------------------ navigation
    @property
    def current(self) -> int | None:
        return self.history[self.cursor] if 0 <= self.cursor < len(self.history) else None

    def next(self) -> int | None:
        if self.cursor < len(self.history) - 1:
            self.cursor += 1
            return self.history[self.cursor]
        image_id = self._pick_new()
        if image_id is not None:
            self._push(image_id)
            if self.adhoc:
                self._adhoc_seen.add(image_id)
        return image_id

    def previous(self) -> int | None:
        if self.cursor > 0:
            self.cursor -= 1
        return self.current

    def show(self, image_id: int) -> int | None:
        if image_id not in self._cands:
            return None
        self._discard_planned()
        if image_id in self._sequence:
            self._seq_last = image_id  # the sequence goes on from here
        self._push(image_id)
        if self.adhoc:
            self._adhoc_seen.add(image_id)
        return image_id

    def known(self, image_id: int) -> bool:
        """The picture was a candidate at the last refresh (before any spotlight filter)."""
        return image_id in self._known

    def drop(self, image_id: int) -> None:
        """Forget an image that turned out to be unreadable."""
        cand = self._cands.pop(image_id, None)
        if image_id in self._planned:
            self._planned.remove(image_id)
        if cand is not None and image_id in self._sources.get(cand.source_id, []):
            self._sources[cand.source_id].remove(image_id)
            if not self._sources[cand.source_id]:
                del self._sources[cand.source_id]
                self._active_every.pop(cand.source_id, None)
        if image_id in self._pool:
            self._pool.remove(image_id)
        self._boosted.pop(image_id, None)
        self._adhoc_seen.discard(image_id)
        self._boost_bag = [i for i in self._boost_bag if i != image_id]
        self.history = [i for i in self.history if i != image_id]
        self.cursor = min(self.cursor, len(self.history) - 1)
        if image_id in self._sequence:
            self._sequence.remove(image_id)

    def _push(self, image_id: int) -> None:
        del self.history[self.cursor + 1 :]  # forward history ends here, like a browser
        self.history.append(image_id)
        if len(self.history) > HISTORY_LIMIT:
            del self.history[: len(self.history) - HISTORY_LIMIT]
        self.cursor = len(self.history) - 1

    def peek_next(self) -> int | None:
        """The image ``next`` would return, for prefetching (may differ after a refresh)."""
        ahead = self.peek_ahead(1)
        return ahead[0] if ahead else None

    def peek_ahead(self, n: int) -> list[int]:
        """The next ``n`` images in the order ``next`` returns them, so that pictures from
        the network can be loaded in time. They stay reserved until ``next`` takes them."""
        if self.cursor < len(self.history) - 1:
            return self.history[self.cursor + 1 : self.cursor + 1 + n]
        self._planned = [i for i in self._planned if i in self._cands]
        while len(self._planned) < n:
            image_id = self._choose()
            if image_id is None or (self._planned and image_id == self._planned[-1]):
                break
            self._planned.append(image_id)
        return self._planned[:n]
