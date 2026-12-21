# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""Important events of the frame for Settings › System › Logs (ADR 0049).

Events are stored for 30 days. ``kind`` names the message in the locales, ``data`` holds
its values as JSON. Secrets and passwords never go into an event.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

EVENT_DAYS = 30
EVENT_LIMIT = 500
MAX_EVENTS = 5000  # rows kept at most, whatever their age


def now_iso(at: datetime | None = None) -> str:
    return (at or datetime.now(UTC)).isoformat(timespec="microseconds")


def prune(conn: sqlite3.Connection, days: int = EVENT_DAYS) -> None:
    cutoff = now_iso(datetime.now(UTC) - timedelta(days=days))
    try:
        conn.execute("DELETE FROM events WHERE at < ?", (cutoff,))
        # also a flood of events in a short time stays bounded
        conn.execute("DELETE FROM events WHERE id <= (SELECT MAX(id) FROM events) - ?",
                     (MAX_EVENTS,))
    except sqlite3.Error as exc:
        log.warning("logbook: cannot prune events: %s", exc)


def record(conn: sqlite3.Connection, kind: str, level: str = "info", *,
           at: str | None = None, **data: Any) -> None:
    """Add an event; never lets a log failure break the action that caused it."""
    try:
        conn.execute(
            "INSERT INTO events (at, kind, level, data) VALUES (?, ?, ?, ?)",
            (at or now_iso(), kind, level,
             json.dumps(data, ensure_ascii=False, separators=(",", ":"))))
        prune(conn)
    except sqlite3.Error as exc:
        log.warning("logbook: cannot write event %s: %s", kind, exc)


def record_path(path: Path, kind: str, level: str = "info", **data: Any) -> None:
    """Record an event from a thread that has no database connection of its own."""
    from pishow import db

    try:
        conn = db.connect(path)
    except sqlite3.Error as exc:
        log.warning("logbook: cannot open database for %s: %s", kind, exc)
        return
    try:
        record(conn, kind, level, **data)
    finally:
        conn.close()


def recent(conn: sqlite3.Connection, days: int = EVENT_DAYS,
           limit: int = EVENT_LIMIT) -> list[dict[str, Any]]:
    cutoff = now_iso(datetime.now(UTC) - timedelta(days=days))
    rows = conn.execute(
        "SELECT id, at, kind, level, data FROM events WHERE at >= ? ORDER BY id DESC LIMIT ?",
        (cutoff, limit)).fetchall()
    out = []
    for row in rows:
        try:
            data = json.loads(row["data"] or "{}")
        except (TypeError, ValueError):
            data = {}
        out.append({"id": row["id"], "at": row["at"], "kind": row["kind"],
                    "level": row["level"], "data": data if isinstance(data, dict) else {}})
    return out
