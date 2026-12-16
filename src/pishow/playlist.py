# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""Which image comes next.

Shuffle shows every image once before any image repeats. ``previous`` and ``next`` move
through the history of this session first, like the back and forward buttons of a
browser; only at its end does ``next`` pick a new image.
"""

from __future__ import annotations

import random
import sqlite3
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

HISTORY_LIMIT = 500


@dataclass(frozen=True)
class Candidate:
    id: int
    taken_at: str | None  # ISO date-time or None
    folder_key: str  # source id + relative path


def load_candidates(conn: sqlite3.Connection,
                    sources: Mapping[str, int] | Sequence[str]) -> list[Candidate]:
    """Shown pictures of ``sources``: source id -> minimum rating in stars (0: all)."""
    if not isinstance(sources, Mapping):
        sources = dict.fromkeys(sources, 0)
    if not sources:
        return []
    clauses = " OR ".join(
        "source_id = ?" if stars <= 0 else "(source_id = ? AND COALESCE(rating, 0) >= ?)"
        for stars in sources.values())
    params: list[Any] = []
    for source_id, stars in sources.items():
        params += [source_id] if stars <= 0 else [source_id, stars]
    rows = conn.execute(
        f"SELECT id, taken_at, source_id, relpath FROM images "
        f"WHERE status = 'ok' AND ({clauses})",
        params,
    ).fetchall()
    return [Candidate(r["id"], r["taken_at"], f"{r['source_id']}/{r['relpath']}") for r in rows]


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
                 today: Callable[[], date] = date.today, rng: random.Random | None = None) -> None:
        self._loader = loader
        self.order = order
        self._today = today
        self._rng = rng or random.Random()
        self._cands: dict[int, Candidate] = {}
        self._sequence: list[int] = []  # sequential orders
        self._bag: list[int] = []  # shuffle orders: still to show in this round, popped from end
        self._round: set[int] = set()  # shuffle orders: shown in this round
        self.history: list[int] = []
        self.cursor = -1
        self.refresh()

    # ------------------------------------------------------------------ candidates
    def refresh(self) -> None:
        """Reload the candidates (after a scan or a settings change) without losing place."""
        self._cands = {c.id: c for c in self._loader()}
        self.history = [i for i in self.history if i in self._cands]
        self.cursor = min(self.cursor, len(self.history) - 1)
        if self.order in ("shuffle", "on_this_day"):
            self._round &= self._cands.keys()
            self._fill_bag()
        else:
            self._sequence = [c.id for c in _ordered(list(self._cands.values()), self.order)]

    def set_order(self, order: str) -> None:
        if order != self.order:
            self.order = order
            self._round.clear()
            self._bag.clear()
            self.refresh()

    def __len__(self) -> int:
        return len(self._cands)

    def _fill_bag(self) -> None:
        remaining = [i for i in self._cands if i not in self._round]
        if not remaining:  # round complete: start a new one
            self._round.clear()
            remaining = list(self._cands)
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
        if not self._cands:
            return None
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
        current = self.history[-1] if self.history else None
        try:
            pos = self._sequence.index(current) + 1 if current is not None else 0
        except ValueError:
            pos = 0
        return self._sequence[pos % len(self._sequence)]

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
        self._push(image_id)
        return image_id

    def drop(self, image_id: int) -> None:
        """Forget an image that turned out to be unreadable."""
        self._cands.pop(image_id, None)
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
        if self.order in ("shuffle", "on_this_day"):
            if not self._bag:
                self._fill_bag()
            while self._bag and (self._bag[-1] not in self._cands or self._bag[-1] in self._round):
                self._bag.pop()
            return self._bag[-1] if self._bag else None
        return self._pick_new()
