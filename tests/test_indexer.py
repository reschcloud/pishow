# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
import os

from pishow import config, db
from pishow.indexer import Indexer, preview_path

from .conftest import make_jpeg


def setup(paths, tmp_path):
    photos = tmp_path / "photos"
    make_jpeg(photos / "2020" / "a.jpg", exif={0x9003: "2020:01:02 03:04:05"})
    make_jpeg(photos / "b.jpeg")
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


def test_disabled_source_rows_removed(paths, tmp_path):
    _photos, cfg, idx = setup(paths, tmp_path)
    idx.scan(cfg)
    cfg.sources[0].enabled = False
    idx.scan(cfg)
    assert idx.conn.execute("SELECT COUNT(*) FROM images").fetchone()[0] == 0
