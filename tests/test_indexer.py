# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
import os

from pishow import config, db
from pishow.indexer import Indexer, preview_path

from .conftest import make_jpeg


def setup(paths, tmp_path):
    photos = tmp_path / "photos"
    make_jpeg(photos / "2020" / "a.jpg", exif={0x9003: "2020:01:02 03:04:05"})
    make_jpeg(photos / "b.jpeg", color=(10, 60, 120))
    (photos / "notes.txt").write_text("x")
    (photos / "broken.jpg").write_bytes(b"not a jpeg")
    make_jpeg(photos / ".hidden" / "c.jpg")
    cfg = config.Config(sources=[config.Source(id="local", name="L", path=str(photos))])
    return photos, cfg, Indexer(paths, db.open_db(paths.database))


def test_scan_adds_updates_removes(paths, tmp_path):
    photos, cfg, idx = setup(paths, tmp_path)
    r = idx.scan(cfg)
    assert (r.added, r.broken) == (2, 1)
    rows = {row["relpath"]: row for row in idx.conn.execute("SELECT * FROM images")}
    assert rows["2020/a.jpg"]["taken_at"] == "2020-01-02T03:04:05"
    assert rows["broken.jpg"]["status"] == "broken"
    assert preview_path(paths, rows["b.jpeg"]["id"], "t").exists()

    r = idx.scan(cfg)
    assert (r.added, r.updated, r.removed) == (0, 0, 0)

    os.remove(photos / "b.jpeg")
    make_jpeg(photos / "2020" / "a.jpg", (80, 80))
    r = idx.scan(cfg)
    assert (r.updated, r.removed) == (1, 1)


def test_missing_folder_keeps_rows(paths, tmp_path):
    photos, cfg, idx = setup(paths, tmp_path)
    idx.scan(cfg)
    photos.rename(tmp_path / "unmounted")
    idx.scan(cfg)
    assert idx.conn.execute("SELECT COUNT(*) FROM images").fetchone()[0] == 3


def test_a_config_that_does_not_parse_deletes_no_rows(paths, tmp_path):
    photos, cfg, idx = setup(paths, tmp_path)
    idx.scan(cfg)
    paths.config_file.write_text("[slideshow\n")  # what config.load reads as defaults
    idx.scan(config.load(paths.config_file))
    assert idx.conn.execute("SELECT COUNT(*) FROM images").fetchone()[0] == 3


def test_unchanged_scan_writes_nothing(paths, tmp_path):
    """ADR 0069: a scan of an unchanged folder does not touch the database (it marked
    every row before, which rewrote the table every 15 min)."""
    photos, cfg, idx = setup(paths, tmp_path)
    idx.scan(cfg)
    statements = []
    idx.conn.set_trace_callback(statements.append)
    idx.scan(cfg)
    writes = [sql for sql in statements if sql.lstrip().upper().startswith(
        ("UPDATE", "INSERT", "DELETE", "BEGIN"))]
    assert writes == [] and not any("WHERE path =" in sql for sql in statements)
    # a removed file still leaves the frame
    victim = photos / "b.jpeg"
    count = idx.conn.execute("SELECT COUNT(*) FROM images").fetchone()[0]
    victim.unlink()
    assert idx.scan(cfg).removed == 1
    assert idx.conn.execute("SELECT COUNT(*) FROM images").fetchone()[0] == count - 1


def test_switched_off_source_keeps_its_rows_until_it_is_deleted(paths, tmp_path):
    _photos, cfg, idx = setup(paths, tmp_path)
    idx.scan(cfg)
    count = idx.conn.execute("SELECT COUNT(*) FROM images").fetchone()[0]
    cfg.sources[0].enabled = False  # out of the slideshow: favorites stay (ADR 0032)
    idx.scan(cfg)
    assert idx.conn.execute("SELECT COUNT(*) FROM images").fetchone()[0] == count > 0
    cfg.sources = []
    idx.scan(cfg)
    assert idx.conn.execute("SELECT COUNT(*) FROM images").fetchone()[0] == 0


def test_candidates_follow_the_minimum_rating_per_source(paths, tmp_path):
    from pishow.playlist import load_candidates

    _, cfg, idx = setup(paths, tmp_path)
    idx.scan(cfg)
    conn = idx.conn
    ids = [r["id"] for r in conn.execute("SELECT id FROM images WHERE status = 'ok' ORDER BY id")]
    conn.execute("UPDATE images SET rating = 4 WHERE id = ?", (ids[0],))
    assert len(load_candidates(conn, {"local": 0})) == 2
    assert [c.id for c in load_candidates(conn, {"local": 3})] == [ids[0]]
    assert load_candidates(conn, {"local": 5}) == []
    assert len(load_candidates(conn, ["local"])) == 2


def test_older_metadata_is_read_again_and_previews_stay(paths, tmp_path):
    _, cfg, idx = setup(paths, tmp_path)
    idx.scan(cfg)
    row = idx.conn.execute("SELECT id FROM images WHERE relpath = 'b.jpeg'").fetchone()
    thumb = preview_path(paths, row["id"], "t")
    assert thumb.exists()
    idx.conn.execute("UPDATE images SET meta_rev = 0, camera = 'stale'")
    r = idx.scan(cfg)
    assert r.updated == 2 and thumb.exists()
    assert idx.conn.execute("SELECT COUNT(*) FROM images WHERE camera = 'stale'").fetchone()[0] == 0


def test_a_folder_that_cannot_be_read_keeps_its_rows(paths, tmp_path):
    """An I/O error in one subfolder (USB disk, network mount) is not a removal."""
    import pytest

    if os.geteuid() == 0:
        pytest.skip("root reads every folder")
    photos, cfg, idx = setup(paths, tmp_path)
    idx.scan(cfg)
    (photos / "2020").chmod(0)
    try:
        r = idx.scan(cfg)
    finally:
        (photos / "2020").chmod(0o755)
    assert r.removed == 0
    assert idx.conn.execute("SELECT COUNT(*) FROM images").fetchone()[0] == 3
