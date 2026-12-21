# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""Performance figures: 31 days kept, 30 shown (Settings › System, ADR 0028).

The server samples the system every 5 minutes into ``stats``; every picture loaded from a
picture source adds a row to ``loads`` (display and server process). Rows older than
``KEEP_DAYS`` go away. ``summary`` groups them for the charts: 24 hours in hours (lines in
5-minute steps), 30 days in days (lines in hours).
"""

from __future__ import annotations

import logging
import sqlite3
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pishow import system

log = logging.getLogger(__name__)

SAMPLE_S = 300
KEEP_DAYS = 31  # one more than the charts show: the first day is complete
RANGES = {"24h": (86400, 3600, SAMPLE_S), "30d": (30 * 86400, 86400, 3600)}
# range -> (length, bucket of the bars, step of the lines), in seconds


def record_load(conn: sqlite3.Connection, source_id: str, seconds: float, scale_s: float,
                size: int | None, ok: bool) -> None:
    """One picture loaded from a source: network time, time to scale it, bytes."""
    try:
        conn.execute("INSERT INTO loads (ts, source_id, seconds, scale_s, bytes, ok) "
                     "VALUES (?, ?, ?, ?, ?, ?)",
                     (time.time(), source_id, round(seconds, 3), round(scale_s, 3), size,
                      int(ok)))
    except sqlite3.Error as exc:  # figures must never stop a picture
        log.warning("stats: %s", exc)


def _cpu_times(proc: str = "/proc/stat") -> tuple[int, int] | None:
    """(busy, total) jiffies of all CPUs since boot."""
    try:
        with open(proc) as f:
            parts = [int(x) for x in f.readline().split()[1:]]
    except (OSError, ValueError):
        return None
    if len(parts) < 4:
        return None
    idle = parts[3] + (parts[4] if len(parts) > 4 else 0)  # idle + iowait
    return sum(parts) - idle, sum(parts)


@dataclass
class Sampler:
    """Writes one row of system figures every 5 minutes."""

    data_dir: Path
    connect: Callable[[], sqlite3.Connection]
    cache_bytes: Callable[[sqlite3.Connection], int | None] = lambda conn: None
    _cpu: tuple[int, int] | None = None
    _written: int | None = None
    _stop: threading.Event = field(default_factory=threading.Event)

    def sample(self, conn: sqlite3.Connection, now: float | None = None) -> dict[str, Any]:
        now = time.time() if now is None else now
        info = system.info(self.data_dir)
        cpu = _cpu_times()
        cpu_pct = None
        if cpu and self._cpu and cpu[1] > self._cpu[1]:
            cpu_pct = round(100 * (cpu[0] - self._cpu[0]) / (cpu[1] - self._cpu[1]), 1)
        self._cpu = cpu
        written = info.get("disk_written")
        delta = None
        if written is not None and self._written is not None:
            delta = written - self._written if written >= self._written else written  # reboot
        self._written = written
        mem, disk = info.get("memory") or {}, info.get("disk") or {}
        row = {
            "ts": int(now // SAMPLE_S * SAMPLE_S),
            "cpu_pct": cpu_pct,
            "load": round(info["load"], 2) if info.get("load") is not None else None,
            "mem_pct": round(100 * (1 - mem["MemAvailable"] / mem["MemTotal"]), 1)
            if mem.get("MemTotal") else None,
            "temp_c": info.get("cpu_temp_c"),
            "disk_pct": round(100 * disk["used"] / disk["total"], 1)
            if disk.get("total") else None,
            "written": delta,
            "cache_bytes": self.cache_bytes(conn),
        }
        if cpu_pct is not None or delta is not None:  # the first call only sets the counters
            conn.execute(
                f"INSERT OR REPLACE INTO stats ({', '.join(row)}) "
                f"VALUES ({', '.join('?' for _ in row)})", tuple(row.values()))
        return row

    def prune(self, conn: sqlite3.Connection, now: float | None = None) -> None:
        cutoff = (time.time() if now is None else now) - KEEP_DAYS * 86400
        conn.execute("DELETE FROM stats WHERE ts < ?", (cutoff,))
        conn.execute("DELETE FROM loads WHERE ts < ?", (cutoff,))

    def start(self) -> threading.Thread:
        def loop() -> None:
            conn = self.connect()
            pruned = 0.0
            wait = 60.0  # the first sample only sets the counters; the next one a minute later
            while True:
                try:
                    self.sample(conn)
                    if time.time() - pruned > 3600:
                        self.prune(conn)
                        pruned = time.time()
                except Exception:  # never let the sampler die
                    log.exception("stats sample failed")
                if self._stop.wait(wait):
                    return
                wait = SAMPLE_S - time.time() % SAMPLE_S + 1

        thread = threading.Thread(target=loop, name="stats", daemon=True)
        thread.start()
        return thread

    def stop(self) -> None:
        self._stop.set()


def summary(conn: sqlite3.Connection, span: str, now: float | None = None) -> dict[str, Any]:
    """The figures of ``span`` ("24h" or "30d") grouped for the charts."""
    length, bucket, step = RANGES.get(span, RANGES["24h"])
    now = time.time() if now is None else now
    end = (int(now) // bucket + 1) * bucket
    start = end - length
    tz = _utc_offset(now)

    def lines(column: str) -> list[tuple[int, float | None]]:
        return [(int(r[0]), r[1]) for r in conn.execute(
            f"SELECT (ts + ?) / ? * ? - ? AS b, AVG({column}) FROM stats "
            "WHERE ts >= ? AND ts < ? GROUP BY b ORDER BY b",
            (tz, step, step, tz, start, end))]

    def bars(sql: str, *args: Any) -> list[tuple[int, Any]]:
        return [(int(r[0]), *r[1:]) for r in conn.execute(sql, (tz, bucket, bucket, tz, *args))]

    loads = bars("SELECT (CAST(ts AS INTEGER) + ?) / ? * ? - ? AS b, COUNT(*), AVG(seconds), "
                 "MAX(seconds), AVG(scale_s), SUM(1 - ok) FROM loads "
                 "WHERE ts >= ? AND ts < ? GROUP BY b ORDER BY b", start, end)
    written = bars("SELECT (ts + ?) / ? * ? - ? AS b, SUM(written) FROM stats "
                   "WHERE ts >= ? AND ts < ? GROUP BY b ORDER BY b", start, end)
    total = conn.execute("SELECT COUNT(*), AVG(seconds), MAX(seconds), SUM(1 - ok) "
                         "FROM loads WHERE ts >= ?", (start,)).fetchone()
    sums = conn.execute("SELECT SUM(written), MAX(temp_c), AVG(cpu_pct), COUNT(*), "
                        "AVG(mem_pct) FROM stats WHERE ts >= ?", (start,)).fetchone()
    filled = [v for _b, v in written if v is not None]
    return {
        "span": span, "start": start, "end": end, "bucket": bucket, "step": step,
        "cpu": lines("cpu_pct"), "mem": lines("mem_pct"), "temp": lines("temp_c"),
        "loads": loads, "written": written,
        "total": {"loads": total[0] or 0, "load_avg": total[1], "load_max": total[2],
                  "failed": total[3] or 0, "written": sums[0], "temp_max": sums[1],
                  "cpu_avg": sums[2], "samples": sums[3] or 0, "mem_avg": sums[4],
                  # bytes written per bar (hour or day) that has figures
                  "written_avg": sum(filled) / len(filled) if filled else None},
    }


def written_day(conn: sqlite3.Connection, now: float, cache_on_card: bool,
                min_covered_s: int) -> float | None:
    """Bytes written to the SD card in a day, from the figures of the last 24 hours;
    None if they cover less than ``min_covered_s``. With the cache on the card, what
    it grew by in a sample does not count: a cache that is still filling writes each
    picture once, and that wears the card no more than a cache that is full (ADR 0077).
    Pictures that replace older ones in a full cache still count."""
    rows = conn.execute("SELECT written, cache_bytes FROM stats WHERE ts >= ? ORDER BY ts",
                        (now - 86400,)).fetchall()
    total, samples, before = 0.0, 0, None
    for written, cache_bytes in rows:
        if written is not None:
            grown = 0
            if cache_on_card and cache_bytes is not None and before is not None:
                grown = max(0, cache_bytes - before)
            total += max(0, written - grown)
            samples += 1
        if cache_bytes is not None:
            before = cache_bytes
    covered = samples * SAMPLE_S
    if not samples or covered < min_covered_s:
        return None
    return total * 86400 / covered


def _utc_offset(now: float) -> int:
    """Seconds east of UTC of the frame's time zone, so that days start at midnight."""
    t = time.localtime(now)
    return t.tm_gmtoff if hasattr(t, "tm_gmtoff") else -time.timezone
