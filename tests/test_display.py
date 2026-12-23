# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""The display loop with SDL's dummy video driver (no screen needed)."""

import threading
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
        make_jpeg(tmp_path / "p" / f"{i}.jpg", color=(100 + 30 * i, 80, 120),
                  exif={0x9003: f"2020:01:0{i + 1} 10:00:00"})
    (tmp_path / "p" / "bad.jpg").write_bytes(b"\xff\xd8 broken")
    cfg = config.Config(sources=[config.Source(id="p", name="P", path=str(tmp_path / "p"))])
    monkeypatch.setattr(config, "STARTUP_INFO_S", 0)  # the pictures at once
    monkeypatch.setattr(config, "FADE_S", 0)  # no cross-fade: the tests run faster
    config.save(cfg, paths.config_file)
    Indexer(paths, db.open_db(paths.database)).scan(cfg)
    from pishow.display.app import DisplayApp

    a = DisplayApp(paths)
    a.playlist.set_order("oldest")  # the slideshow shuffles; the tests need a fixed order
    yield a
    a.screen.close()
    a.executor.shutdown(wait=False, cancel_futures=True)
    a.urgent.shutdown(wait=False, cancel_futures=True)
    a.snapshots.shutdown(wait=False, cancel_futures=True)


def run(app, n=3, settle=True):
    for _ in range(n):
        app.step()
        app._publish_status()
    end = time.monotonic() + 5
    while settle and app._nav is not None and time.monotonic() < end:
        time.sleep(0.01)  # a move does not block the loop (ADR 0055): let it finish
        app.step()
        app._publish_status()


def wait_for(app, condition, timeout=2.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        app.step()
        app._publish_status()
        if condition():
            return True
        time.sleep(0.01)
    return False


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


def test_no_source_in_the_slideshow_says_what_to_do_with_a_qr_code(app, monkeypatch):
    from pishow.display import render

    drawn = []
    real = render.setup_image
    monkeypatch.setattr(render, "setup_image",
                        lambda size, title, steps, footer=None: drawn.append(
                            (title, steps, footer)) or real(size, title, steps, footer))
    run(app)
    app.cfg.sources[0].enabled = False
    app._draw_info(empty=True)
    title, steps, footer = drawn[-1]
    assert title == "No picture source in the slideshow"
    assert footer == ["Forgotten admin password: on the Pi, enter sudo pishow passwd."]
    assert steps[0][0].endswith("/settings/slideshow")  # the QR code opens the settings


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
    import pishow.display.app as display_app

    monkeypatch.setattr(app, "_urls", lambda: ["http://192.0.2.10:8080/", "http://f.local/"])
    monkeypatch.setattr(display_app.system, "ip_addresses", lambda: ["192.0.2.10"])
    monkeypatch.setenv("PISHOW_PORT", "8080")
    monkeypatch.setenv("PISHOW_HTTPS_PORT", "8443")
    app._web_url_at = -1e9
    assert app._web_url() == "http://192.0.2.10:8080/"  # HTTP for guests (ADR 0053)
    ov = app.cfg.overlay
    ov.corner = "qr"  # always bottom right (ADR 0056)
    ov.corner_margin_pct = 3  # of the shorter side: 5 px from both edges (ADR 0075)
    run(app)
    prepared = app._prepare(app.current.image_id, (320, 180))
    assert prepared.picture.getpixel((312, 173)) == (255, 255, 255)  # white box of the code
    row = {"gps_lat": None, "gps_lon": None}
    tile, where, keep = app._corner(ov, (320, 180), row)
    assert tile.height > tile.width  # "Live-Info" above the code, in the same tile
    assert where[0] + tile.width == 320 - 5 and keep > tile.width
    ov.qr_text = "https://example.org/"
    tile, _, _ = app._corner(ov, (320, 180), row)
    assert tile.height == tile.width  # another text: no label
    ov.corner_opacity_pct = 50  # the picture shines through
    prepared = app._prepare(app.current.image_id, (320, 180))
    assert prepared.picture.getpixel((312, 173)) not in ((255, 255, 255), (0, 0, 0))
    # the map: only for a picture with a GPS position on land
    ov.corner, ov.corner_opacity_pct = "map", 100
    assert app._corner(ov, (320, 180), row) is None
    assert app._corner(ov, (320, 180), {"gps_lat": 45.0, "gps_lon": -30.0}) is None  # sea
    tile, where, _ = app._corner(ov, (320, 180), {"gps_lat": 48.2, "gps_lon": 16.37,
                                                  "geo_country": "AT"})
    assert max(tile.size) == round(180 * ov.corner_size_pct / 100)
    assert where[0] + tile.width == 320 - 5 and where[1] + tile.height == 180 - 5
    ov.corner = "off"
    prepared = app._prepare(app.current.image_id, (320, 180))
    assert prepared.picture.getpixel((312, 173)) != (255, 255, 255)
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
                        lambda size, title, steps, footer=None: drawn.append(steps) or real(
                            size, title, steps, footer))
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
        assert setup_image(size, "WLAN", steps, ["sudo pishow passwd"]).size == size


def test_status_waits_for_a_change_of_the_live_state(app):
    import threading

    run(app)
    seq = app.handle({"cmd": "status"})["seq"]
    # another seq: the answer comes at once
    started = time.monotonic()
    assert app.handle({"cmd": "status", "wait": seq - 1, "wait_s": 5})["seq"] == seq
    assert time.monotonic() - started < 1
    # nothing changes: the request ends after wait_s with the same seq
    app._publish_status()
    started = time.monotonic()
    assert app.handle({"cmd": "status", "wait": seq, "wait_s": 0.3})["seq"] == seq
    assert 0.25 < time.monotonic() - started < 2
    # a new picture wakes the waiting request
    answers = []
    waiter = threading.Thread(target=lambda: answers.append(
        app.handle({"cmd": "status", "wait": seq, "wait_s": 10})))
    waiter.start()
    time.sleep(0.1)
    app.handle({"cmd": "next"})
    run(app, 2)
    waiter.join(5)
    assert answers and answers[0]["seq"] > seq
    assert answers[0]["image_id"] == app.current.image_id


def test_picture_address_caption_says_how_long_ago_it_was_fetched(app):
    import time as time_mod

    run(app)
    image_id = app.current.image_id
    assert app._fetched_text(image_id) == ""  # never fetched
    app.cfg.system.language = "de"
    app.conn.execute("UPDATE images SET cached_at = ? WHERE id = ?", (time_mod.time(), image_id))
    assert app._fetched_text(image_id) == "gerade eben"
    app.conn.execute("UPDATE images SET cached_at = ? WHERE id = ?",
                     (time_mod.time() - 5 * 60 - 30, image_id))
    assert app._fetched_text(image_id) == "vor 5 Min."
    app.conn.execute("UPDATE images SET cached_at = ? WHERE id = ?",
                     (time_mod.time() - 3 * 86400, image_id))
    assert app._fetched_text(image_id) == "vor 3 Tagen"


def test_webcam_pictures_are_whole_and_name_their_directory(app, monkeypatch):
    """ADR 0081: the caption names the camera, its place and the directory; the picture
    is not cut, also when the slideshow fills the screen."""
    from pishow import cache
    from pishow.sources import webcams

    src = config.Source(id="cams", name="Cams", type="webcams", directory="vegvesen",
                        enabled=False)
    app.cfg.sources.append(src)
    app.cfg.slideshow.fit = "cover"
    cache.apply_webcams(app.conn, app.paths, src,
                        [webcams.Camera("1429020_1", "Flåm", "E16 · → Aurland", 60.9, 7.1)])
    row = app.conn.execute("SELECT * FROM images WHERE source_id = 'cams'").fetchone()
    seen = {}
    monkeypatch.setattr("pishow.display.app.overlay_box",
                        lambda lines, *a, **k: seen.setdefault("lines", lines))
    app._caption(row, (320, 180), 0)
    assert seen["lines"][:2] == ["Flåm", "E16 · → Aurland"]
    assert seen["lines"][2].startswith("Statens vegvesen, NLOD")
    picture = app.paths.data_dir / "cam.jpg"
    make_jpeg(picture, (320, 240), color=(10, 200, 10))
    composed = {}
    monkeypatch.setattr("pishow.display.app.imaging.compose",
                        lambda img, size, fit: composed.setdefault("fit", fit))
    app._decode(row, picture, (320, 180))
    assert composed["fit"] == "blur"
    # the spotlight shows the directory although it is off in the slideshow
    assert app._webcam_count() == 1
    monkeypatch.setattr(webcams, "picture_url", lambda *a: (_ for _ in ()).throw(
        webcams.WebcamError("unknown camera")))  # no network in the tests
    app.handle({"cmd": "adhoc", "mode": "webcams", "seconds": 600})
    assert wait_for(app, lambda: app.conn.execute(
        "SELECT COUNT(*) FROM adhoc_sessions WHERE mode = 'webcams'").fetchone()[0] == 1)
    app.playlist.set_adhoc("webcams")
    assert [c.source_id for c in app._candidates()] == ["cams"]
    app.playlist.set_adhoc(None)
    assert "cams" not in {c.source_id for c in app._candidates()}


def test_adhoc_session_records_history_and_ends_when_pictures_run_out(app):
    run(app)
    favs = [r["id"] for r in app.conn.execute(
        "SELECT id FROM images WHERE status = 'ok' ORDER BY id LIMIT 2")]
    app.conn.execute("UPDATE images SET favorite = 1 WHERE id IN (?, ?)", favs)
    app.playlist.refresh()
    app.handle({"cmd": "adhoc", "mode": "favorites", "seconds": 3600})
    assert wait_for(app, lambda: app.shown_adhoc and app.current.image_id in favs)
    first = app.current.image_id
    assert first in favs and app.adhoc_mode == "favorites" and app.shown_adhoc
    assert app._publish_status() is None
    assert app.handle({"cmd": "status"})["adhoc_minutes"] == 60
    assert app.adhoc_total_s == 3600
    session = app.conn.execute(
        "SELECT * FROM adhoc_sessions ORDER BY id DESC LIMIT 1").fetchone()
    assert session["mode"] == "favorites" and session["ended_at"] is None
    row = app.conn.execute(
        "SELECT adhoc_session FROM history ORDER BY id DESC LIMIT 1").fetchone()
    assert row["adhoc_session"] == session["id"]
    # the next turn shows the second favorite; it is the last one, so the session ends
    # at once while its picture stays on the screen and the normal next is loaded
    app.next_change = time.monotonic() - 1
    assert wait_for(app, lambda: app.current.image_id != first)
    second = app.current.image_id
    assert second in favs and second != first
    assert app.adhoc_mode is None and app.shown_adhoc
    ended = app.conn.execute(
        "SELECT * FROM adhoc_sessions WHERE id = ?", (session["id"],)).fetchone()
    assert ended["ended_at"] and ended["end_reason"] == "exhausted"
    row = app.conn.execute(
        "SELECT adhoc_session FROM history ORDER BY id DESC LIMIT 1").fetchone()
    assert row["adhoc_session"] == session["id"]
    # the next turn shows a picture of the normal order without the ad-hoc mark
    app.next_change = time.monotonic() - 1
    assert wait_for(app, lambda: not app.shown_adhoc)
    assert app.adhoc_mode is None and not app.shown_adhoc and app.current is not None
    row = app.conn.execute(
        "SELECT adhoc_session FROM history ORDER BY id DESC LIMIT 1").fetchone()
    assert row["adhoc_session"] is None
    events = [r["kind"] for r in app.conn.execute("SELECT kind FROM events ORDER BY id")]
    assert events.count("mode_started") == 1 and events.count("mode_ended") == 1
    # ending a mode that is already over is not an error and adds no event
    app.handle({"cmd": "adhoc", "mode": ""})
    run(app)
    assert app.conn.execute(
        "SELECT COUNT(*) FROM events WHERE kind = 'mode_ended'").fetchone()[0] == 1
    # a mode ended by hand is noted as such
    app.handle({"cmd": "adhoc", "mode": "oldest", "seconds": 600})
    assert wait_for(app, lambda: app.shown_adhoc)
    assert app.adhoc_mode == "oldest"
    app.handle({"cmd": "adhoc", "mode": ""})
    run(app)
    assert app.adhoc_mode is None
    last = app.conn.execute(
        "SELECT * FROM adhoc_sessions ORDER BY id DESC LIMIT 1").fetchone()
    assert last["ended_at"] and last["end_reason"] == "stopped"


def test_adhoc_badge_is_fixed_in_the_top_left_corner(app):
    from PIL import Image

    from pishow.display.render import adhoc_badge

    img = Image.new("RGB", (320, 180), (10, 20, 30))
    stamped = adhoc_badge(img)
    assert stamped.size == img.size
    assert stamped.getpixel((0, 0)) == (10, 20, 30)
    assert stamped.getpixel((20, 20)) != (10, 20, 30)
    run(app)
    app.shown_adhoc = False
    app._frames(app.current)
    plain = app.frame_plain.copy()
    app.shown_adhoc = True
    app._frames(app.current)
    stamped_frame = app.frame_plain.copy()
    assert plain.get_at((20, 20)) != stamped_frame.get_at((20, 20))


def test_adhoc_mode_with_no_pictures_ends_without_blocking_the_slideshow(app):
    run(app)
    shown = app.current.image_id
    rows = app.conn.execute("SELECT COUNT(*) FROM history").fetchone()[0]
    app.handle({"cmd": "adhoc", "mode": "favorites", "seconds": 3600})
    run(app, 2)
    assert app.adhoc_mode is None and app.shown_adhoc is False
    assert app.current.image_id == shown  # the current picture stays until its turn ends
    assert app.conn.execute("SELECT COUNT(*) FROM history").fetchone()[0] == rows
    ended = app.conn.execute(
        "SELECT * FROM adhoc_sessions ORDER BY id DESC LIMIT 1").fetchone()
    assert ended["mode"] == "favorites" and ended["ended_at"]
    assert ended["end_reason"] == "exhausted"


def test_adhoc_mode_can_be_stopped_while_its_first_picture_loads(app, monkeypatch):
    import threading

    run(app)
    favs = [r["id"] for r in app.conn.execute(
        "SELECT id FROM images WHERE status = 'ok' ORDER BY id LIMIT 2")]
    app.conn.execute("UPDATE images SET favorite = 1 WHERE id IN (?, ?)", favs)
    app.playlist.refresh()
    gate = threading.Event()
    real = app._prepare

    def slow(image_id, size):
        gate.wait(2)
        return real(image_id, size)

    monkeypatch.setattr(app, "_prepare", slow)
    shown = app.current.image_id
    app.handle({"cmd": "adhoc", "mode": "favorites", "seconds": 3600})
    run(app, 1)
    assert app.adhoc_mode == "favorites" and app.current.image_id == shown
    assert app._pending_adhoc in favs
    app.handle({"cmd": "adhoc", "mode": ""})
    run(app, 1)
    assert app.adhoc_mode is None and app._pending_adhoc is None
    assert app.current.image_id == shown
    ended = app.conn.execute(
        "SELECT * FROM adhoc_sessions ORDER BY id DESC LIMIT 1").fetchone()
    assert ended["ended_at"] and ended["end_reason"] == "stopped"
    gate.set()


def test_adhoc_first_picture_follows_a_changed_plan(app, monkeypatch):
    """Dropping the prefetch while the first picture loads must not freeze the slideshow,
    and the picture on screen is the one the history records."""
    import threading

    run(app)
    favs = [r["id"] for r in app.conn.execute(
        "SELECT id FROM images WHERE status = 'ok' ORDER BY id LIMIT 3")]
    app.conn.execute("UPDATE images SET favorite = 1 WHERE id IN (?, ?, ?)", favs)
    app.playlist.refresh()
    gate = threading.Event()
    real = app._prepare

    def slow(image_id, size):
        gate.wait(2)
        return real(image_id, size)

    monkeypatch.setattr(app, "_prepare", slow)
    app.handle({"cmd": "adhoc", "mode": "favorites", "seconds": 3600})
    run(app, 1)
    first = app._pending_adhoc
    assert first in favs
    # settings saved meanwhile: the prefetch is dropped and the plan picks another picture
    app._drop_prefetch()
    app.playlist._discard_planned()
    app.playlist._planned = [next(i for i in favs if i != first)]
    gate.set()
    assert wait_for(app, lambda: app.shown_adhoc)
    assert app.current.image_id == app.playlist.current
    assert app._pending_adhoc is None


def test_adhoc_first_picture_gives_up_after_the_timeout(app, monkeypatch):
    import threading

    run(app)
    fav = app.conn.execute("SELECT id FROM images WHERE status = 'ok' LIMIT 1").fetchone()[0]
    app.conn.execute("UPDATE images SET favorite = 1 WHERE id = ?", (fav,))
    app.playlist.refresh()
    gate = threading.Event()
    real = app._prepare

    def slow(image_id, size):
        gate.wait(2)
        return real(image_id, size)

    monkeypatch.setattr(app, "_prepare", slow)
    shown = app.current.image_id
    app.handle({"cmd": "adhoc", "mode": "favorites", "seconds": 3600})
    run(app, 1)
    assert app._pending_adhoc == fav
    app._pending_until = time.monotonic() - 1
    run(app, 1)
    assert app._pending_adhoc is None and app.current.image_id == shown
    assert app.next_change > time.monotonic()  # tried again at the next turn
    gate.set()


def test_screen_updates_while_the_first_adhoc_picture_loads(app, monkeypatch):
    import threading

    run(app)
    fav = app.conn.execute("SELECT id FROM images WHERE status = 'ok' LIMIT 1").fetchone()[0]
    app.conn.execute("UPDATE images SET favorite = 1 WHERE id = ?", (fav,))
    app.playlist.refresh()
    gate = threading.Event()
    real = app._prepare

    def slow(image_id, size):
        gate.wait(2)
        return real(image_id, size)

    monkeypatch.setattr(app, "_prepare", slow)
    app.handle({"cmd": "adhoc", "mode": "favorites", "seconds": 3600})
    run(app, 1)
    assert app._pending_adhoc == fav
    app.overlay_visible = True
    app.overlay_until = time.monotonic() - 1
    app.needs_redraw = True
    run(app, 1)
    assert app._pending_adhoc == fav
    assert not app.overlay_visible and not app.needs_redraw
    gate.set()


def test_previous_does_not_wait_for_the_download_of_the_next_picture(app, monkeypatch):
    import threading

    run(app)
    app.next_change = time.monotonic() - 1
    run(app)
    first_two = list(app.playlist.history)
    assert len(first_two) >= 2
    gate = threading.Event()
    real = app._prepare
    upcoming = app.playlist.peek_ahead(1)[0]

    def slow(image_id, size):
        if image_id == upcoming:
            gate.wait(5)  # the next picture hangs in its download
        return real(image_id, size)

    monkeypatch.setattr(app, "_prepare", slow)
    app._drop_prefetch()
    app._prefetch_next()  # the prepare thread is now busy with the hanging download
    before = app.playlist.history[app.playlist.cursor - 1]
    started = time.monotonic()
    app.handle({"cmd": "previous"})
    assert wait_for(app, lambda: app.current.image_id == before, timeout=2)
    assert time.monotonic() - started < 2
    gate.set()


def test_a_slow_move_does_not_block_the_loop_and_a_newer_move_replaces_it(app, monkeypatch):
    import threading

    run(app)
    app.next_change = time.monotonic() - 1
    run(app)
    shown = app.current.image_id
    gate = threading.Event()
    real = app._prepare

    def slow(image_id, size):
        gate.wait(5)
        return real(image_id, size)

    monkeypatch.setattr(app, "_prepare", slow)
    app._drop_prefetch()
    started = time.monotonic()
    app.handle({"cmd": "next"})
    run(app, 1, settle=False)
    assert time.monotonic() - started < 2  # the loop goes on while the picture loads
    assert app._nav is not None and app.current.image_id == shown
    monkeypatch.setattr(app, "_prepare", real)
    app.handle({"cmd": "previous"})  # the newer move wins
    assert wait_for(app, lambda: app._nav is None)
    assert app.current.image_id == app.playlist.current
    gate.set()


def test_a_slow_download_skips_the_picture_but_keeps_its_source(app, monkeypatch):
    """ADR 0058: a picture whose transfer takes too long is skipped; it is not broken, and
    the other pictures of its source still come."""
    from pishow import cache

    run(app)
    shown = app.current.image_id
    target = next(i for i in app.playlist._cands if i != shown)
    real = cache.fetch

    def fetch(conn, paths, cfg, row, **kw):
        if row["id"] == target:
            raise cache.FetchError("12 KiB in 180 s", slow=True)
        return real(conn, paths, cfg, row, **kw)

    monkeypatch.setattr(cache, "fetch", fetch)
    app._drop_prefetch()
    app.handle({"cmd": "show", "id": target})
    assert wait_for(app, lambda: target not in app.playlist._cands and app._nav is None)
    assert app.current.image_id != target
    assert not app.health.active()
    status = app.conn.execute("SELECT status FROM images WHERE id = ?", (target,)).fetchone()
    assert status[0] == "ok"


def test_previous_while_the_next_picture_loads_keeps_the_current_one_a_full_turn(app, monkeypatch):
    import threading

    run(app)
    shown = app.current.image_id
    gate = threading.Event()
    real = app._prepare

    def slow(image_id, size):
        gate.wait(5)
        return real(image_id, size)

    monkeypatch.setattr(app, "_prepare", slow)
    app._drop_prefetch()
    app.next_change = time.monotonic() - 1  # the next picture is due and starts loading
    run(app, 1, settle=False)
    loading = app._nav[0]
    assert app.current.image_id == shown
    app.handle({"cmd": "previous"})
    run(app, 1, settle=False)
    assert app._nav is None and app.current.image_id == shown
    assert app.next_change > time.monotonic() + app.cfg.slideshow.interval_s - 2
    assert loading in app.prefetched  # not loaded twice when it comes
    gate.set()


def test_the_info_card_shows_top_right_while_its_time_is_on(app, paths):
    """ADR 0059: the display draws the text the server wrote for the card that is on."""
    from pishow import infocards

    run(app)
    cfg = config.load(paths.config_file)
    cfg.cards = [config.Card(id="w", name="W", text="x", schedule="mon-sun 00:00-24:00")]
    config.save(cfg, paths.config_file)
    infocards.write(paths.data_dir, "w", "# Wetter\n**21 °C**")
    app.handle({"cmd": "reload"})
    run(app)
    assert app.card_image is not None
    box, (x, y) = app.card_image
    assert x + box.width < 320 and y < 30  # top right, inside the margins
    inside = (x + box.width // 2, y + 3)
    on_screen = app.screen.surface.get_at(inside)
    under = app.frame_plain.get_at(inside)
    assert sum(on_screen[:3]) < sum(under[:3])  # the dark box is over the picture
    infocards.write(paths.data_dir, None, "")  # no card any more
    app._check_card()
    run(app)
    assert app.card_image is None
    assert app.screen.surface.get_at(inside)[:3] == under[:3]
    cfg.display.rotation = 90
    config.save(cfg, paths.config_file)
    infocards.write(paths.data_dir, "w", "- turned")
    app.handle({"cmd": "reload"})
    run(app)
    assert app.card_image is not None


def test_the_live_view_gets_a_copy_of_the_screen_with_the_overlays(app, paths):
    """ADR 0061: after each picture the display writes a small copy of the screen."""
    from PIL import Image

    from pishow import screenshot

    app.cfg.overlay.enabled = True
    run(app)
    shown = app.current.image_id
    assert app.current.overlay is not None
    app.snapshots.submit(lambda: None).result(timeout=5)  # the copy is written
    path = screenshot.path_for(paths.data_dir, shown)
    assert path is not None and screenshot.path_for(paths.data_dir, shown + 1000) is None
    with Image.open(path) as img:
        assert img.size == (320, 180)
    # covered edges: the live view shows only what can be seen on the screen
    app.cfg.display.edge_left_pct = app.cfg.display.edge_right_pct = 10
    app._snapshot()
    app.snapshots.submit(lambda: None).result(timeout=5)
    with Image.open(path) as img:
        assert img.size == (256, 180)


def test_one_failed_load_does_not_take_a_source_offline():
    """ADR 0060: the second failure in a row within 10 minutes does; a success resets."""
    from pishow.display.app import SourceHealth

    health = SourceHealth()
    assert not health.failed("nc", "timeout") and not health.is_offline("nc")
    health.worked("nc")
    assert not health.failed("nc", "timeout")
    assert health.failed("nc", "timeout again") and health.is_offline("nc")
    details = health.details()
    assert details[0]["id"] == "nc" and details[0]["error"] == "timeout again"
    assert details[0]["since"]
    health.worked("nc")
    assert not health.is_offline("nc") and health.active() == {}


def test_an_unplugged_folder_does_not_empty_the_slideshow(app, tmp_path):
    """A local source whose folder is gone keeps its pictures in the plan: when the disk
    is back the slideshow goes on (the rows were kept, so no scan refills the plan)."""
    run(app)
    planned = len(app.playlist._cands)
    folder = tmp_path / "p"
    folder.rename(tmp_path / "unplugged")
    for _ in range(5):
        app.next_change = time.monotonic() - 1
        app.retry_at = 0
        run(app)
    assert len(app.playlist._cands) == planned
    assert app.retry_at > time.monotonic()  # no new turn at once after a failed one
    (tmp_path / "unplugged").rename(folder)
    first = app.current.image_id
    app.next_change = app.retry_at = 0
    run(app)
    assert app.current.image_id != first


def test_a_settings_save_does_not_wait_for_a_download(app):
    """The prepare thread may load a picture for minutes; a reload lays out the shown
    picture again in the background, and the loop goes on."""
    run(app)
    first = app.current.image_id
    gate = threading.Event()
    app.executor.submit(gate.wait, 10)  # a long download in the prepare thread
    began = time.monotonic()
    app.handle({"cmd": "reload"})
    assert time.monotonic() - began < 2
    assert wait_for(app, lambda: app._rerender is None)
    assert app.current.image_id == first
    gate.set()


def finger(kind, x, y=0.5):
    pygame.event.post(pygame.event.Event(kind, touch_id=1, finger_id=0, x=x, y=y, dx=0, dy=0,
                                         window=None))


def tap(x, y=0.5):
    finger(pygame.FINGERDOWN, x, y)
    finger(pygame.FINGERUP, x, y)


def test_a_tap_changes_the_picture_and_fast_taps_change_only_one(app):
    run(app)
    first = app.current.image_id
    for _ in range(3):
        tap(0.9)
    run(app)
    second = app.current.image_id
    assert second != first and app.playlist.history[app.playlist.cursor - 1] == first
    tap(0.1)
    run(app)
    assert app.current.image_id == first
    app.cfg.display.touch_reverse = True
    tap(0.1)
    run(app)
    assert app.current.image_id == second
    app.cfg.display.touch_reverse = False
    app.cfg.display.rotation = 180
    tap(0.9)  # the left half for somebody in front of the turned picture
    run(app)
    assert app.current.image_id == first


def test_a_touch_shows_an_arrow_at_once_and_waits_for_its_picture(app, monkeypatch):
    run(app)
    first = app.current.image_id
    release = threading.Event()
    real = app._prepare

    def slow(image_id, size):
        release.wait(5)
        return real(image_id, size)

    monkeypatch.setattr(app, "_prepare", slow)
    app._drop_prefetch()
    before = app.screen.surface.get_at((300, 90))[:3]
    tap(0.9)
    run(app, 1, settle=False)
    cursor = app.playlist.cursor
    assert app.current.image_id == first and app._touch_hint is not None
    assert app.screen.surface.get_at((300, 90))[:3] != before
    tap(0.9)
    tap(0.1)
    run(app, 2, settle=False)
    assert app.playlist.cursor == cursor  # the dead time
    release.set()
    assert wait_for(app, lambda: app.current.image_id != first and app._touch_at is None)
    assert app._touch_hint is None
    cursor = app.playlist.cursor
    run(app)
    assert app.playlist.cursor == cursor  # the touches of the dead time are not made up


def test_the_arrow_goes_away_when_there_is_no_older_picture(app):
    run(app)
    first = app.current.image_id
    tap(0.1)
    run(app, 1)
    assert app.current.image_id == first and app._touch_hint is not None
    assert wait_for(app, lambda: app._touch_hint is None and app._touch_at is None)


def test_a_touch_ends_the_cross_fade_and_gets_a_short_one(app, monkeypatch):
    run(app)
    monkeypatch.setattr(config, "FADE_S", 4)
    durations = []
    real = app._fade

    def fade(old, new, duration):
        durations.append(duration)
        if len(durations) == 1:
            tap(0.9)
        real(old, new, duration)

    monkeypatch.setattr(app, "_fade", fade)
    start = time.monotonic()
    app.handle({"cmd": "next"})
    assert wait_for(app, lambda: len(durations) == 2 and app._touch_at is None, 3.5)
    assert durations == [4, 0.5] and time.monotonic() - start < 3.5
