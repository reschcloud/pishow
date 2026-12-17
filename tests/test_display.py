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
    run(app)
    status = (app._publish_status(), app.handle({"cmd": "status"}))[1]
    assert not app.is_on and status["power_pending"] and status["power_ready_in"] > 0
    app.power_switched -= 60  # the dead time is over: the waiting command runs
    app.last_open_try = 0
    run(app, 5)
    assert app.is_on and app.screen.is_open


def test_covered_edges_stay_black_and_the_test_picture_shows_them(app):
    run(app)
    app.cfg.display.edge_left_pct, app.cfg.display.edge_top_pct = 10, 10
    prepared = app._prepare(app.current.image_id, (320, 180))
    assert prepared.picture.size == (320, 180)
    assert prepared.picture.getpixel((5, 90)) == (0, 0, 0)  # left edge
    assert prepared.picture.getpixel((160, 5)) == (0, 0, 0)  # top edge
    assert prepared.picture.getpixel((200, 100)) != (0, 0, 0)
    app.handle({"cmd": "edges", "top": 0, "right": 5, "bottom": 0, "left": 0})
    run(app)
    assert app.edge_preview is not None and app.edge_preview[0] == (0, 5, 0, 0)
    app.handle({"cmd": "reload"})
    run(app)
    assert app.edge_preview is None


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


def test_sleep_only_by_schedule_and_after_grace(app, monkeypatch):
    from datetime import datetime as real_datetime

    import pishow.display.app as display_app
    from pishow import system

    class Night(real_datetime):
        @classmethod
        def now(cls, tz=None):
            return real_datetime(2026, 12, 16, 23, 30)

    slept = []
    monkeypatch.setattr(display_app, "datetime", Night)
    monkeypatch.setattr(system, "time_synchronized", lambda: True)
    monkeypatch.setattr(system, "suspend_available", lambda: True)
    monkeypatch.setattr(system, "suspend_for", lambda s: slept.append(s) or True)
    monkeypatch.setattr(system, "cec", lambda on: True)
    monkeypatch.setattr(system, "fb_blank", lambda blank: True)
    app.cfg.display.schedule_enabled = True
    app._update_power()
    assert not app.is_on and slept == []  # grace time after start
    app.awake_until = 0
    app._update_power()
    assert slept == []  # sleep is off by default
    app.cfg.display.sleep = True
    app._update_power()
    assert slept == [int(7.5 * 3600)]
    app._update_power()
    assert len(slept) == 1  # no second call while the suspend is under way
    # a command keeps it awake; switching the display by hand stops sleeping until the
    # next switching time
    app.awake_until = 0
    app.handle({"cmd": "display", "state": "off"})
    run(app)
    assert len(slept) == 1 and app.manual_on is False


def test_resume_detected(app, monkeypatch):
    import pishow.display.app as display_app

    app.awake_until = 0
    monkeypatch.setattr(display_app, "_suspend_offset", lambda: app.suspend_offset + 3600)
    app._check_resume()
    assert app.awake_until > time.time() + 500


def test_qr_code_and_next_picture_in_the_status(app, monkeypatch):
    monkeypatch.setattr(app, "_urls", lambda: ["http://192.0.2.10:8080/", "http://f.local/"])
    app.cfg.overlay.qr_position = "top-left"
    run(app)
    prepared = app._prepare(app.current.image_id, (320, 180))
    assert prepared.picture.getpixel((7, 6)) == (255, 255, 255)  # white box of the code
    app.cfg.overlay.qr_opacity_pct = 50  # the picture shines through
    prepared = app._prepare(app.current.image_id, (320, 180))
    assert prepared.picture.getpixel((7, 6)) not in ((255, 255, 255), (0, 0, 0))
    assert app.handle({"cmd": "status"})["next_image_id"] not in (None, app.current.image_id)


def test_wlan_setup_screen_replaces_the_slideshow(app, monkeypatch):
    from pishow import wifi
    from pishow.display import render

    ap = {"active": True, "ssid": "pishow-ab12", "password": "abcdefgh1234",
          "address": "10.42.0.1"}
    monkeypatch.setattr(wifi, "ap_state", lambda: ap)
    drawn = []
    real = render.setup_image
    monkeypatch.setattr(render, "setup_image",
                        lambda size, title, steps: drawn.append(steps) or real(size, title, steps))
    run(app)
    assert drawn and drawn[-1][0][0] == "WIFI:T:WPA;S:pishow-ab12;P:abcdefgh1234;;"
    assert drawn[-1][1][0].startswith("http://10.42.0.1")
    shown = app.current
    ap = {"active": False}
    monkeypatch.setattr(wifi, "ap_state", lambda: ap)
    app._timers.pop("setup", None)
    app.step()
    assert shown is None  # no slideshow behind the setup screen
    assert app.setup_ap == {} and app.current is not None


def test_setup_image_portrait_and_landscape():
    from pishow.display.render import setup_image

    steps = [("WIFI:T:WPA;S:x;P:y;;", ["1", "2"]), ("http://10.42.0.1/", ["3"])]
    for size in ((640, 360), (360, 640)):
        assert setup_image(size, "WLAN", steps).size == size


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_ken_burns_moves_the_picture_and_keeps_text_and_qr_in_place(app, monkeypatch, rotation):
    from pishow.display.render import rotate_rect

    monkeypatch.setattr(app, "_urls", lambda: ["http://192.0.2.10:8080/"])
    app.cfg.slideshow.motion = True
    app.cfg.slideshow.fit = "cover"
    app.cfg.overlay.qr_position = "top-left"
    app.cfg.display.rotation = rotation
    run(app)
    size = app._logical_size()
    big = (round(size[0] * 1.15), round(size[1] * 1.15))
    prepared = app._prepare(app.current.image_id, size)
    assert prepared.motion is not None and prepared.picture.size == big
    assert prepared.qr is not None and prepared.area == (0, 0, *size)
    app._frames(prepared)
    app.current = prepared
    app.shown_at = time.monotonic()
    first = app._motion_offset()
    app.shown_at -= app.cfg.slideshow.interval_s + 5  # the end of the way
    last = app._motion_offset()
    assert first != last and last == prepared.motion[1]
    frame = app._visible_frame(copy=True)
    assert frame.get_size() == app.screen.surface.get_size()
    qx, qy = prepared.qr[1]
    corner = rotate_rect((qx + 2, qy + 2, 1, 1), size, rotation)[:2]
    assert frame.get_at(corner)[:3] == (255, 255, 255)  # the QR code stays in its corner
    # the cache keeps pictures larger than the screen for the movement
    assert app._cache_size() == big


def test_motion_off_by_default_and_not_for_pictures_on_a_background(app):
    run(app)
    assert app.moving is None
    app.cfg.slideshow.motion = True
    app.cfg.slideshow.fit = "blur"
    assert app._prepare(app.current.image_id, (320, 180)).motion is None
