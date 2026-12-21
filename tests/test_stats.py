# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
import time

from pishow import db, stats, system
from pishow.server import charts


def test_sampler_writes_deltas_and_prunes(tmp_path, monkeypatch):
    conn = db.open_db(tmp_path / "x.db")
    figures = iter([(100, 1000), (150, 1100)])
    monkeypatch.setattr(stats, "_cpu_times", lambda: next(figures))
    written = iter([5000, 9000])
    monkeypatch.setattr(system, "info", lambda d: {
        "disk_written": next(written), "load": 0.5, "cpu_temp_c": 51.0,
        "memory": {"MemTotal": 1000, "MemAvailable": 250},
        "disk": {"total": 200, "used": 50, "free": 150}})
    sampler = stats.Sampler(tmp_path, lambda: conn, cache_bytes=lambda c: 42)
    sampler.sample(conn, now=1_000_000)  # only sets the counters
    assert conn.execute("SELECT COUNT(*) FROM stats").fetchone()[0] == 0
    row = sampler.sample(conn, now=1_000_300)
    assert row["cpu_pct"] == 50.0 and row["written"] == 4000 and row["mem_pct"] == 75.0
    assert row["disk_pct"] == 25.0 and row["cache_bytes"] == 42
    stats.record_load(conn, "cloud", 1.5, 0.3, 2000, True)
    conn.execute("INSERT INTO loads (ts, source_id, seconds, ok) VALUES (1, 'x', 1, 1)")
    sampler.prune(conn)
    assert conn.execute("SELECT COUNT(*) FROM loads").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM stats").fetchone()[0] == 0  # 1970 is old


def test_writes_of_a_filling_cache_do_not_count_as_wear(tmp_path):
    conn = db.open_db(tmp_path / "x.db")
    now = 1_800_000_000
    # 12 hours: 10 MB written every 5 minutes, of which the cache grew by 8 MB
    for i in range(144):
        conn.execute("INSERT INTO stats (ts, written, cache_bytes) VALUES (?, ?, ?)",
                     (now - 43200 + i * 300, 10_000_000, 8_000_000 * i))
    day = stats.written_day(conn, now, cache_on_card=True, min_covered_s=6 * 3600)
    assert round(day) == round((144 * 10_000_000 - 143 * 8_000_000) * 2)
    # on a USB drive, the cache writes nothing to the card: every byte counts
    assert stats.written_day(conn, now, False, 6 * 3600) == 144 * 10_000_000 * 2
    # a full cache that replaces pictures does not grow: those writes count
    conn.execute("UPDATE stats SET cache_bytes = 5")
    assert stats.written_day(conn, now, True, 6 * 3600) == 144 * 10_000_000 * 2
    # less than 6 hours of figures: still measuring
    conn.execute("DELETE FROM stats WHERE ts < ?", (now - 5 * 3600,))
    assert stats.written_day(conn, now, True, 6 * 3600) is None


def test_summary_groups_by_hour_and_day(tmp_path):
    conn = db.open_db(tmp_path / "x.db")
    now = time.time()
    for i in range(48):
        conn.execute("INSERT INTO stats (ts, cpu_pct, written) VALUES (?, ?, ?)",
                     (int((now - i * 1800) // 300 * 300), 10.0 + i, 1000))
    for seconds in (1.0, 3.0):
        stats.record_load(conn, "cloud", seconds, 0.2, 100, True)
    stats.record_load(conn, "cloud", 30, 0, None, False)
    day = stats.summary(conn, "24h", now)
    assert day["total"]["loads"] == 3 and day["total"]["failed"] == 1
    assert day["total"]["load_max"] == 30
    inside = conn.execute("SELECT COUNT(*) FROM stats WHERE ts >= ?", (day["start"],)).fetchone()[0]
    assert sum(v for _, v in day["written"]) == inside * 1000 and len(day["written"]) <= 25
    assert all(b % 3600 == (-time.localtime(b).tm_gmtoff) % 3600 for b, _ in day["written"])
    assert len(day["cpu"]) <= 49
    month = stats.summary(conn, "30d", now)
    assert len(month["written"]) <= 2 and sum(v for _, v in month["written"]) == 48 * 1000


def test_charts_geometry():
    when = charts.when_label("24h")
    chart = charts.line("CPU", "%", [(0, 10.0), (300, 20.0), (3000, 30.0)], 0, 3600, 300,
                        "24h", str, when, top=100)
    assert not chart.empty and chart.path.count("M") == 2  # gap after 300 s
    assert len(chart.hits) == 3 and chart.yticks[-1][1] == "100"
    bars = charts.bars("Load", "s", [(0, 2.0, "3 pictures")], 0, 7200, 3600, "24h", str, when)
    x, y, w, h, label = bars.bars[0]
    assert h > 0 and w > 0 and "3 pictures" in label
    assert charts.line("x", "", [], 0, 1, 1, "24h", str, when).empty
    assert charts.nice_max(912) == 1000 and charts.nice_max(3.4) == 5
    # bytes: one unit on the whole axis, the middle line with at most 1 decimal
    assert charts.bytes_axis(900 * 1024**2) == (1024**3, "GB", 1)
    assert charts.bytes_axis(2.3 * 1024**3) == (1024**3, "GB", 5)  # not 2.5 (1.25 in the middle)
    assert charts.bytes_axis(300 * 1024**2) == (1024**2, "MB", 500)
    assert charts.bytes_axis(0) == (1024, "KB", 1)
    ticks = charts.bars("W", "GB", [(0, 2.1, "")], 0, 7200, 3600, "24h", str, when, top=5,
                        tick=lambda v: f"{v:g} GB").yticks
    assert [label for _, label in ticks] == ["0 GB", "2.5 GB", "5 GB"]
    assert charts.usage(50, 200)["pct"] == 25 and charts.usage(1, 0) is None


def test_swapped_out_bytes_come_from_vmstat(tmp_path):
    from pishow import system

    vmstat = tmp_path / "vmstat"
    vmstat.write_text("pswpin 10\npswpout 25\npgfault 9\n")
    assert system.swap_written(str(vmstat)) == 25 * 4096
    assert system.swap_written(str(tmp_path / "missing")) == 0
