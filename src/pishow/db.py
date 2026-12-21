# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""SQLite database shared by the display and the server process.

WAL mode lets the display read the index while the server writes it. The schema is
migrated forward with PRAGMA user_version; migrations never run backwards.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

MIGRATIONS: list[str] = [
    # 1
    """
    CREATE TABLE images (
        id INTEGER PRIMARY KEY,
        source_id TEXT NOT NULL,
        path TEXT NOT NULL UNIQUE,
        relpath TEXT NOT NULL,
        size INTEGER NOT NULL,
        mtime REAL NOT NULL,
        taken_at TEXT,
        width INTEGER,
        height INTEGER,
        camera TEXT,
        lens TEXT,
        exposure_time TEXT,
        f_number REAL,
        iso INTEGER,
        focal_length REAL,
        gps_lat REAL,
        gps_lon REAL,
        title TEXT,
        description TEXT,
        keywords TEXT,
        rating INTEGER,
        status TEXT NOT NULL DEFAULT 'ok',
        indexed_at TEXT NOT NULL,
        scan INTEGER NOT NULL DEFAULT 0
    );
    CREATE INDEX images_source ON images(source_id);
    CREATE INDEX images_taken ON images(taken_at);
    CREATE TABLE history (
        id INTEGER PRIMARY KEY,
        image_id INTEGER NOT NULL,
        shown_at TEXT NOT NULL
    );
    CREATE INDEX history_image ON history(image_id);
    CREATE TABLE sync_runs (
        id INTEGER PRIMARY KEY,
        source_id TEXT NOT NULL,
        started_at TEXT NOT NULL,
        finished_at TEXT,
        status TEXT NOT NULL,
        message TEXT
    );
    CREATE INDEX sync_runs_source ON sync_runs(source_id, id);
    """,
    # 2: place names from XMP/IPTC; rows with an older meta_rev are read again (indexer)
    """
    ALTER TABLE images ADD COLUMN place TEXT;
    ALTER TABLE images ADD COLUMN meta_rev INTEGER NOT NULL DEFAULT 0
    """,
    # 3: picture cache of remote folders (cache.py, ADR 0018): remote = 1 rows may have no
    # file; cached_at is when it was loaded (NULL: not on the card)
    """
    ALTER TABLE images ADD COLUMN remote INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE images ADD COLUMN cached_at REAL;
    CREATE INDEX images_cached ON images(cached_at) WHERE cached_at IS NOT NULL
    """,
    # 4: cached pictures are scaled to the screen (ADR 0021): the screen size they were
    # made for, "WIDTHxHEIGHT" (NULL: the original as loaded, older rows), and the bytes on
    # the card (NULL: size, the size at the source)
    """
    ALTER TABLE images ADD COLUMN cached_for TEXT;
    ALTER TABLE images ADD COLUMN cached_bytes INTEGER
    """,
    # 5: place from the GPS coordinates (geo.py, ADR 0025): the nearest town and its ISO
    # country code; NULL: not looked up yet, '': no town nearby
    """
    ALTER TABLE images ADD COLUMN geo_place TEXT;
    ALTER TABLE images ADD COLUMN geo_country TEXT
    """,
    # 6: favorites and hidden pictures, set in the web interface, and when a picture came
    # to the frame (NULL: before this migration) for "new pictures more often" (ADR 0027)
    """
    ALTER TABLE images ADD COLUMN favorite INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE images ADD COLUMN hidden INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE images ADD COLUMN added_at TEXT
    """,
    # 7: performance figures of the last 31 days (stats.py, ADR 0028): system samples every
    # 5 minutes, and each picture loaded from a picture source
    """
    CREATE TABLE stats (
        ts INTEGER PRIMARY KEY,
        cpu_pct REAL,
        load REAL,
        mem_pct REAL,
        temp_c REAL,
        disk_pct REAL,
        written INTEGER,
        cache_bytes INTEGER
    );
    CREATE TABLE loads (
        id INTEGER PRIMARY KEY,
        ts REAL NOT NULL,
        source_id TEXT NOT NULL,
        seconds REAL NOT NULL,
        scale_s REAL,
        bytes INTEGER,
        ok INTEGER NOT NULL
    );
    CREATE INDEX loads_ts ON loads(ts)
    """,
    # 8: creator / photographer from EXIF Artist, XMP dc:creator or IPTC by-line
    """
    ALTER TABLE images ADD COLUMN artist TEXT
    """,
    # 9: perceptual fingerprint for duplicate detection (ADR 0042)
    """
    ALTER TABLE images ADD COLUMN fingerprint TEXT;
    CREATE INDEX images_fingerprint ON images(fingerprint)
    """,
    # 10: ad-hoc sessions and which history rows were shown by one (ADR 0049)
    """
    CREATE TABLE adhoc_sessions (
        id INTEGER PRIMARY KEY,
        mode TEXT NOT NULL,
        started_at TEXT NOT NULL,
        ended_at TEXT,
        end_reason TEXT
    );
    CREATE INDEX adhoc_sessions_started ON adhoc_sessions(started_at);
    ALTER TABLE history ADD COLUMN adhoc_session INTEGER
    """,
    # 11: important events for Settings › System › Logs, kept for 30 days (ADR 0049)
    """
    CREATE TABLE events (
        id INTEGER PRIMARY KEY,
        at TEXT NOT NULL,
        kind TEXT NOT NULL,
        level TEXT NOT NULL DEFAULT 'info',
        data TEXT NOT NULL DEFAULT '{}'
    );
    CREATE INDEX events_at ON events(at)
    """,
]


def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10, isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=10000")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def migrate(conn: sqlite3.Connection) -> None:
    # Display and server start at the same time: read the version inside the write lock.
    while True:
        conn.execute("BEGIN IMMEDIATE")
        try:
            current = conn.execute("PRAGMA user_version").fetchone()[0]
            if current >= len(MIGRATIONS):
                conn.execute("COMMIT")
                return
            # executescript would commit on its own; run the statements one by one instead
            for statement in (s.strip() for s in MIGRATIONS[current].split(";")):
                if statement:
                    conn.execute(statement)
            conn.execute(f"PRAGMA user_version={current + 1}")
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise


def open_db(path: Path) -> sqlite3.Connection:
    conn = connect(path)
    migrate(conn)
    return conn
