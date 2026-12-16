# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""Which image comes next.

Shuffle shows every image once before any image repeats. ``previous`` and ``next`` move
through the history of this session first, like the back and forward buttons of a
browser; only at its end does ``next`` pick a new image.

Mix (ADR 0017): with ``mix = "weights"`` shuffle first picks a source by its weight, then
the next picture of that source's round, so a small source gets its share of the time.
A source with ``every`` = N is left out of that and its newest picture comes after every
N other pictures (webcams), in every order.
"""

from __future__ import annotations

import random
import sqlite3
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

HISTORY_LIMIT = 500


@dataclass(frozen=True)
class Candidate:
    id: int
    taken_at: str | None  # ISO date-time or None
    folder_key: str  # source id + relative path
    source_id: str = ""


def shares(counts: Mapping[str, int], weights: Mapping[str, float],
           every: Mapping[str, int], weighted: bool) -> dict[str, float]:
    """Expected share of the pictures shown per source (0..1), as the Playlist picks them.
    ``counts``: pictures per source; ``weighted``: shuffle with mix by weight."""
    counts = {s: n for s, n in counts.items() if n > 0}
    ev = {s: n for s, n in every.items() if n > 0 and s in counts}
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


def load_candidates(conn: sqlite3.Connection,
                    sources: Mapping[str, int] | Sequence[str],
                    exclude: Sequence[str] = (),
                    offline: Collection[str] = ()) -> list[Candidate]:
    """Shown pictures of ``sources``: source id -> minimum rating in stars (0: all).

    ``exclude``: texts (lower case) that keep a picture out (``excluded``). ``offline``:
    sources that do not answer now; of these only pictures in the cache come. A picture of
    a remote folder whose file was never read (``meta_rev`` 0) passes the rating filter
    until its rating is known (ADR 0018)."""
    if not isinstance(sources, Mapping):
        sources = dict.fromkeys(sources, 0)
    if not sources:
        return []
    clauses = " OR ".join(
        "source_id = ?" if stars <= 0 else
        "(source_id = ? AND (COALESCE(rating, 0) >= ? OR (remote = 1 AND meta_rev = 0)))"
        for stars in sources.values())
    params: list[Any] = []
    for source_id, stars in sources.items():
        params += [source_id] if stars <= 0 else [source_id, stars]
    rows = conn.execute(
        f"SELECT id, taken_at, source_id, remote, cached_at, {', '.join(EXCLUDE_COLUMNS)} "
        f"FROM images WHERE status = 'ok' AND ({clauses})",
        params,
    ).fetchall()
    return [Candidate(r["id"], r["taken_at"], f"{r['source_id']}/{r['relpath']}", r["source_id"])
            for r in rows
            if not excluded(r, exclude)
            and not (r["source_id"] in offline and r["remote"] and r["cached_at"] is None)]


def _ordered(cands: list[Candidate], order: str) -> list[Candidate]:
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
                 every: Mapping[str, int] | None = None) -> None:
        self._loader = loader
        self.order = order
        self._today = today
        self._rng = rng or random.Random()
        self.mix = mix
        self.weights: dict[str, float] = dict(weights or {})
        self.every: dict[str, int] = dict(every or {})
        self._cands: dict[int, Candidate] = {}
        self._sources: dict[str, list[int]] = {}  # source id -> its candidates
        self._active_every: dict[str, int] = {}  # every-N sources that have pictures
        self._pool: list[int] = []  # candidates of the normal pick (not every-N)
        self._since: dict[str, int] = {}  # every-N source -> pictures since its last one
        self._sequence: list[int] = []  # sequential orders
        self._seq_last: int | None = None  # last picture taken from the sequence
        self._bag: list[int] = []  # shuffle orders: still to show in this round, popped from end
        self._source_bags: dict[str, list[int]] = {}  # shuffle by weight: per source
        self._round: set[int] = set()  # shuffle orders: shown in this round
        self._planned: int | None = None  # picked by peek_next, returned by next
        self.history: list[int] = []
        self.cursor = -1
        self.refresh()

    # ------------------------------------------------------------------ candidates
    def refresh(self) -> None:
        """Reload the candidates (after a scan or a settings change) without losing place."""
        self._cands = {c.id: c for c in self._loader()}
        self._sources = {}
        for c in self._cands.values():
            self._sources.setdefault(c.source_id, []).append(c.id)
        self._active_every = {s: n for s, n in self.every.items() if n > 0 and s in self._sources}
        self._pool = [i for i, c in self._cands.items() if c.source_id not in self._active_every]
        if not self._pool:  # only every-N sources: show them like any other
            self._active_every, self._pool = {}, list(self._cands)
        self.history = [i for i in self.history if i in self._cands]
        self.cursor = min(self.cursor, len(self.history) - 1)
        if self._planned is not None and self._planned not in self._cands:
            self._discard_planned()
        if self.order in ("shuffle", "on_this_day"):
            self._round &= set(self._pool)
            self._source_bags.clear()
            self._fill_bag()
        else:
            pool = [self._cands[i] for i in self._pool]
            self._sequence = [c.id for c in _ordered(pool, self.order)]

    def set_order(self, order: str) -> None:
        if order != self.order:
            self.order = order
            self._discard_planned()
            self._round.clear()
            self._bag.clear()
            self.refresh()

    def set_mix(self, mix: str, weights: Mapping[str, float], every: Mapping[str, int]) -> None:
        if (mix, dict(weights), dict(every)) != (self.mix, self.weights, self.every):
            self.mix, self.weights, self.every = mix, dict(weights), dict(every)
            self._discard_planned()
            self._bag.clear()
            self.refresh()

    def _discard_planned(self) -> None:
        if self._planned is not None:
            self._round.discard(self._planned)  # it comes again in this round
            self._planned = None

    def __len__(self) -> int:
        return len(self._cands)

    def _fill_bag(self) -> None:
        remaining = [i for i in self._pool if i not in self._round]
        if not remaining:  # round complete: start a new one
            self._round.clear()
            remaining = list(self._pool)
        self._rng.shuffle(remaining)
        if self.order == "on_this_day":
            md = self._today().strftime("-%m-%d")
            today = [i for i in remaining if (self._cands[i].taken_at or "")[4:10] == md]
            today_set = set(today)
            rest = [i for i in remaining if i not in today_set]
            remaining = rest + today  # popped from the end: today's first
        current = self.current
        if len(remaining) > 1 and remaining[-1] == current:  # never the same image twice
            remaining[0], remaining[-1] = remaining[-1], remaining[0]
        self._bag = remaining

    def _pick_new(self) -> int | None:
        planned, self._planned = self._planned, None
        if planned is not None and planned in self._cands:
            return planned
        return self._choose()

    def _choose(self) -> int | None:
        if not self._cands:
            return None
        for source_id, n in sorted(self._active_every.items()):
            if self._since.get(source_id, 0) >= n:
                self._since[source_id] = 0
                return max(self._sources[source_id])  # the newest picture of that source
        image_id = self._pick_normal()
        for source_id in self._active_every:
            self._since[source_id] = self._since.get(source_id, 0) + 1
        return image_id

    def _pick_normal(self) -> int | None:
        if self.order == "shuffle" and self.mix == "weights":
            return self._pick_weighted()
        if self.order in ("shuffle", "on_this_day"):
            while True:
                if not self._bag:
                    self._fill_bag()
                image_id = self._bag.pop()
                if image_id in self._cands and image_id not in self._round:
                    self._round.add(image_id)
                    return image_id
        if not self._sequence:
            return None
        try:
            pos = self._sequence.index(self._seq_last) + 1 if self._seq_last is not None else 0
        except ValueError:
            pos = 0
        self._seq_last = self._sequence[pos % len(self._sequence)]
        return self._seq_last

    def _pick_weighted(self) -> int | None:
        """A source by weight, then the next picture of its own round."""
        pool = set(self._pool)
        sources = [s for s, ids in self._sources.items() if s not in self._active_every
                   and any(i in pool for i in ids)]
        if not sources:
            return None
        current = self.current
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
        return image_id

    def drop(self, image_id: int) -> None:
        """Forget an image that turned out to be unreadable."""
        cand = self._cands.pop(image_id, None)
        if self._planned == image_id:
            self._planned = None
        if cand is not None and image_id in self._sources.get(cand.source_id, []):
            self._sources[cand.source_id].remove(image_id)
            if not self._sources[cand.source_id]:
                del self._sources[cand.source_id]
                self._active_every.pop(cand.source_id, None)
        if image_id in self._pool:
            self._pool.remove(image_id)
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
        if self.cursor < len(self.history) - 1:
            return self.history[self.cursor + 1]
        if self._planned is None or self._planned not in self._cands:
            self._planned = self._choose()
        return self._planned
