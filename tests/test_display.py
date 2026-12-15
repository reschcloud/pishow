# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""The display loop with SDL's dummy video driver (no screen needed)."""

import time

import pytest

from pishow import config, db
from pishow.indexer import Indexer

from .conftest import make_jpeg

pygame = pytest.importorskip("pygame")


@pytest.fixture
def app(paths, tmp_path, monkeypatch):
    monkeypatch.setenv("PISHOW_WINDOWED", "1")
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("PISHOW_WINDOW_SIZE", "320x180")
    monkeypatch.setenv("PISHOW_SOCKET", str(tmp_path / "d.sock"))
    for i in range(4):
        make_jpeg(tmp_path / "p" / f"{i}.jpg", exif={0x9003: f"2020:01:0{i + 1} 10:00:00"})
    (tmp_path / "p" / "bad.jpg").write_bytes(b"\xff\xd8 broken")
    cfg = config.Config(sources=[config.Source(id="p", name="P", path=str(tmp_path / "p"))])
    cfg.display.startup_info_s = 0
    cfg.slideshow.order = "oldest"
    cfg.slideshow.transition = "none"
    config.save(cfg, paths.config_file)
    Indexer(paths, db.open_db(paths.database)).scan(cfg)
    from pishow.display.app import DisplayApp

    a = DisplayApp(paths)
    yield a
    a.screen.close()
    a.executor.shutdown(wait=False, cancel_futures=True)


def run(app, n=3):
    for _ in range(n):
        app.step()
        app._publish_status()


def test_shows_and_navigates(app):
    run(app)
    first = app.current.image_id
    assert app.handle({"cmd": "status"})["image_id"] == first
    app.handle({"cmd": "next"})
    run(app)
    second = app.current.image_id
    assert second != first
    app.handle({"cmd": "previous"})
    run(app)
    assert app.current.image_id == first
    app.handle({"cmd": "pause"})
    run(app)
    app.next_change = time.monotonic() - 1  # due, but paused
    run(app)
    assert app.current.image_id == first and app.paused
    rows = app.conn.execute("SELECT COUNT(*) FROM history").fetchone()[0]
    assert rows >= 3


def test_display_off_and_on(app):
    run(app)
    app.handle({"cmd": "display", "state": "off"})
    run(app)
    assert not app.is_on and not app.screen.is_open
    app.handle({"cmd": "display", "state": "on"})
    app.last_open_try = 0
    run(app, 5)
    assert app.is_on and app.screen.is_open


def test_unknown_command(app):
    assert app.handle({"cmd": "explode"})["ok"] is False


def test_rotation_reload(app, paths):
    run(app)
    cfg = config.load(paths.config_file)
    cfg.display.rotation = 90
    config.save(cfg, paths.config_file)
    app.handle({"cmd": "reload"})
    app.last_open_try = 0
    run(app, 4)
    assert app.screen.is_open and app.frame_plain.get_size() == (320, 180)
