# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
import json
import re
import time
from dataclasses import replace
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from pishow import config, uploads
from pishow.credentials import CredentialStore, hash_password
from pishow.server.app import create_app

from .conftest import make_jpeg

ORIGIN = {"origin": "http://testserver"}


@pytest.fixture
def client(paths, tmp_path, monkeypatch):
    monkeypatch.setenv("PISHOW_UPDATE_CHECK", "false")
    photos = tmp_path / "photos"
    make_jpeg(photos / "a.jpg", exif={0x9003: "2022:08:01 12:00:00"})
    cfg = config.Config(sources=[config.Source(id="local", name="Fotos", path=str(photos))])
    config.save(uploads.with_source(cfg, paths), paths.config_file)  # as at the first start
    store = CredentialStore(paths.credentials_file)
    store.ensure()
    store.update(admin_password=hash_password("secret123"))
    app = create_app(paths)
    app.state.core.indexer.scan(app.state.core.config())
    with TestClient(app) as c:
        yield c


def login(client):
    r = client.post("/login", data={"password": "secret123"}, headers=ORIGIN,
                    follow_redirects=False)
    assert r.status_code == 303


def token(paths):
    return CredentialStore(paths.credentials_file).load().api_token


def test_public_control_by_default(client):
    assert client.get("/").status_code == 200
    assert client.get("/api/v1/status").json()["display"] == {"ok": False}
    # display not running: control answers 503 but is allowed
    assert client.post("/api/v1/slideshow/next", headers=ORIGIN).status_code == 503
    assert client.get("/api/v1/config").status_code == 401
    assert client.get("/settings", follow_redirects=False).status_code == 303


def test_token_gives_admin(client, paths):
    headers = {"Authorization": f"Bearer {token(paths)}"}
    assert client.get("/api/v1/config", headers=headers).status_code == 200
    assert client.get("/api/v1/config", headers={"Authorization": "Bearer x"}).status_code == 401
    r = client.put("/api/v1/config", headers=headers, json={"slideshow": {"interval_s": 2}})
    assert r.status_code == 422 and r.json()["field"] == "slideshow.interval_s"
    r = client.put("/api/v1/config", headers=headers, json={"slideshow": {"interval_s": 60}})
    assert r.status_code == 200 and r.json()["slideshow"]["interval_s"] == 60
    assert config.load(paths.config_file).slideshow.interval_s == 60


def test_cross_site_post_refused(client):
    r = client.post("/api/v1/slideshow/next", headers={"origin": "http://evil.example"})
    assert r.status_code == 403


def test_public_off(client, paths):
    login(client)
    r = client.post("/settings/system", data={"form": "access", "public": "off",
                                               "recent_count": "10", "max_library_gb": "0"},
                    headers=ORIGIN)
    assert r.status_code == 200
    client.post("/logout", headers=ORIGIN)
    assert client.get("/api/v1/status").status_code == 401
    assert client.get("/", follow_redirects=False).status_code == 303


def test_login_wrong_password(client):
    r = client.post("/login", data={"password": "nope"}, headers=ORIGIN)
    assert r.status_code == 401


def test_login_rejects_files_and_overlong_forms(client):
    assert client.post("/login", headers=ORIGIN, files={"password": ("file", b"x")}
                       ).status_code == 415
    assert client.post("/login", headers=ORIGIN, data={"password": "x" * 9000}
                       ).status_code == 413


def test_password_change_invalidates_other_sessions(client):
    login(client)
    old = TestClient(client.app, cookies={"pishow_session": client.cookies["pishow_session"]})
    assert old.get("/api/v1/config").status_code == 200
    changed = client.post("/settings/system", headers=ORIGIN, follow_redirects=False, data={
        "form": "password", "current": "secret123", "password": "new-password",
        "password2": "new-password"})
    assert changed.status_code == 303 and "password_changed" in changed.headers["location"]
    assert old.get("/api/v1/config").status_code == 401
    old.close()
    assert client.get("/api/v1/config").status_code == 200


def test_stale_settings_snapshot_is_not_saved(client, paths):
    from pishow.server.core import ConfigConflict

    c = client.app.state.core
    base = c.config()
    c.save_config(replace(base, system=replace(base.system, name="New name")), base=base)
    with pytest.raises(ConfigConflict):
        c.save_config(replace(base, display=replace(base.display, rotation=90)), base=base)
    saved = config.load(paths.config_file)
    assert saved.system.name == "New name" and saved.display.rotation == base.display.rotation


def test_settings_pages_render_and_save(client, paths):
    login(client)
    page = client.get("/settings/system").text  # the card API (ADR 0073)
    assert "curl -X POST http://testserver/api/v1/slideshow/next" in page
    assert "Bearer $TOKEN&#34; http://testserver/api/v1/system/poweroff" in page
    for url in ("/settings", "/settings/slideshow", "/settings/overlay", "/settings/display",
                "/settings/sources", "/settings/sources/local", "/settings/system",
                "/settings/sources/new?type=webdav", "/settings/sources/new?type=smb"):
        assert client.get(url).status_code == 200, url
    r = client.post("/settings/slideshow", headers=ORIGIN, data={
        "interval_s": "45", "fit": "contain", "weighted": "on", "sources": ["local", "ghost"]},
        follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/settings/slideshow?msg=saved"
    assert "data-flash" in client.get(r.headers["location"]).text
    cfg = config.load(paths.config_file)
    assert (cfg.slideshow.interval_s, cfg.slideshow.weighted) == (45, True)
    assert not cfg.slideshow.favorites  # a switch that was not sent is off
    assert [s.id for s in cfg.sources if s.enabled] == ["local"]
    r = client.post("/settings/display", headers=ORIGIN, data={
        "schedule": "mon 99:00-23:00"})
    assert r.status_code == 422


def test_overlay_settings_draw_the_distances(client, paths):
    login(client)
    r = client.post("/settings/overlay", headers=ORIGIN, data={
        "enabled": "on", "template": "{title}\n{place}", "corner": "off",
        "margin_pct": "10", "opacity_pct": "80", "background_pct": "40", "duration_s": "0"})
    assert r.status_code == 200
    cfg = config.load(paths.config_file)
    assert (cfg.overlay.margin_pct, cfg.overlay.opacity_pct) == (10, 80)
    assert cfg.overlay.background_pct == 40 and cfg.overlay.corner == "off"
    # the box holds the template filled with the invented picture, 40 % black
    assert ">Midnight sun at the fjord</text>" in r.text and ">Tromsø, Norway</text>" in r.text
    assert 'fill-opacity="0.4"' in r.text and '<g data-box-text="" opacity="0.8">' in r.text
    # always bottom left (ADR 0056): 10 % of the shorter side (90) from both edges
    assert 'data-dim-x="" x1="0"' in r.text and 'x2="9.0"' in r.text
    assert re.search(r'<g data-qr="" transform="[^"]*" hidden>', r.text)  # nothing there
    assert 'name="position"' not in r.text and 'name="qr_position"' not in r.text
    assert 'name="size_pct"' not in r.text and 'name="font"' not in r.text  # Display
    # the placeholders are listed under the template, with the invented values
    assert r.text.index('name="template"') < r.text.index('data-insert="{title}"')
    # the QR code bottom right, translucent, with "Live-Info" above it
    r = client.post("/settings/overlay", headers=ORIGIN, data={
        "enabled": "on", "template": "{title}", "margin_pct": "10", "background_pct": "40",
        "duration_s": "0", "corner": "qr", "corner_opacity_pct": "50",
        "corner_margin_pct": "0", "corner_size_pct": "14"})
    assert config.load(paths.config_file).overlay.corner_opacity_pct == 50
    assert '<g data-qr="" transform="translate(147.4 74.9)">' in r.text
    assert '<g data-qr-fg="" opacity="0.5">' in r.text
    assert ">Live-Info</text>" in r.text  # above the code of the web interface
    assert 'data-group="corner"' in r.text and "data-overlay-reset=" in r.text
    # a dark box behind it moves the code inwards by its edge
    r = client.post("/settings/overlay", headers=ORIGIN, data={
        "enabled": "on", "template": "{title}", "corner": "qr", "corner_margin_pct": "0",
        "corner_size_pct": "14", "corner_background_pct": "60"})
    assert config.load(paths.config_file).overlay.corner_background_pct == 60
    assert 'data-qr-bg="" x="-1.21"' in r.text and 'fill-opacity="0.6"' in r.text
    # the map instead of the code
    r = client.post("/settings/overlay", headers=ORIGIN, data={
        "enabled": "on", "template": "{title}", "margin_pct": "10", "background_pct": "40",
        "duration_s": "0", "corner": "map", "corner_opacity_pct": "100",
        "corner_margin_pct": "10", "corner_size_pct": "14"})
    assert config.load(paths.config_file).overlay.corner == "map"
    assert '<g data-map="" transform=' in r.text and '<g data-code="" hidden>' in r.text
    lines = client.get("/settings/overlay/sample", params={"template": "{year} · {nothing}"})
    assert lines.json() == {"lines": ["2017"]}


def without_side_nav(page):
    """The page without the bar of settings sections, which links to all of them."""
    start = page.index('<nav class="side"')
    return page[:start] + page[page.index("</nav>", start):]


def test_settings_subpages_link_back_and_sources_explain_the_slideshow(client, paths):
    login(client)
    for url in ("/settings/slideshow", "/settings/sources", "/settings/system"):
        assert 'class="back" href="/settings"' in client.get(url).text, url
    assert 'class="back" href="/settings/sources"' in client.get("/settings/sources/local").text
    page = client.get("/settings/sources").text
    assert '<nav class="side"' in page and 'href="/settings/sources" aria-current="page"' in page
    assert 'href="/settings/slideshow"' not in without_side_nav(page)  # all shown
    page = client.get("/settings/sources/new?type=webdav").text
    assert "/settings/sources/new?type=nextcloud_share" in page
    page = client.get("/settings/sources/new?type=nextcloud_share").text
    assert '<details class="howto" open>' in page and "Share link" in page
    assert 'name="enabled"' not in client.get("/settings/sources/local").text  # ADR 0032
    cfg = config.load(paths.config_file)
    cfg.sources[0].enabled = False
    config.save(cfg, paths.config_file)
    page = client.get("/settings/sources").text
    assert "Disabled" in page and 'badge idle' in page and "Synced" not in page
    page = client.get(f"/settings/sources/{cfg.sources[0].id}").text
    assert "The slideshow does not show this picture source" in page
    assert 'href="/settings/slideshow"' in without_side_nav(page)


def test_add_and_delete_source(client, paths, tmp_path):
    login(client)
    r = client.post("/settings/sources/new?type=local", headers=ORIGIN, follow_redirects=False,
                    data={"name": "USB Stick", "path": str(tmp_path), "enabled": "on"})
    assert r.status_code == 303 and r.headers["location"].startswith("/settings/sources/usb-stick")
    assert config.load(paths.config_file).source("usb-stick") is not None
    r = client.post("/settings/sources/new?type=webdav", headers=ORIGIN,
                    data={"name": "Cloud", "url": "ftp://x"})
    assert r.status_code == 422
    r = client.post("/settings/sources/usb-stick/delete", headers=ORIGIN, follow_redirects=False)
    assert r.status_code == 303
    assert config.load(paths.config_file).source("usb-stick") is None


def test_images(client, paths, monkeypatch):
    core = client.app.state.core
    image_id = core.conn.execute("SELECT id FROM images").fetchone()[0]
    core.conn.execute("INSERT INTO history (image_id, shown_at) VALUES (?, '2026-01-01T00:00:00')",
                      (image_id,))
    recent = client.get("/api/v1/images/recent").json()["images"]
    assert recent[0]["id"] == image_id and recent[0]["taken_at"] == "2022-08-01T12:00:00"
    for kind in ("thumb", "preview", "small", "medium", "original"):
        r = client.get(f"/api/v1/images/{image_id}/{kind}")
        assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
    from io import BytesIO

    from PIL import Image
    small = Image.open(BytesIO(client.get(f"/api/v1/images/{image_id}/small").content))
    assert max(small.size) <= 160
    assert client.get(f"/api/v1/images/{image_id}/huge").status_code == 404
    from pishow import screenshot
    from pishow.server import api

    monkeypatch.setattr(api, "SCREEN_WAIT_S", 0)
    plain = client.get(f"/api/v1/images/{image_id}/screen")  # no copy: the picture
    assert plain.status_code == 200 and plain.content == client.get(
        f"/api/v1/images/{image_id}/medium").content
    screenshot.write(paths.data_dir, image_id, Image.new("RGB", (1920, 1080), "red"),
                     [(Image.new("RGBA", (200, 100), (0, 0, 255, 255)), (0, 980))])
    copy = Image.open(BytesIO(client.get(f"/api/v1/images/{image_id}/screen").content))
    assert copy.size == (960, 540) and copy.getpixel((10, 530))[2] > 200
    css = client.get("/static/app.css")
    assert css.headers["cache-control"] == "public, max-age=604800"
    detail = client.get(f"/image/{image_id}")
    assert detail.status_code == 200 and "<h1>a.jpg</h1>" in detail.text
    assert 'class="back" href="/"' in detail.text
    assert client.get("/api/v1/images/999").status_code == 404
    page = client.get("/").text
    assert f"/api/v1/images/{image_id}/small" in page
    # each picture of the list: show now, favorite, hide and "More" (its page)
    item = page[page.index('<ul class="history card">'):]
    assert 'action="/control/show"' in item and 'data-expect="image"' in item
    assert f'data-focus-key="picture:recent:{image_id}:show"' in item
    assert f'data-focus-key="picture:recent:{image_id}:favorite"' in item
    assert f'data-focus-key="picture:recent:{image_id}:hide"' in item
    assert 'value="favorite"' in item and 'value="hide"' in item
    assert f'data-focus-key="picture:recent:{image_id}:info"' in item
    assert 'title="More"' in item
    r = client.post(f"/image/{image_id}/mark", headers={**ORIGIN, "X-Requested-With": "fetch"},
                    data={"mark": "favorite", "back": "/"})
    assert r.status_code == 204
    assert 'class="history card"' in page and "1 August 2022" in page and "Fotos" in page


def test_adhoc_modes_in_live_view(client, monkeypatch):
    from pishow.server.core import Core

    status = {"ok": True, "image_id": None, "paused": False, "display_on": True,
              "seconds_left": 12, "interval_s": 30, "image_count": 3, "can_go_back": False,
              "power_ready_in": 0, "power_pending": False, "offline_sources": []}
    sent = []

    def display(self, cmd, **args):
        if cmd == "status":
            return status
        sent.append((cmd, args))
        return {}

    monkeypatch.setattr(Core, "display", display)
    page = client.get("/").text
    assert 'action="/control/mode"' in page and "Spotlight" in page
    # no spotlight runs: no tile is chosen; one must be chosen to start (ADR 0078)
    assert 'name="mode" value="newest"' in page and 'value="newest" autocomplete' in page
    assert re.search(r'name="mode" value="newest"[^>]* required>', page)
    assert not re.search(r'name="mode" value="[a-z_]+"[^>]* checked', page)
    # the heading has the icon that marks the pictures of a spotlight on the screen
    assert re.search(r'<h2 id="modes-title" class="with-icon"><svg', page)
    assert "Long unseen" in page and "4 stars and up" in page
    assert 'name="minutes"' in page and 'value="360"' in page
    ok = client.post("/control/mode", headers={**ORIGIN, "X-Requested-With": "fetch"},
                     data={"mode": "favorites", "minutes": "60"})
    assert ok.status_code == 204
    assert sent[-1] == ("adhoc", {"mode": "favorites", "seconds": 3600})
    status.update(adhoc="favorites", adhoc_left=3600, adhoc_minutes=60)
    page = client.get("/").text
    assert "Favorites" in page and 'value="off"' in page
    # the time left is in the stop button
    assert re.search(r'value="off"[^>]*>.*?<span>End</span><span class="left">1 h left</span>'
                     r'</button>', page)
    assert re.search(r'name="mode" value="favorites"[^>]* checked', page)
    assert 'data-state="None|False|True|favorites"' in page
    assert page.count('class="adhoc-tile"') == 6 and 'Only pictures with a heart' in page
    minutes = re.findall(r'<input type="radio" name="minutes" value="(\d+)"[^>]*?( checked)?>',
                         page)
    assert ("60", " checked") in minutes and ("30", "") in minutes
    client.post("/control/mode", headers={**ORIGIN, "X-Requested-With": "fetch"},
                data={"action": "off", "mode": "favorites", "minutes": "30"})
    assert sent[-1] == ("adhoc", {"mode": ""})
    assert client.post("/control/mode", headers=ORIGIN,
                       data={"mode": "wrong", "minutes": "30"}).status_code == 400
    assert client.post("/control/mode", headers=ORIGIN,
                       data={"mode": "newest", "minutes": "45"}).status_code == 400


def test_live_view_shows_only_available_facts(client, paths, monkeypatch):
    from pishow.server.core import Core

    c = client.app.state.core
    image_id = c.conn.execute("SELECT id FROM images").fetchone()[0]
    status = {"ok": True, "image_id": image_id, "paused": False, "display_on": True,
              "image_count": 1, "can_go_back": False, "interval_s": 30, "seconds_left": None}
    monkeypatch.setattr(Core, "display", lambda self, cmd, **a: status if cmd == "status" else {})
    # no title: the file name is not shown in the text, but names the buttons for screen readers
    page = client.get("/", headers={"accept-language": "de"}).text
    assert ">a.jpg<" not in page and 'aria-label="Favorit: a.jpg"' in page
    assert 'alt="a.jpg"' in page
    c.conn.execute(
        "UPDATE images SET title = 'Sommer', artist = 'Ada', camera = 'Pixel 7', "
        "place = 'Tromsø' WHERE id = ?", (image_id,))
    c.conn.execute("INSERT INTO history (image_id, shown_at) VALUES (?, "
                   "'2026-01-01T00:00:00')", (image_id,))
    c.conn.commit()
    page = client.get("/", headers={"accept-language": "de"}).text
    now = page[page.index('<section class="now card"'):page.index('<section class="recent">')]
    # the picture info is in the copy of the screen: beside it only the source
    assert "Aufnahmedatum" not in now and "<dt>" not in now and "–" not in now
    assert "<h2" not in now.split('<h2 id="modes-title"')[0] and "Pixel 7" not in now
    assert "Tromsø" not in now and "1. August 2022" not in now
    assert re.search(r'<p class="now-source"><svg[^>]*>.*?</svg><span>Aus der Bildquelle '
                     r'Fotos</span></p>', now)
    # the frame has the shape of the visible screen before any picture loads: turned,
    # without the covered edges (ADR 0078)
    assert 'viewBox="0 0 1920 1080"' in now  # the display gave no size
    status["screen"] = {"width": 1024, "height": 600, "open": True}
    cfg = config.load(paths.config_file)
    cfg.display.rotation, cfg.display.edge_top_pct = 90, 10.0
    config.save(cfg, paths.config_file)
    page = client.get("/", headers={"accept-language": "de"}).text
    now = page[page.index('<section class="now card"'):page.index('<section class="recent">')]
    assert 'class="frame-ratio" width="6000" height="9220" viewBox="0 0 600 922"' in now
    # the screen button shows what it does: the screen is on, so it switches it off
    off = re.search(r'action="/control/off".*?</button>', now, re.S).group(0)
    from pishow.server.icons import icon
    assert str(icon("display_off")) in off and str(icon("display_on")) not in off
    # favorite and hide are icon buttons without text
    assert 'value="favorite" class="icon-only"' in now
    assert 'value="hide" class="icon-only"' in now
    assert "<span>Favorit</span>" not in now and "<span>Ausblenden</span>" not in now
    # the recent list shows only date, place and source
    recent = page[page.index('<ul class="history card">'):]
    assert "1. August 2022" in recent and "Tromsø" in recent and "Fotos" in recent
    assert "Ada" not in recent and "Pixel 7" not in recent and "12:00" not in recent


def test_security_headers(client):
    r = client.get("/")
    assert "default-src 'self'" in r.headers["content-security-policy"]
    assert r.headers["x-frame-options"] == "DENY"
    # toasts sit at the bottom right on wide screens (centered on phones)
    css = client.get("/static/app.css").text
    assert "@media (min-width: 761px)" in css and "left: auto; right: 20px; transform: none;" in css
    assert ".marks { justify-content: center; }" in css
    js = client.get("/static/app.js").text
    assert 'data-download' in js and "body.append(button.name, button.value)" in js


def test_language(client, paths):
    assert "Zuletzt gezeigt" in client.get("/", headers={"accept-language": "de"}).text
    assert "Recently shown" in client.get("/", headers={"accept-language": "en"}).text
    # one setting for the web interface and the screen, under System › Appearance
    login(client)
    r = client.post("/settings/system", headers=ORIGIN, follow_redirects=False,
                    data={"form": "language", "language": "de"})
    assert r.status_code == 303 and "at=appearance" in r.headers["location"]
    assert config.load(paths.config_file).system.language == "de"
    assert "Zuletzt gezeigt" in client.get("/", headers={"accept-language": "en"}).text
    client.post("/settings/system", headers=ORIGIN, data={"form": "language", "language": ""})
    assert "Recently shown" in client.get("/", headers={"accept-language": "en"}).text


def test_settings_pages_are_compact(client, paths, monkeypatch):
    login(client)
    page = client.get("/settings/slideshow").text
    # the sections beside the page, help behind an "i" that links to the help page
    assert 'href="/settings/slideshow" aria-current="page"' in page
    assert '<a class="info" href="/help#slideshow">' in page
    assert 'data-show-when="weighted=on"' in page and 'name="order"' not in page
    assert 'class="primary" data-save>' in page  # app.js turns it on with a change
    r = client.post("/settings/overlay", headers=ORIGIN, data={
        "enabled": "on", "template": "{title}", "margin_pct": "3", "background_pct": "40",
        "duration_s": "0"})
    assert 'role="status" data-flash>' in r.text  # app.js shows it as a toast
    page = client.get("/settings/system").text
    assert ">Host name</dt>" in page and 'id="appearance"' in page
    assert 'data-countdown="poweroff-countdown"' in page and "Cancel shutdown" in page
    power = page.split('id="power"')[1].split('data-countdown="reset-countdown"')[0]
    assert 'data-confirm="' not in power  # restart and shutdown count down, they do not ask
    # the cards from Updates on are closed (ADR 0073); the power card is the last one
    for card in ("update", "notify", "backup", "security", "api", "logs", "power"):
        assert f'<details class="card fold" id="{card}"' in page, card
        assert re.search(f'<details class="card fold" id="{card}"[^>]*\\bopen\\b', page) is None
    assert page.index('id="perf"') < page.index('id="cache"') < page.index('id="update"')
    assert page.rindex("<details") == page.index('id="power"') - len('<details class="card fold" ')


def test_auto_updates(client, paths, monkeypatch):
    from pishow import system

    state = {"available": True, "enabled": False, "last_run": "2026-12-01T03:00:00+00:00"}
    switched = []

    def fake_set(on):
        switched.append(on)
        state["enabled"] = on
        return True

    monkeypatch.setattr(system, "auto_updates", lambda: dict(state))
    monkeypatch.setattr(system, "set_auto_updates", fake_set)
    login(client)
    page = client.get("/settings/system").text
    on = ' checked aria-describedby="h-auto-updates"'
    assert 'name="auto_updates"' in page and on not in page  # a switch, off
    form = {"form": "updates", "update_from": "03:00", "update_until": "05:00",
            "auto_updates_shown": "1"}
    r = client.post("/settings/system", headers=ORIGIN, data={**form, "auto_updates": "on"})
    assert r.status_code == 200 and switched == [True] and on in r.text
    client.post("/settings/system", headers=ORIGIN, data={**form, "auto_updates": "on"})
    assert switched == [True]  # unchanged: apt is not asked again
    client.post("/settings/system", headers=ORIGIN, data=form)  # off sends nothing
    assert switched == [True, False]
    headers = {"Authorization": f"Bearer {token(paths)}"}
    r = client.post("/api/v1/system/auto-updates/off", headers=headers)
    assert r.status_code == 200 and r.json()["enabled"] is False
    assert client.get("/api/v1/system", headers=headers).json()["auto_updates"]["enabled"] is False
    client.post("/logout", headers=ORIGIN)
    assert client.post("/api/v1/system/auto-updates/on", headers=ORIGIN).status_code == 401


def test_self_update(client, paths, monkeypatch):
    from pishow import selfupdate, updatecheck

    running = {"now": False}
    started = []
    monkeypatch.setattr(selfupdate, "available", lambda: True)
    monkeypatch.setattr(selfupdate, "running", lambda: running["now"])
    monkeypatch.setattr(selfupdate, "start", lambda: started.append(1) or True)
    monkeypatch.setattr(selfupdate, "LOG", paths.data_dir / "missing.log")
    notices = []
    monkeypatch.setattr(client.app.state.core.notifier, "send_now",
                        lambda status, message: notices.append((status, message)) or True)
    headers = {"Authorization": f"Bearer {token(paths)}"}
    # nothing newer known
    monkeypatch.setattr(updatecheck, "available", lambda current: None)
    assert client.post("/api/v1/system/update", headers=headers).status_code == 409
    release = updatecheck.Release("9.9.9", "https://example.invalid/notes")
    monkeypatch.setattr(updatecheck, "available", lambda current: release)
    login(client)
    page = client.get("/settings/system").text
    assert "9.9.9" in page and 'value="self_update"' in page
    # no question: the button counts down 10 s and cancels until then (app.js)
    assert 'data-countdown="update-countdown"' in page and 'data-cancel="Cancel update"' in page
    assert 'aria-live="polite" hidden>pishow 9.9.9 is installed in 10 s' in page
    r = client.post("/settings/system", headers=ORIGIN, data={"form": "self_update"})
    assert r.status_code == 200 and started == [1] and "data-update-running" in r.text
    assert notices == [("info", "Update to pishow 9.9.9 starts now. The frame is back "
                               "in a few minutes.")]
    assert '<details class="howto" open><summary>' in r.text and "data-update-log" in r.text
    running["now"] = True
    (paths.data_dir / "update.log").write_text("pishow-self-update: started\n==> Installing\n")
    monkeypatch.setattr(selfupdate, "LOG", paths.data_dir / "update.log")
    assert client.get("/api/v1/system/update", headers=headers).json()["log"][-1] == (
        "==> Installing")
    state = client.get("/api/v1/system/update", headers=headers).json()
    assert state["running"] and state["latest"] == "9.9.9"
    assert state["last_attempt"]["trigger"] == "manual"
    assert client.post("/api/v1/system/update", headers=headers).status_code == 409
    running["now"] = False
    assert client.post("/api/v1/system/update", headers=headers).status_code == 202
    assert client.get("/api/v1/system", headers=headers).json()["self_update"]["available"]
    # window settings
    r = client.post("/settings/system", headers=ORIGIN, data={
        "form": "updates", "update_check": "on", "auto_update": "on",
        "update_from": "02:00", "update_until": "04:30"})
    assert r.status_code == 200
    saved = config.load(paths.config_file).system
    assert saved.auto_update and saved.update_from == "02:00" and saved.update_until == "04:30"
    r = client.post("/settings/system", headers=ORIGIN, data={
        "form": "updates", "update_from": "25:00", "update_until": "04:30"})
    assert r.status_code == 422
    client.post("/logout", headers=ORIGIN)
    assert client.post("/api/v1/system/update", headers=ORIGIN).status_code == 401


def test_self_update_result_shown(client, monkeypatch):
    from pishow import selfupdate

    monkeypatch.setattr(selfupdate, "state", lambda: {
        "available": True, "running": False, "last_result": "rolled back",
        "last_run": "2026-12-16T03:05:00+00:00", "log": ["==> Rolling back: a → b"]})
    login(client)
    page = client.get("/settings/system", headers={"accept-language": "en"}).text
    assert "previous version runs again" in page and "Rolling back: a → b" in page


def test_sleep_setting_only_where_supported(client, paths, monkeypatch):
    from pishow import system

    login(client)
    monkeypatch.setattr(system, "suspend_available", lambda: False)
    assert 'name="sleep"' not in client.get("/settings/display").text
    monkeypatch.setattr(system, "suspend_available", lambda: True)
    assert 'name="sleep"' in client.get("/settings/display").text
    r = client.post("/settings/display", headers=ORIGIN, data={
        "rotation": "0", "schedule_enabled": "on",
        "schedule": "mon-fri 07:00-12:00 14:00-23:00", "sleep": "on"})
    assert r.status_code == 200
    saved = config.load(paths.config_file).display
    assert saved.sleep and saved.schedule == "mon-fri 07:00-12:00 14:00-23:00"
    # saving without the field (Pi without suspend) keeps the value
    monkeypatch.setattr(system, "suspend_available", lambda: False)
    client.post("/settings/display", headers=ORIGIN, data={
        "rotation": "0", "schedule": "mon-sun 07:00-23:00"})
    assert config.load(paths.config_file).display.sleep


def test_dim_and_extended_schedule_settings(client, paths):
    login(client)
    page = client.get("/settings/display").text
    assert 'name="schedule"' in page and 'data-week="days"' in page
    assert 'name="dim_enabled"' in page and 'name="dim_pct"' in page
    assert 'data-show-when="dim_enabled=on"' in page
    r = client.post("/settings/display", headers=ORIGIN, data={
        "rotation": "0", "schedule_enabled": "on",
        "schedule": "mon-fri 06:30-09:00 17:00-23:30\r\nsat 08:00-24:00\nsun 00:00-01:00",
        "dim_enabled": "on", "dim_from": "22:00", "dim_to": "07:00", "dim_pct": "55"})
    assert r.status_code == 200
    d = config.load(paths.config_file).display
    assert d.schedule == "mon-fri 06:30-09:00 17:00-23:30\nsat 08:00-24:00\nsun 00:00-01:00"
    assert d.dim_enabled and (d.dim_from, d.dim_to, d.dim_pct) == (
        "22:00", "07:00", 55)
    r = client.post("/settings/display", headers=ORIGIN, data={
        "schedule": "mon 07:00"})
    assert r.status_code == 422 and "mon-fri 07:00-09:00 17:00-23:00" in r.text
    r = client.post("/settings/display", headers=ORIGIN, data={
        "dim_pct": "95"})
    assert r.status_code == 422
    assert config.load(paths.config_file).display.dim_pct == 55


def test_moving_a_source_drops_its_copy(client, paths, monkeypatch):
    login(client)
    data = {"name": "Cloud", "url": "https://example.invalid/dav", "vendor": "nextcloud",
            "user": "frame", "path": "Photo/2010-", "mode": "mirror", "interval_min": "60",
            "max_file_mb": "30", "enabled": "on"}
    r = client.post("/settings/sources/new?type=webdav", headers=ORIGIN, data=data,
                    follow_redirects=False)
    assert r.status_code == 303
    sync = client.app.state.core.sync
    resets, cancels, requests = [], [], []
    monkeypatch.setattr(sync, "reset", resets.append)
    monkeypatch.setattr(sync, "cancel", lambda: cancels.append(1))
    monkeypatch.setattr(sync, "request", requests.append)
    client.post("/settings/sources/cloud", headers=ORIGIN,
                data={**data, "name": "Wolke", "max_file_mb": "40"})
    # same folder: the copy stays, and the next sync waits for its time or "Sync now"
    assert resets == [] and requests == []
    sync.current = "cloud"
    client.post("/settings/sources/cloud", headers=ORIGIN,
                data={**data, "path": "Photo/2010-/2026/2026-09-11_Wien"})
    assert resets == ["cloud"] and cancels == [] and requests == ["cloud"]
    wien = {**data, "path": "Photo/2010-/2026/2026-09-11_Wien"}
    client.post("/settings/sources/cloud", headers=ORIGIN, data={**wien, "max_file_mb": "50"})
    assert cancels == [] and requests == ["cloud"]  # a running sync goes on
    client.post("/settings/sources/cloud", headers=ORIGIN, data={**wien, "password": "new"})
    assert cancels == [1] and requests == ["cloud", "cloud"]  # restarts with the password
    sync.current = None


def test_webcam_list_interval_in_hours(client, paths, monkeypatch):
    login(client)
    monkeypatch.setattr(client.app.state.core.sync, "request", lambda _id: None)
    r = client.get("/settings/sources/new?type=webcams")
    assert 'name="interval_h"' in r.text and 'value="24"' in r.text
    assert 'name="interval_min"' not in r.text
    data = {"name": "Cams", "directory": "fotowebcam", "interval_h": "6"}
    r = client.post("/settings/sources/new?type=webcams", headers=ORIGIN, data=data,
                    follow_redirects=False)
    assert r.status_code == 303
    assert config.load(paths.config_file).source("cams").interval_min == 360
    r = client.post("/settings/sources/cams", headers=ORIGIN,
                    data={**data, "interval_h": "0"})
    assert r.status_code == 422
    assert config.load(paths.config_file).source("cams").interval_min == 360


def test_admin_only_over_https(paths, tmp_path, monkeypatch):
    monkeypatch.setenv("PISHOW_UPDATE_CHECK", "false")
    config.save(config.Config(), paths.config_file)
    store = CredentialStore(paths.credentials_file)
    store.ensure()
    store.update(admin_password=hash_password("secret123"))
    token = store.load().api_token
    app = create_app(paths, https_port=8443)
    with TestClient(app, base_url="https://pi.test:8443") as tls_client, \
            TestClient(app, base_url="http://pi.test") as plain:
        # admin pages move to HTTPS; the live view and the API without a token stay on
        # HTTP (ADR 0053)
        for url in ("/settings/display", "/settings", "/login", "/setup"):
            r = plain.get(url, follow_redirects=False)
            assert r.status_code == 308, url
            assert r.headers["location"] == f"https://pi.test:8443{url}"
        for url in ("/", "/api/v1/status", "/static/app.css", "/help", "/healthz"):
            assert plain.get(url, follow_redirects=False).status_code == 200, url
        assert plain.post("/login", data={"password": "secret123"},
                          headers={"origin": "http://pi.test"}).status_code == 403
        # earlier versions sent HSTS for a year: clear it, so that HTTP keeps working
        assert tls_client.get("/").headers["strict-transport-security"] == "max-age=0"
        assert "strict-transport-security" not in plain.get("/").headers
        # the token is refused over HTTP, accepted over HTTPS
        auth = {"Authorization": f"Bearer {token}"}
        assert plain.get("/api/v1/config", headers=auth).status_code == 403
        assert plain.post("/api/v1/slideshow/next", headers=auth).status_code == 403
        assert tls_client.get("/api/v1/config", headers=auth).status_code == 200
        # admin requests without a token over HTTP need sign-in
        assert plain.get("/api/v1/config").status_code == 401
        # a signed-in session counts only over HTTPS (the cookie is Secure)
        r = tls_client.post("/login", data={"password": "secret123"},
                            headers={"origin": "https://pi.test:8443"}, follow_redirects=False)
        assert r.status_code == 303 and "secure" in r.headers["set-cookie"].lower()
        assert tls_client.get("/settings/display").status_code == 200
        plain.cookies.update(tls_client.cookies)
        assert plain.get("/api/v1/config").status_code == 401
        # the live view over HTTP links the sign-in on HTTPS
        assert "https://pi.test:8443/login" in plain.get("/").text


def test_wifi_page(client, monkeypatch):
    from pishow import wifi

    st = wifi.State(available=True, device=True, connected_ssid="Heim",
                    networks=[wifi.Network("Heim", 80, True), wifi.Network("Cafe", 30, False)],
                    saved=["Heim"], result=("ok", "2026-12-16T10:00:00Z", "Heim"))
    calls = []
    monkeypatch.setattr(wifi, "state", lambda: st)
    monkeypatch.setattr(wifi, "connect", lambda *a: calls.append(a) or (True, ""))
    monkeypatch.setattr(wifi, "set_fallback", lambda on: calls.append(on) or (False, "no sudo"))
    assert client.get("/settings/wifi", follow_redirects=False).status_code == 303
    login(client)
    r = client.get("/settings/wifi")
    assert r.status_code == 200 and "Cafe" in r.text and 'value="Heim"' in r.text
    r = client.post("/settings/wifi", headers=ORIGIN,
                    data={"form": "connect", "ssid": "Heim", "ssid_other": " Versteckt ",
                          "password": "secret123", "hidden": "on"})
    assert r.status_code == 200 and calls == [("Heim", "secret123", False)]
    r = client.post("/settings/wifi", headers=ORIGIN, data={
        "form": "connect", "ssid": "", "ssid_other": " Versteckt ", "hidden": "on"})
    assert r.status_code == 200 and calls[-1] == ("Versteckt", "", True)
    r = client.post("/settings/wifi", headers=ORIGIN, data={"form": "fallback"})
    assert r.status_code == 422 and "no sudo" in r.text and calls[-1] is False
    assert 'href="/settings/wifi"' in client.get("/settings").text


def test_slideshow_weights_and_picture_addresses(client, paths):
    login(client)
    r = client.get("/settings/slideshow")
    assert r.status_code == 200 and 'name="weight_local"' in r.text and "100 %" in r.text
    assert 'href="/settings/hidden"' in r.text and "data-exclude" not in r.text
    hidden = client.get("/settings/hidden")
    assert hidden.status_code == 200 and 'data-exclude' in hidden.text
    assert 'data-exclude-add' in hidden.text and 'data-exclude-search' in hidden.text
    assert 'name="exclude"' in hidden.text
    assert "Fetch every" in r.text and "pictures" in r.text  # one picture in local
    r = client.post("/settings/sources/new?type=image_url", headers=ORIGIN, follow_redirects=False,
                    data={"name": "Webcam", "url": "https://cam.example/a.jpg"})
    assert r.status_code == 303
    cam = config.load(paths.config_file).source("webcam")
    assert cam.type == "image_url" and cam.url == "https://cam.example/a.jpg"
    page = client.get("/settings/sources/webcam").text  # no sync, one address (ADR 0033)
    for gone in ('name="interval_min"', 'name="keep"', 'name="max_age_min"',
                 'name="max_file_mb"', "/settings/sources/webcam/sync"):
        assert gone not in page, gone
    r = client.post("/settings/sources/new?type=image_url", headers=ORIGIN,
                    data={"name": "Kaputt", "url": "ftp://x/a.jpg"})
    assert r.status_code == 422 and "Enter 1 address with http:// or https://." in r.text
    form = {"interval_s": "30", "order": "shuffle", "transition": "fade", "transition_s": "1",
            "fit": "blur", "weighted": "on", "sources": ["local", "webcam"],
            "weight_local": "often", "every_n_local": "0", "weight_webcam": "normal",
            "every_n_webcam": "10"}
    r = client.post("/settings/slideshow", headers=ORIGIN, data=form)
    assert r.status_code == 200
    cfg = config.load(paths.config_file)
    assert cfg.slideshow.weighted and cfg.source("local").weight == "often"
    assert cfg.source("webcam").every_n == 10
    r = client.post("/settings/slideshow", headers=ORIGIN, data={**form, "every_n_local": "x"})
    assert r.status_code == 422 and config.load(paths.config_file).source("local").every_n == 0


def test_slideshow_fetch_interval_only_for_single_picture_sources(client, paths):
    c = client.app.state.core
    make_jpeg(Path(config.load(paths.config_file).source("local").path) / "b.jpg",
              color=(10, 60, 120))
    cfg = c.config()
    cfg.sources[0].every_n = 7
    c.save_config(cfg)
    c.indexer.scan(c.config())
    login(client)
    page = client.get("/settings/slideshow").text
    start = page.index('data-source="local"')
    item = page[start:page.index("</li>", start)]
    assert "2 pictures" in item and "data-every" not in item
    # a single-picture source keeps the inline field
    r = client.post("/settings/sources/new?type=image_url", headers=ORIGIN, follow_redirects=False,
                    data={"name": "Webcam", "url": "https://cam.example/a.jpg"})
    assert r.status_code == 303
    page = client.get("/settings/slideshow").text
    start = page.index('data-source="webcam"')
    item = page[start:page.index("</li>", start)]
    assert "data-every" in item
    assert item.index("Fetch every") < item.index('name="every_n_webcam"')
    assert "pictures" in item[item.index("data-every>"):]
    form = {"interval_s": "30", "order": "shuffle", "transition": "fade", "transition_s": "1",
            "fit": "blur", "mix": "pictures", "sources": ["local", "webcam"],
            "weight_local": "normal", "every_n_local": "9", "weight_webcam": "normal",
            "every_n_webcam": "5"}
    r = client.post("/settings/slideshow", headers=ORIGIN, data=form)
    assert r.status_code == 200
    cfg = config.load(paths.config_file)
    assert cfg.source("local").every_n == 0 and cfg.source("webcam").every_n == 5


def test_age_placeholder():
    from datetime import datetime

    from pishow import i18n

    now = datetime(2026, 12, 16, 12, 0)
    assert i18n.age("de", datetime(2026, 12, 16, 11, 55), now) == "vor 5 Min."
    assert i18n.age("en", datetime(2026, 12, 16, 9, 0), now) == "3 h ago"
    assert i18n.age("de", datetime(2026, 12, 15, 9, 0), now) == "gestern"
    assert i18n.age("en", datetime(2026, 12, 1, 9, 0), now) == "15 days ago"


def test_help_page(client):
    r = client.get("/help")
    assert r.status_code == 200 and 'id="wifi"' in r.text and 'href="/help"' in r.text
    assert 'href="/settings/wifi"' not in r.text  # links to settings only for the admin
    login(client)
    assert 'href="/settings/wifi"' in client.get("/help").text
    r = client.get("/help", headers={"accept-language": "en"})
    assert "Help" in r.text


def test_source_test_redirects_to_a_clean_page(client, paths):
    login(client)
    r = client.post("/settings/sources/local/test", headers=ORIGIN, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/settings/sources/local?tested=1"
    r = client.get("/settings/sources/local?tested=1")
    assert 'data-flash' in r.text and "Connection works" in r.text
    r = client.get("/settings/sources/local?tested=1")
    assert "Connection works" not in r.text  # the result is shown once


def test_sync_error_words_are_translated(client, paths):
    cfg = config.load(paths.config_file)
    cfg.sources.append(config.Source(id="nc", name="Cloud", type="nextcloud_share",
                                     url="https://cloud.example/s/abc"))
    config.save(cfg, paths.config_file)
    conn = client.app.state.core.conn
    conn.execute("INSERT INTO sync_runs (source_id, started_at, status, message, finished_at) "
                 "VALUES ('nc', '2026-01-01T00:00:00+00:00', 'error', 'timeout', "
                 "'2026-01-01T00:01:00+00:00')")
    conn.execute("INSERT INTO sync_runs (source_id, started_at, status, message, finished_at) "
                 "VALUES ('nc', '2026-01-01T01:00:00+00:00', 'error', 'interrupted', "
                 "'2026-01-01T01:01:00+00:00')")
    conn.commit()
    login(client)
    page = client.get("/settings/sources/nc").text
    assert ">Timeout</span>" in page and ">Interrupted</span>" in page


def test_wifi_scan_redirects_and_keeps_the_neutral_choice(client, monkeypatch):
    from pishow import wifi

    st = wifi.State(available=True, device=True, connected_ssid="Heim",
                    networks=[wifi.Network("Cafe", 30, False)], saved=["Heim"])
    monkeypatch.setattr(wifi, "state", lambda: st)
    monkeypatch.setattr(wifi, "scan", lambda: (True, ""))
    login(client)
    r = client.post("/settings/wifi", headers=ORIGIN, data={"form": "scan"},
                    follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/settings/wifi?msg=wifi_scanned&ssid="
    r = client.get("/settings/wifi?msg=wifi_scanned&ssid=")
    assert "Searched for networks." in r.text
    assert '<option value="" selected>' in r.text  # no foreign network preselected


def test_no_order_and_transition_settings(client):
    """Always shuffled, always a cross-fade of 3 s (ADR 0073)."""
    login(client)
    page = client.get("/settings/slideshow").text
    for gone in ('name="order"', 'name="transition"', 'name="transition_s"', 'name="mix"'):
        assert gone not in page, gone
    assert config.FADE_S == 3


def test_wifi_keeps_three_networks_in_order(client, monkeypatch):
    from pishow import wifi

    st = wifi.State(available=True, device=True, connected_ssid="Heim",
                    saved=["netplan-wlan0-Heim", "Büro", "Oma"],
                    ssids={"netplan-wlan0-Heim": "Heim", "Büro": "Büro", "Oma": "Oma"})
    calls = []
    monkeypatch.setattr(wifi, "state", lambda: st)
    monkeypatch.setattr(wifi, "order", lambda names: calls.append(names) or (True, ""))
    monkeypatch.setattr(wifi, "add", lambda *a: (False, "already 3 saved networks"))
    login(client)
    r = client.get("/settings/wifi")
    assert r.text.index("Heim") < r.text.index("Büro") < r.text.index("Oma")
    # names only; the connected one has an icon named "Connected" (ADR 0078)
    assert re.search(r'<li class="pill on"><span>Heim</span> <span class="badge ok alone" '
                     r'title="Connected"><svg class="icon"[^>]*aria-label="Connected"', r.text)
    assert "netplan-wlan0-Heim</span>" not in r.text and 'value="netplan-wlan0-Heim"' in r.text
    assert 'value="add" disabled' in r.text  # three saved: no room
    assert 'value="connect" class="primary"' in r.text
    client.post("/settings/wifi", headers=ORIGIN, data={"form": "up", "name": "Oma"})
    assert calls == [["netplan-wlan0-Heim", "Oma", "Büro"]]
    r = client.post("/settings/wifi", headers=ORIGIN,
                    data={"form": "add", "ssid": "Neu", "password": "secret123"})
    assert r.status_code == 422 and "3" in r.text
    assert wifi.move_up(["a", "b"], "a") == ["a", "b"]


def test_live_view_progress_bar_and_screen_button_lock(client, monkeypatch):
    from pishow.server.core import Core

    status = {"ok": True, "image_id": None, "paused": False, "display_on": True,
              "seconds_left": 12, "interval_s": 30, "image_count": 3, "can_go_back": False,
              "power_ready_in": 5, "power_pending": False, "offline_sources": ["cloud"],
              "previous_image_id": 7}
    monkeypatch.setattr(Core, "display", lambda self, cmd, **a: status if cmd == "status" else {})
    r = client.get("/?part=live")
    assert 'data-previous="/api/v1/images/7/medium"' in r.text
    assert 'data-optimistic="previous"' in r.text
    assert 'data-progress data-left="12" data-total="30"' in r.text  # back in 0.15.8
    assert "Slideshow running" not in r.text
    assert 'disabled data-wait="5" data-wait-of="8"' in r.text  # the screen is still switching
    assert "data-expect" in r.text and "data-optimistic" in r.text
    # screen off: only the big button in the empty frame is left during the dead time
    status.update(display_on=False, power_settle_s=8)
    r = client.get("/?part=live")
    assert r.text.count('disabled data-wait="5" data-wait-of="8"') == 1
    assert r.text.count('action="/control/on"') == 1
    page = client.get("/").text
    assert ">Live</a>" in page.replace('<span class="live-dot" data-live-dot hidden></span>', "")
    assert '<span class="live-dot" data-live-dot hidden></span>' in page
    login(client)
    assert '<span class="live-dot" data-live-dot hidden></span>' in client.get("/settings").text
    js = client.get("/static/app.js").text
    assert "if ((live || dot) && window.EventSource)" in js
    assert "snapshotForms" in js and "restoreForms" in js
    assert "formatLocalTimes(live)" in js and "formatLocalTimes(document)" in js
    assert 'fetch(form.getAttribute("action"),' in js
    assert "fetch(form.action" not in js
    assert "startProgress();" in js and "[data-progress]" in js
    status.update(display_on=True, paused=True)
    assert "data-progress" not in client.get("/?part=live").text  # paused: no bar


def test_edge_preview_goes_to_the_frame(client, monkeypatch):
    from pishow.server.core import Core

    sent = []
    monkeypatch.setattr(Core, "display", lambda self, cmd, **a: sent.append((cmd, a)) or {})
    assert client.post("/control/edges", headers=ORIGIN, data={}).status_code in (401, 403)
    login(client)
    r = client.post("/control/edges", headers={**ORIGIN, "X-Requested-With": "fetch"},
                    data={"edge_top_pct": "3", "edge_left_pct": "2"})
    assert r.status_code == 204
    assert sent[-1] == ("edges", {"top": 3, "right": 0, "bottom": 0, "left": 2})
    r = client.get("/settings/display")
    assert 'data-edges="/control/edges"' in r.text and 'name="edge_right_pct"' in r.text
    assert '<span class="unit">%</span>' in r.text and 'step="0.1"' in r.text
    client.post("/control/edges", headers={**ORIGIN, "X-Requested-With": "fetch"},
                data={"edge_top_pct": "0.35", "edge_left_pct": "1.2"})
    assert sent[-1] == ("edges", {"top": 0.3, "right": 0, "bottom": 0, "left": 1.2}) or \
        sent[-1] == ("edges", {"top": 0.4, "right": 0, "bottom": 0, "left": 1.2})
    assert client.post("/control/edges", headers=ORIGIN,
                       data={"edge_top_pct": "nan"}).status_code == 400
    saved = client.post("/settings/display", headers=ORIGIN,
                        data={"edge_top_pct": "0.7"}, follow_redirects=False)
    assert saved.status_code in (200, 303)
    assert client.app.state.core.config().display.edge_top_pct == 0.7


def test_cache_settings_and_exclude_list(client, paths):
    login(client)
    r = client.get("/settings/system")
    assert 'name="cache_gb"' in r.text and 'value="cache"' in r.text
    r = client.post("/settings/system", headers=ORIGIN,
                    data={"form": "cache", "cache": "on", "cache_gb": "2"})
    assert r.status_code == 200 and config.load(paths.config_file).system.cache_gb == 2
    assert 'name="cache_dir"' in r.text
    r = client.post("/settings/system", headers=ORIGIN,
                    data={"form": "cache", "cache": "on", "cache_gb": "2", "cache_dir": "usb"})
    assert r.status_code == 422
    r = client.post("/settings/system", headers=ORIGIN, data={
        "form": "cache", "cache": "on", "cache_gb": "2", "cache_dir": "/media/no-stick"})
    assert config.load(paths.config_file).system.cache_dir == "/media/no-stick"
    assert "Laufwerk nicht gefunden" in r.text or "Drive not found" in r.text
    r = client.post("/settings/hidden", headers=ORIGIN, data={
        "exclude": "privat\nScreenshot"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/settings/hidden?msg=saved"
    assert config.load(paths.config_file).slideshow.exclude_terms() == ["privat", "screenshot"]
    r = client.post("/settings/slideshow", headers=ORIGIN, data={
        "interval_s": "30", "order": "shuffle", "transition": "fade", "transition_s": "1",
        "fit": "blur", "mix": "pictures", "sources": "local"})
    assert r.status_code == 200
    # saving the slideshow page does not touch the word filter of the hidden page
    assert config.load(paths.config_file).slideshow.exclude_terms() == ["privat", "screenshot"]


def _make_cert(folder, name="frame.home.arpa", days=30):
    import subprocess

    key, cert = folder / "k.pem", folder / "c.pem"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt",
                    "ec_paramgen_curve:prime256v1", "-nodes", "-days", str(days), "-subj",
                    f"/CN={name}", "-addext", f"subjectAltName=DNS:{name}",
                    "-keyout", str(key), "-out", str(cert)], check=True, capture_output=True)
    return cert.read_bytes(), key.read_bytes()


@pytest.mark.skipif(not __import__("shutil").which("openssl"), reason="needs openssl")
def test_own_certificate_upload(paths, tmp_path, monkeypatch):
    from pishow.server import tls

    monkeypatch.setenv("PISHOW_UPDATE_CHECK", "false")
    store = CredentialStore(paths.credentials_file)
    store.ensure()
    store.update(admin_password=hash_password("secret123"))
    assert tls.ensure(paths) is not None
    cert, key = _make_cert(tmp_path)
    other_cert, _ = _make_cert(tmp_path / "x" if (tmp_path / "x").mkdir() is None else tmp_path,
                               "other.home.arpa")
    assert tls.install_custom(paths, other_cert, key) == "key_mismatch"
    assert tls.install_custom(paths, cert) == "key_missing"
    assert tls.install_custom(paths, b"nonsense", key) == "cert_missing"
    app = create_app(paths, https_port=8443)
    reloaded = []
    app.state.reload_tls = lambda: reloaded.append(1)
    with TestClient(app, base_url="https://pi.test:8443") as c:
        c.post("/login", data={"password": "secret123"}, headers={"origin": "https://pi.test:8443"})
        r = c.post("/settings/system", headers={"origin": "https://pi.test:8443"},
                   data={"form": "certificate"},
                   files={"cert": ("c.pem", cert + key), "key": ("", b"")})
        assert r.status_code == 200 and reloaded == [1]
        assert tls.is_custom(paths) and tls.public_name(paths) == "frame.home.arpa"
        assert "frame.home.arpa" in r.text
        assert tls.ensure(paths) == tls.files(paths)  # kept, not replaced
        c.post("/settings/system", headers={"origin": "https://pi.test:8443"},
               data={"form": "certificate_reset"})
        assert not tls.is_custom(paths) and tls.public_name(paths) == ""


def test_a_broken_certificate_pair_is_replaced_at_start(paths, tmp_path):
    from pishow.server import tls

    cert_pem, key_pem = _make_cert(tmp_path)
    assert tls.install_custom(paths, cert_pem, key_pem) == ""
    cert, key = tls.files(paths)
    key.write_bytes(b"")  # a power loss between the two renames
    assert tls.ensure(paths) == (cert, key)
    assert not tls.is_custom(paths) and tls._pair_ok(cert, key)


def test_system_page_groups_and_automatic_cache_size(client, paths):
    login(client)
    page = client.get("/settings/system").text
    assert 'data-show-when="cache=on&amp;cache_size=custom"' in page
    assert 'id="certificate"' not in page  # HTTPS is off: no certificate card
    assert "data-show-when=\"cache=on\"" in page and 'name="max_file_mb"' in page
    settings = client.get("/settings").text  # API and logs are cards of System (ADR 0073)
    assert 'href="/settings/api"' not in settings and 'href="/settings/logs"' not in settings
    client.post("/settings/system", headers=ORIGIN, data={
        "form": "cache", "cache": "on", "cache_size": "auto", "max_file_mb": "42"})
    assert config.load(paths.config_file).system.max_file_mb == 42
    client.post("/settings/system", headers=ORIGIN, data={
        "form": "cache", "cache": "on", "cache_size": "custom", "cache_gb": "3"})
    assert config.load(paths.config_file).system.cache_gb == 3
    client.post("/settings/system", headers=ORIGIN, data={
        "form": "cache", "cache": "on", "cache_size": "auto", "cache_gb": "3"})
    assert config.load(paths.config_file).system.cache_gb == 0


def test_api_token_lives_on_the_api_card_and_can_be_renewed(client, paths):
    from pishow.credentials import CredentialStore

    login(client)
    old = CredentialStore(paths.credentials_file).load().api_token
    page = client.get("/settings/system").text
    card = page.split('id="api"')[1].split("</details>")[0]
    assert old in card and "data-secret" in card and 'value="token"' in card
    r = client.post("/settings/system", headers=ORIGIN, data={"form": "token"},
                    follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "/settings/system?msg=token_renewed&at=api#api"
    new = CredentialStore(paths.credentials_file).load().api_token
    assert new != old
    page = client.get(r.headers["location"]).text
    assert new in page and "New API token created." in page and "data-flash" in page
    assert '<details class="card fold" id="api" open>' in page
    assert client.get("/api/v1/config", headers={"Authorization": f"Bearer {old}"}
                      ).status_code == 401
    assert client.get("/api/v1/config", headers={"Authorization": f"Bearer {new}"}
                      ).status_code == 200


def test_cache_scaling_and_jpeg_quality_settings(client, paths):
    login(client)
    page = client.get("/settings/system").text
    assert 'name="cache_scale"' in page and 'name="cache_jpeg_quality"' in page
    assert 'data-show-when="cache=on&amp;cache_scale=on"' in page
    r = client.post("/settings/system", headers=ORIGIN, data={
        "form": "cache", "cache": "on", "cache_scale": "on", "cache_jpeg_quality": "75",
        "cache_gb": "2"})
    assert r.status_code == 200
    saved = config.load(paths.config_file).system
    assert saved.cache_scale and saved.cache_jpeg_quality == 75
    r = client.post("/settings/system", headers=ORIGIN, data={
        "form": "cache", "cache": "on", "cache_jpeg_quality": "75", "cache_gb": "2"})
    assert r.status_code == 200 and not config.load(paths.config_file).system.cache_scale
    for bad in ("0", "101"):
        r = client.post("/settings/system", headers=ORIGIN, data={
            "form": "cache", "cache": "on", "cache_scale": "on", "cache_jpeg_quality": bad,
            "cache_gb": "2"})
        assert r.status_code == 422
        assert config.load(paths.config_file).system.cache_jpeg_quality == 75


def test_help_puts_expert_topics_last(client):
    page = client.get("/help", headers={"accept-language": "en"}).text
    assert page.index('class="group"') < page.index('id="security"') < page.index('id="api"')
    assert page.index('id="trouble"') < page.index('class="group"')


def test_image_url_can_disable_certificate_validation(client, paths):
    login(client)
    data = {"name": "Webcam", "url": "https://cam.example/a.jpg", "user": "",
            "password": "", "verify_tls": "on", "caption": "on"}
    r = client.post("/settings/sources/new?type=image_url", headers=ORIGIN, data=data,
                    follow_redirects=False)
    assert r.status_code == 303
    assert config.load(paths.config_file).source("webcam").verify_tls is True
    page = client.get("/settings/sources/webcam").text
    assert 'name="verify_tls"' in page and "Verify the HTTPS certificate" in page
    r = client.post("/settings/sources/webcam", headers=ORIGIN, data={
        "name": "Webcam", "url": "https://cam.example/a.jpg", "user": "",
        "password": "", "caption": "on"})
    assert r.status_code == 200
    assert config.load(paths.config_file).source("webcam").verify_tls is False


def test_connection_test_of_a_picture_address_shows_the_picture(client, paths):
    import http.server
    import threading

    body = make_jpeg(paths.data_dir / "cam.jpg", size=(640, 480)).read_bytes()

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            if self.path != "/cam.jpg":
                self.send_response(200)
                self.send_header("Content-Type", "image/jpeg")
                self.end_headers()
                self.wfile.write(b"<html>an error page</html>")
                return
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        login(client)
        client.post("/settings/sources/new?type=image_url", headers=ORIGIN, data={
            "name": "Webcam", "url": f"{base}/cam.jpg", "verify_tls": "on", "caption": "on"})
        r = client.post("/settings/sources/webcam/test", headers=ORIGIN)
        assert r.status_code == 200 and "Connection works" in r.text
        assert 'src="/settings/sources/webcam/test.jpg?at=' in r.text and "640 × 480" in r.text
        assert "top level" not in r.text
        picture = client.get("/settings/sources/webcam/test.jpg")
        assert picture.status_code == 200 and picture.content[:2] == b"\xff\xd8"
        assert picture.headers["cache-control"] == "no-store"
        # a page that claims to be a picture: no connection, the old picture is gone
        cfg = config.load(paths.config_file)
        cfg.sources = [replace(x, url=f"{base}/error") if x.id == "webcam" else x
                       for x in cfg.sources]
        config.save(cfg, paths.config_file)
        r = client.post("/settings/sources/webcam/test", headers=ORIGIN)
        assert "No connection" in r.text and "test.jpg" not in r.text
        assert client.get("/settings/sources/webcam/test.jpg").status_code == 404
        # the picture is for the admin only
        client.post("/settings/sources/webcam/test", headers=ORIGIN)
        cfg.sources = [replace(x, url=f"{base}/cam.jpg") if x.id == "webcam" else x
                       for x in cfg.sources]
        config.save(cfg, paths.config_file)
        client.post("/settings/sources/webcam/test", headers=ORIGIN)
        assert (paths.data_dir / "tests" / "webcam.jpg").is_file()
        client.post("/logout", headers=ORIGIN)
        assert client.get("/settings/sources/webcam/test.jpg",
                          follow_redirects=False).status_code in (303, 401, 403)
        login(client)
        client.post("/settings/sources/webcam/delete", headers=ORIGIN)
        assert not (paths.data_dir / "tests" / "webcam.jpg").exists()
    finally:
        server.shutdown()


def test_the_uploads_source_cannot_be_deleted(client, paths):
    """ADR 0064: it holds the uploads, the sample pictures and the Telegram photos."""
    from pishow import uploads

    login(client)
    page = client.get("/settings/sources/uploads").text
    assert "/settings/sources/uploads/delete" not in page
    r = client.post("/settings/sources/uploads/delete", headers=ORIGIN)
    assert r.status_code == 409
    core = client.app.state.core
    cfg = core.config()
    assert cfg.source(uploads.SOURCE_ID) is not None
    # a configuration without it (API, restored backup) keeps the old one
    old = cfg.source(uploads.SOURCE_ID)
    core.save_config(replace(cfg, sources=[s for s in cfg.sources if s.id != "uploads"]),
                     base=cfg)
    assert core.config().source(uploads.SOURCE_ID) == old


def test_gallery_source_settings_and_connection_test(client, paths, monkeypatch):
    from pishow import config as config_mod
    from pishow.credentials import CredentialStore
    from pishow.sources import gallery

    monkeypatch.setattr(gallery, "test", lambda src, p: (True, "0/1"))
    login(client)
    r = client.post("/settings/sources/new?type=immich", headers=ORIGIN, follow_redirects=False,
                    data={"name": "Immich", "url": "https://photos.example.org",
                          "path": "Holiday", "password": "api-key", "interval_min": "60",
                          "min_rating": "0"})
    assert r.status_code == 303
    src = config_mod.load(paths.config_file).source("immich")
    assert src is not None and src.type == "immich" and src.path == "Holiday"
    assert CredentialStore(paths.credentials_file).load().source_passwords["immich"] == "api-key"
    page = client.get("/settings/sources/immich").text
    assert 'name="password"' in page and "Immich" in page
    r = client.post("/settings/sources/immich/test", headers=ORIGIN, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].endswith("?tested=1")
    assert "Connection works" in client.get(r.headers["location"]).text
    r = client.post("/settings/sources/new?type=photoprism", headers=ORIGIN,
                    data={"name": "Prism", "url": "ftp://x", "path": "", "user": "",
                          "password": "", "interval_min": "60", "min_rating": "0"})
    assert r.status_code == 422
    assert config_mod.load(paths.config_file).source("prism") is None


def test_webcam_directory_settings_and_the_webcam_spotlight(client, paths, monkeypatch):
    """ADR 0081: a webcam directory is a source; the spotlight comes with it."""
    from pishow.server.core import Core
    from pishow.sources import webcams

    status = {"ok": True, "image_id": None, "paused": False, "display_on": True,
              "seconds_left": 12, "interval_s": 30, "image_count": 3, "can_go_back": False,
              "power_ready_in": 0, "power_pending": False, "offline_sources": []}
    monkeypatch.setattr(Core, "display", lambda self, cmd, **a: status if cmd == "status" else {})
    monkeypatch.setattr(webcams, "test", lambda src, p: (True, "0/926"))
    login(client)
    assert 'value="newest"' in client.get("/").text
    assert 'value="webcams"' not in client.get("/").text  # no directory: no spotlight
    assert "/settings/sources/new?type=webcams" in client.get("/settings/sources").text
    page = client.get("/settings/sources/new?type=webcams").text
    assert 'name="directory"' in page
    assert 'data-show-when="directory=nps|windy|trafikverket"' in page
    assert 'name="interval_h"' in page and 'value="24"' in page
    assert "Set up a webcam directory" in page
    form = {"name": "Norway", "directory": "vegvesen", "path": "E16", "interval_h": "0"}
    r = client.post("/settings/sources/new?type=webcams", headers=ORIGIN, data=form)
    assert r.status_code == 422 and "outside the permitted range" in r.text
    r = client.post("/settings/sources/new?type=webcams", headers=ORIGIN,
                    follow_redirects=False, data={**form, "interval_h": "24"})
    assert r.status_code == 303
    src = config.load(paths.config_file).source("norway")
    assert (src.type, src.directory, src.path) == ("webcams", "vegvesen", "E16")
    r = client.post("/settings/sources/norway/test", headers=ORIGIN)
    assert "Connection works" in r.text and "926 pictures" in r.text
    assert 'value="webcams"' in client.get("/").text


def test_duplicate_setting(client, paths):
    login(client)
    page = client.get("/settings/slideshow").text
    assert 'name="duplicates"' in page and "Long unseen" not in page
    form = {"interval_s": "30", "fit": "blur", "duplicates": "on", "sources": ["local"]}
    r = client.post("/settings/slideshow", headers=ORIGIN, data=form)
    assert r.status_code == 200
    cfg = config.load(paths.config_file)
    assert cfg.slideshow.duplicates


def test_cache_of_one_source_and_deleting_a_source_takes_its_pictures(client, paths,
                                                                      monkeypatch):
    login(client)
    data = {"name": "Cloud", "url": "https://example.invalid/dav", "vendor": "nextcloud",
            "user": "frame", "path": "Photo", "interval_min": "60", "max_file_mb": "30",
            "enabled": "on"}
    assert client.post("/settings/sources/new?type=webdav", headers=ORIGIN, data=data,
                       follow_redirects=False).status_code == 303
    core = client.app.state.core
    monkeypatch.setattr(core.sync, "request", lambda source_id: None)
    folder = paths.library / "cloud"
    folder.mkdir(parents=True, exist_ok=True)
    for i in range(3):
        (folder / f"{i}.jpg").write_bytes(b"x" * 1000)
        core.conn.execute(
            "INSERT INTO images (source_id, path, relpath, size, mtime, status, indexed_at, "
            "remote, cached_at) VALUES ('cloud', ?, ?, 1000, 0, 'ok', '', 1, ?)",
            (str(folder / f"{i}.jpg"), f"{i}.jpg", time.time() if i else None))
    page = client.get("/settings/sources/cloud").text
    assert "2 of 3 pictures" in page and "/settings/sources/cloud/clear_cache" in page
    assert "Cloud: 2 pictures" not in client.get("/settings/system").text  # one source only
    r = client.post("/settings/sources/cloud/clear_cache", headers=ORIGIN,
                    follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].endswith("?cleared=1")
    assert core.conn.execute("SELECT COUNT(*) FROM images WHERE cached_at IS NOT NULL"
                             ).fetchone()[0] == 0
    assert not (folder / "1.jpg").exists()
    assert core.conn.execute("SELECT COUNT(*) FROM images WHERE source_id = 'cloud'"
                             ).fetchone()[0] == 3  # the listing stays
    page = client.get("/settings/sources/cloud").text
    assert 'name="delete_files"' not in page  # no choice: the pictures always go
    (folder / "0.jpg").write_bytes(b"x")
    client.post("/settings/sources/cloud/delete", headers=ORIGIN)
    assert not folder.exists()


def test_a_source_removed_through_the_api_takes_its_pictures(client, paths):
    headers = {"Authorization": f"Bearer {token(paths)}"}
    data = {"name": "Cloud", "url": "https://example.invalid/dav", "vendor": "nextcloud",
            "user": "frame", "path": "Photo", "interval_min": "60", "max_file_mb": "30"}
    login(client)
    client.post("/settings/sources/new?type=webdav", headers=ORIGIN, data=data)
    folder = paths.library / "cloud"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "a.jpg").write_bytes(b"x")
    body = client.get("/api/v1/config", headers=headers).json()
    body["sources"] = [s for s in body["sources"] if s["id"] != "cloud"]
    assert client.put("/api/v1/config", headers=headers, json=body).status_code == 200
    assert not folder.exists()


def test_frame_name_in_title_bar_and_tab(client, paths):
    import socket

    host = socket.gethostname()
    page = client.get("/").text
    assert f'<span class="frame-name">{host}</span>' in page and f"<title>{host} ·" in page
    login(client)
    r = client.post("/settings/system", headers=ORIGIN, data={"form": "name", "name": "Wohnzimmer"})
    assert r.status_code == 200
    assert config.load(paths.config_file).system.name == "Wohnzimmer"
    page = client.get("/help").text
    assert '<span class="frame-name">Wohnzimmer</span>' in page and "<title>Wohnzimmer ·" in page
    assert client.get("/api/v1/status").json()["name"] == "Wohnzimmer"
    r = client.post("/settings/system", headers=ORIGIN, data={"form": "name", "name": "x" * 41})
    assert r.status_code == 422


def test_telegram_settings_keep_the_token_secret(client, paths, monkeypatch):
    from pishow import notify
    from pishow.credentials import CredentialStore

    login(client)
    token = "123456:" + "B" * 35
    monkeypatch.setattr(notify, "find_chats", lambda t: ["4711"])
    sent = []
    monkeypatch.setattr(notify, "send", lambda t, chats, text, **kw: sent.append((t, chats)))
    r = client.post("/settings/system", headers=ORIGIN,
                    data={"form": "notify_test", "telegram": "on", "telegram_token": token,
                          "chat_ids": ""})
    assert r.status_code == 200 and token not in r.text
    assert CredentialStore(paths.credentials_file).load().telegram_token == token
    cfg = config.load(paths.config_file)
    assert cfg.notify.telegram and cfg.notify.chat_ids == "4711"  # found by itself
    assert sent == [(token, ["4711"])]
    assert token not in client.get("/api/v1/config", headers={
        "Authorization": f"Bearer {CredentialStore(paths.credentials_file).load().api_token}"
    }).text
    # an empty field keeps the token; a wrong one is refused
    client.post("/settings/system", headers=ORIGIN,
                data={"form": "notify", "telegram": "on", "chat_ids": "4711"})
    assert CredentialStore(paths.credentials_file).load().telegram_token == token
    r = client.post("/settings/system", headers=ORIGIN,
                    data={"form": "notify", "telegram_token": "nonsense", "chat_ids": "x"})
    assert r.status_code == 422


def test_usb_drive_is_erased_only_when_confirmed(client, paths, monkeypatch):
    from pishow import usb

    login(client)
    monkeypatch.setattr(usb, "available", lambda: True)
    monkeypatch.setattr(usb, "drives", lambda: [usb.Drive("sda", 32 * 10**9, "SanDisk", "Ultra")])
    formatted = []
    monkeypatch.setattr(usb, "format_drive", lambda name: formatted.append(name))
    page = client.get("/settings/system").text
    assert "SanDisk Ultra" in page and "32 GB" in page
    r = client.post("/settings/system", headers=ORIGIN, data={"form": "usb_format", "disk": "sda"})
    assert formatted == [] and "The confirmation to erase the drive is missing." in r.text
    r = client.post("/settings/system", headers=ORIGIN,
                    data={"form": "usb_format", "disk": "sdz", "erase": "on"})
    assert formatted == []  # not a connected drive
    client.post("/settings/system", headers=ORIGIN,
                data={"form": "usb_format", "disk": "sda", "erase": "on"})
    assert formatted == ["sda"]
    assert config.load(paths.config_file).system.cache_dir == str(usb.MOUNT_POINT)


def test_slideshow_check_boxes_are_the_only_source_switch(client, paths):
    login(client)
    form = {"interval_s": "30", "order": "shuffle", "transition": "fade", "transition_s": "1",
            "fit": "blur", "mix": "pictures"}
    r = client.post("/settings/slideshow", headers=ORIGIN, data=form)
    assert r.status_code == 422 and "Check at least 1 picture source." in r.text
    assert all(s.enabled for s in config.load(paths.config_file).sources)
    cfg = config.load(paths.config_file)
    cfg.sources[0].enabled = False
    config.save(cfg, paths.config_file)
    page = client.get("/settings/slideshow").text
    assert f'value="{cfg.sources[0].id}" checked' not in page
    client.post("/settings/slideshow", headers=ORIGIN, data={**form, "sources": cfg.sources[0].id})
    assert config.load(paths.config_file).sources[0].enabled


def test_system_actions_redirect_and_errors_keep_what_was_entered(client, monkeypatch):
    from pishow import system

    login(client)
    calls = []
    monkeypatch.setattr(system, "power", lambda what: calls.append(what) or True)
    r = client.post("/settings/system", headers=ORIGIN, data={"form": "reboot"},
                    follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "/settings/system?msg=reboot_started&at=power#power"
    assert "msg=" in r.headers["location"] and calls == ["reboot"]
    page = client.get(r.headers["location"]).text  # a reload shows the result only
    assert calls == ["reboot"] and 'role="status"' in page
    assert 'id="f-name"' in client.get("/settings/system?msg=nonsense").text
    r = client.post("/settings/system", headers=ORIGIN, data={
        "form": "notify", "telegram": "on", "chat_ids": "12345", "telegram_token": "bad"})
    assert r.status_code == 422 and 'value="12345"' in r.text  # not reset to the saved value


def test_ejected_cache_drive_can_be_used_again_without_replugging(client, monkeypatch):
    from pishow import usb

    login(client)
    monkeypatch.setattr(usb, "available", lambda: True)
    monkeypatch.setattr(usb, "drives", lambda: [usb.Drive("sda", 32 * 10**9, "SanDisk", "Ultra",
                                                          is_cache=True)])
    mounted = []
    monkeypatch.setattr(usb, "mount", lambda: mounted.append(True))
    page = client.get("/settings/system").text
    assert 'value="usb_mount"' in page and "Use again" in page
    r = client.post("/settings/system", headers=ORIGIN, data={"form": "usb_mount"})
    assert mounted == [True] and "The cache uses the USB drive again." in r.text


def test_password_managers_only_see_sign_in_fields(client, tmp_path, monkeypatch):
    import re

    from pishow import wifi
    from pishow.server.forms import SOURCE_FIELDS

    st = wifi.State(available=True, device=True, connected_ssid="Heim",
                    networks=[wifi.Network("Cafe", 30, False)], saved=["Heim"])
    monkeypatch.setattr(wifi, "state", lambda: st)
    login(client)
    client.post("/settings/sources/uploads", headers=ORIGIN, files={
        "files": ("up.jpg", make_jpeg(tmp_path / "up" / "up.jpg").read_bytes(), "image/jpeg")})
    pages = ["/", "/settings", "/settings/system", "/settings/sources",
             "/settings/slideshow", "/settings/overlay", "/settings/display",
             "/settings/sources/local", "/settings/wifi", "/settings/sources/uploads",
             "/settings/cards", "/settings/cards/new", "/settings/queries/new"]
    pages += [f"/settings/sources/new?type={ty}" for ty in SOURCE_FIELDS]
    form_markers = ('autocomplete="off"', 'data-lpignore="true"', 'data-1p-ignore="true"',
                    'data-bwignore="true"', 'data-protonpass-ignore="true"',
                    'data-form-type="other"')
    field_markers = form_markers
    for url in pages:
        r = client.get(url)
        assert r.status_code == 200, url
        page = r.text
        for form in re.findall(r"<form\b[^>]*>", page):
            if form == '<form method="post" action="#security" class="form sub">':
                continue  # the password change form is a sign-in form
            for marker in form_markers:
                assert marker in form, (url, form, marker)
        for tag in re.findall(r"<(?:input|select|textarea)\b[^>]*>", page):
            if 'type="hidden"' in tag:
                continue
            if 'type="password"' in tag:
                assert url == "/settings/system", (url, tag)
                assert re.search(r'id="(current|password|password2)"', tag), (url, tag)
                continue
            for marker in field_markers:
                assert marker in tag, (url, tag, marker)
            assert re.search(r'class="[^"]*\bkeeper-ignore\b[^"]*"', tag), (url, tag)
    assert 'autocomplete="current-password"' in client.get("/login").text


def test_only_sign_in_fields_are_password_fields(client):
    """Password managers treat every form with a type="password" field as a sign-in,
    whatever autocomplete says: secrets of sources, WLANs and Telegram are text fields."""
    import re

    from pishow.server.forms import SOURCE_FIELDS

    login(client)
    pages = ["/settings/system", "/settings/wifi", "/settings/sources", "/settings/sources/local",
             "/settings/queries/new"]
    pages += [f"/settings/sources/new?type={ty}" for ty in SOURCE_FIELDS]
    sign_in = {"current", "password", "password2"}  # the password change on System
    for url in pages:
        r = client.get(url)
        assert r.status_code == 200, url
        for field in re.findall(r'<input[^>]*type="password"[^>]*>', r.text):
            assert url == "/settings/system", (url, field)
            assert re.search(r'id="([^"]+)"', field).group(1) in sign_in, field
        for field in re.findall(r'<input[^>]*class="[^"]*\bsecret\b[^"]*"[^>]*>', r.text):
            assert 'type="text"' in field and 'autocomplete="off"' in field, field
            assert 'keeper-ignore' in field, field
    secret = client.get("/settings/sources/new?type=nextcloud_share").text
    assert 'name="password" type="text" class="secret keeper-ignore"' in secret


def test_show_on_frame_is_greyed_out_with_the_reason(client, paths):
    c = client.app.state.core
    image_id = c.conn.execute("SELECT id FROM images WHERE status = 'ok'").fetchone()[0]
    login(client)
    page = client.get(f"/image/{image_id}").text
    assert 'action="/control/show"' in page and 'aria-describedby="not-shown"' not in page
    c.mark(image_id, hidden=True)
    page = client.get(f"/image/{image_id}").text
    assert 'disabled aria-describedby="not-shown"' in page and "“Show again” brings it back" in page
    c.mark(image_id, hidden=False)
    cfg = config.load(paths.config_file)
    for src in cfg.sources:
        src.enabled = False
    c.save_config(cfg)
    page = client.get(f"/image/{image_id}").text
    assert "its picture source is not in the slideshow" in page
    assert 'href="/settings/slideshow"' in page


def test_favorite_and_hide(client, paths):
    image_id = client.app.state.core.conn.execute("SELECT id FROM images").fetchone()[0]
    page = client.get(f"/image/{image_id}").text
    assert f'action="/image/{image_id}/mark"' in page and 'value="favorite"' in page
    r = client.patch(f"/api/v1/images/{image_id}", headers=ORIGIN, json={"favorite": True})
    assert r.status_code == 200 and r.json()["favorite"] is True and r.json()["hidden"] is False
    assert client.patch(f"/api/v1/images/{image_id}", headers=ORIGIN,
                        json={"favorite": "yes"}).status_code == 400
    assert client.patch("/api/v1/images/999", headers=ORIGIN,
                        json={"hidden": True}).status_code == 404
    assert 'value="unfavorite"' in client.get(f"/image/{image_id}").text
    r = client.post(f"/image/{image_id}/mark", headers=ORIGIN, data={"mark": "hide", "back": "/"},
                    follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/"
    r = client.post(f"/image/{image_id}/mark", headers=ORIGIN,
                    data={"mark": "hide", "back": "https://evil.example/"}, follow_redirects=False)
    assert r.headers["location"] == f"/image/{image_id}?msg=mark_hide"
    assert "The frame no longer shows this picture." in client.get(r.headers["location"]).text
    assert "msg_" not in client.get(f"/image/{image_id}?msg=evil").text
    assert client.post(f"/image/{image_id}/mark", headers=ORIGIN,
                       data={"mark": "x"}).status_code == 400
    # hidden: its path is a line of the word filter (ADR 0035), only once
    row = client.app.state.core.image(image_id)
    assert row["favorite"] == 1
    cfg = config.load(paths.config_file)
    assert cfg.slideshow.exclude.splitlines().count(row["relpath"]) == 1
    page = client.get(f"/image/{image_id}").text
    assert 'value="unhide"' in page and "its path is in" in page
    assert client.get(f"/api/v1/images/{image_id}").json()["hidden"] is True
    client.post(f"/image/{image_id}/mark", headers=ORIGIN, data={"mark": "unhide"})
    assert row["relpath"] not in config.load(paths.config_file).slideshow.exclude
    login(client)
    page = client.get("/settings/hidden")
    assert page.status_code == 200 and "Hide pictures" in page.text


@pytest.mark.parametrize("source", [
    {"type": "image_url", "url": "https://cam.example/a.jpg"},
    {"type": "webcams", "directory": "hpwren", "interval_min": 1440}])
def test_live_pictures_are_neither_hidden_nor_favorites(client, paths, source):
    c = client.app.state.core
    cfg = c.config()
    cfg.sources.append(config.Source(id="cam", name="Cam", **source))
    cfg.slideshow.exclude = "other"
    c.save_config(cfg)
    picture = make_jpeg(paths.data_dir / "cam.jpg")
    cur = c.conn.execute(
        "INSERT INTO images (source_id, path, relpath, size, mtime, status, indexed_at, "
        "remote, cached_at, title) VALUES ('cam', ?, 'cam.jpg', 1, 0, 'ok', '', 1, ?, "
        "'Webcam')", (str(picture), time.time()))
    image_id = cur.lastrowid
    c.conn.execute("INSERT INTO history (image_id, shown_at) VALUES (?, "
                   "'2026-01-01T00:00:00')", (image_id,))
    c.conn.commit()
    page = client.get("/").text
    start = page.index(f"/api/v1/images/{image_id}/small")
    item = page[page.rfind("<li>", 0, start):page.find("</li>", start)]
    assert 'value="hide"' not in item and 'value="favorite"' not in item
    detail = client.get(f"/image/{image_id}").text
    assert 'value="hide"' not in detail and 'value="favorite"' not in detail
    assert 'aria-describedby="not-shown"' not in detail and "cannot show" not in detail
    # API and form refuse both marks; it is never reported as hidden
    for mark, field in (("hide", "hidden"), ("favorite", "favorite")):
        r = client.patch(f"/api/v1/images/{image_id}", headers=ORIGIN, json={field: True})
        assert r.status_code == 409 and r.json()["error"] == "not_markable"
        r = client.post(f"/image/{image_id}/mark", headers=ORIGIN, data={"mark": mark})
        assert r.status_code == 409
    assert client.get(f"/api/v1/images/{image_id}").json()["hidden"] is False
    recent = client.get("/api/v1/images/recent").json()["images"]
    assert recent[0]["id"] == image_id and recent[0]["hidden"] is False
    assert config.load(paths.config_file).slideshow.exclude.splitlines() == ["other"]


def test_settings_backup_download_and_restore(client, paths):
    from pishow.credentials import CredentialStore, verify_password

    r = client.post("/settings/system/backup", headers=ORIGIN,
                    data={"action": "export_plain"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/login")
    login(client)
    c = client.app.state.core
    cfg = c.config()
    cfg.system.name, cfg.slideshow.interval_s = "Wohnzimmer", 45
    c.save_config(cfg)
    store = CredentialStore(paths.credentials_file)
    store.set_source_password("local", "foto-geheim")
    store.update(telegram_token="123456:" + "A" * 35)
    original_token = store.load().api_token
    assert 'id="backup"' in client.get("/settings/system").text
    # plain download: config only, no secrets
    r = client.post("/settings/system/backup", headers=ORIGIN,
                    data={"action": "export_plain"})
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    assert r.headers["cache-control"] == "no-store"
    plain = r.content
    assert json.loads(plain)["encrypted"] is False
    assert b"foto-geheim" not in plain and original_token.encode() not in plain
    # encrypted download: password rules and no plaintext secrets in the file
    r = client.post("/settings/system/backup", headers=ORIGIN, follow_redirects=False,
                    data={"action": "export_secrets", "password": "short",
                          "password2": "short"})
    assert r.status_code == 303 and "backup_error=password_short" in r.headers["location"]
    r = client.post("/settings/system/backup", headers=ORIGIN, follow_redirects=False,
                    data={"action": "export_secrets", "password": "backup-pass",
                          "password2": "other-pass"})
    assert r.status_code == 303 and "backup_error=password_mismatch" in r.headers["location"]
    r = client.post("/settings/system/backup", headers=ORIGIN,
                    data={"action": "export_secrets", "password": "backup-pass",
                          "password2": "backup-pass"})
    assert r.status_code == 200
    encrypted = r.content
    assert b"foto-geheim" not in encrypted and original_token.encode() not in encrypted
    # change config and secrets, then a wrong password is refused
    cfg = c.config()
    cfg.system.name, cfg.slideshow.interval_s = "Anders", 99
    c.save_config(cfg)
    store.update(admin_password=hash_password("otherpass"), api_token="other-token",
                 telegram_token="")
    assert client.get("/api/v1/config").status_code == 401
    assert client.post("/login", headers=ORIGIN, data={"password": "otherpass"},
                       follow_redirects=False).status_code == 303
    store.set_source_password("local", "weg")
    upload = {"file": ("backup.json", encrypted, "application/json")}
    r = client.post("/settings/system/backup", headers=ORIGIN, follow_redirects=False,
                    data={"action": "restore", "password": "wrong"}, files=upload)
    assert r.status_code == 303 and "backup_error=wrong_password" in r.headers["location"]
    assert config.load(paths.config_file).system.name == "Anders"
    # a plain restore brings back the config and leaves the secrets as they are
    r = client.post("/settings/system/backup", headers=ORIGIN, follow_redirects=False,
                    data={"action": "restore"},
                    files={"file": ("plain.json", plain, "application/json")})
    assert r.status_code == 303
    assert r.headers["location"] == "/settings/system?msg=backup_restored&at=backup#backup"
    restored = config.load(paths.config_file)
    assert restored.system.name == "Wohnzimmer" and restored.slideshow.interval_s == 45
    assert store.load().api_token == "other-token"
    assert store.load().source_passwords == {"local": "weg"}
    # an encrypted restore brings back the config and the secrets
    cfg = c.config()
    cfg.system.name = "Noch anders"
    c.save_config(cfg)
    r = client.post("/settings/system/backup", headers=ORIGIN, follow_redirects=False,
                    data={"action": "restore", "password": "backup-pass"}, files=upload)
    assert r.status_code == 303
    assert r.headers["location"] == "/settings/system?msg=backup_restored&at=backup#backup"
    assert config.load(paths.config_file).system.name == "Wohnzimmer"
    creds = store.load()
    assert creds.api_token == original_token
    assert creds.source_passwords == {"local": "foto-geheim"}
    assert creds.telegram_token == "123456:" + "A" * 35
    assert verify_password("secret123", creds.admin_password)
    page = client.get(r.headers["location"]).text
    assert "Settings restored." in page and 'id="backup"' in page
    # a file that is not a backup gives an error message on the page
    r = client.post("/settings/system/backup", headers=ORIGIN, follow_redirects=False,
                    data={"action": "restore"},
                    files={"file": ("x.json", b"not a backup", "application/json")})
    assert r.status_code == 303 and "backup_error=invalid_file" in r.headers["location"]
    assert "This is not a pishow settings backup file." in client.get(
        r.headers["location"]).text


def test_sources_are_sorted_by_name(client, paths):
    c = client.app.state.core
    cfg = c.config()
    cfg.sources.append(config.Source(id="zeta", name="Zeta", type="image_url",
                                     url="https://cam.example/z.jpg"))
    cfg.sources.append(config.Source(id="alpha", name="alpha", type="image_url",
                                     url="https://cam.example/a.jpg"))
    c.save_config(cfg)
    login(client)
    page = client.get("/settings/sources").text
    assert page.index(">alpha<") < page.index(">Fotos<") < page.index(">Zeta<")
    page = client.get("/settings/slideshow").text
    assert (page.index('data-source="alpha"') < page.index('data-source="local"')
            < page.index('data-source="zeta"'))
    names = [s["name"] for s in client.get(
        "/api/v1/sources", headers={"Authorization": f"Bearer {token(paths)}"}).json()["sources"]]
    assert names == ["alpha", "Fotos", "Uploads", "Zeta"]  # uploads is always there


def test_slideshow_weight_slider(client, paths):
    login(client)
    page = client.get("/settings/slideshow").text
    assert 'type="range" name="weight_local"' in page and 'data-mix-bar' in page
    assert 'width="100.0"' in page
    form = {"interval_s": "30", "order": "shuffle", "transition": "fade", "transition_s": "1",
            "fit": "blur", "weighted": "on", "new_pictures": "on",
            "weight_local": "3", "every_n_local": "0", "sources": "local"}
    assert client.post("/settings/slideshow", headers=ORIGIN, data=form).status_code == 200
    cfg = config.load(paths.config_file)
    assert cfg.source("local").weight == "more"
    assert not cfg.slideshow.favorites and cfg.slideshow.new_pictures  # switches (ADR 0073)


def test_slideshow_mix_fields_live_in_sources_card_with_reset(client, paths):
    login(client)
    page = client.get("/settings/slideshow").text
    marker = page.index('aria-labelledby="mix-label"')
    before, card = page[:marker], page[marker:]
    for name in ("weighted", "favorites", "new_pictures"):
        assert f'name="{name}"' not in before
        assert card.count(f'name="{name}" ') == 1 and 'type="checkbox"' in card
    assert 'data-mix-reset=' in card and '"weighted": false' in card
    assert '"favorites": true' in card and '"weight_step": 2' in card
    # a source that is not ticked is grey; its name leads to its settings
    assert '<a href="/settings/sources/local"><strong>' in card
    assert "Reset mixing to defaults" in card
    # picture addresses show no picture count ("1 picture" is for real folders)
    c = client.app.state.core
    cfg = c.config()
    cfg.sources.append(config.Source(id="cam", name="Webcam", type="image_url",
                                     url="https://cam.example/a.jpg"))
    c.save_config(cfg)
    assert c.indexer is not None
    cur = c.conn.execute(
        "INSERT INTO images (source_id, path, relpath, size, mtime, status, indexed_at, "
        "remote, cached_at) VALUES ('cam', ?, 'https://cam.example/a.jpg', 1, 0, 'ok', '', "
        "1, ?)", (str(paths.data_dir / "cam.jpg"), time.time()))
    assert cur.lastrowid
    c.conn.commit()
    page = client.get("/settings/slideshow").text
    start = page.index('data-source="cam"')
    item = page[start:page.index("</li>", start)]
    assert '<span class="muted">' not in item
    local = page.index('data-source="local"')
    local_item = page[local:page.index("</li>", local)]
    assert "1 picture" in local_item


def test_system_page_shows_usage_and_performance(client):
    from pishow import stats
    core = client.app.state.core
    stats.record_load(core.conn, "local", 2.0, 0.5, 1000, True)
    core.conn.execute("INSERT INTO stats (ts, cpu_pct, mem_pct, temp_c, written) "
                      "VALUES (?, 12, 40, 50, 2000000)", (int(time.time()) // 300 * 300,))
    login(client)
    page = client.get("/settings/system").text
    assert 'class="usage-bar' in page and 'id="perf"' in page
    assert page.count('<figure class="chart">') == 4 and "<title>" in page
    assert "chart-table" not in page and "Values as a table" not in page
    # every chart shows its average with the diameter sign, not the word
    assert "Ø 2.0 s" in page and "Ø 12 %" in page and "Ø 40 %" in page
    assert "per hour · total" in page and "average" not in page
    page = client.get("/settings/system?range=30d").text
    assert 'href="?range=30d#perf" aria-current="page"' in page and "per day" in page


def test_qr_field_shows_the_default_address(client, paths, monkeypatch):
    core = client.app.state.core
    real = core.display
    monkeypatch.setattr(core, "display", lambda cmd, **kw: {"ok": True,
                        "web_url": "https://192.0.2.5/"} if cmd == "status" else real(cmd, **kw))
    login(client)
    page = client.get("/settings/overlay").text
    assert 'name="qr_text"' in page and 'value="https://192.0.2.5/"' in page
    form = {"enabled": "on", "template": "{title}", "margin_pct": "3", "background_pct": "45",
            "duration_s": "0", "corner": "qr", "corner_opacity_pct": "100",
            "qr_text": "https://192.0.2.5/"}
    assert client.post("/settings/overlay", headers=ORIGIN, data=form).status_code == 200
    assert config.load(paths.config_file).overlay.qr_text == ""  # stays the default
    client.post("/settings/overlay", headers=ORIGIN, data={**form, "qr_text": "Hallo"})
    assert config.load(paths.config_file).overlay.qr_text == "Hallo"


def test_live_view_with_the_screen_off(client, monkeypatch):
    core = client.app.state.core
    image_id = core.conn.execute("SELECT id FROM images").fetchone()[0]
    status = {"ok": True, "display_on": False, "image_id": image_id, "paused": False,
              "image_count": 1, "power_ready_in": 0, "power_pending": False,
              "interval_s": 30, "seconds_left": 10, "can_go_back": False,
              "offline_sources": [], "next_image_id": None}
    monkeypatch.setattr(core, "display", lambda cmd, **kw: status if cmd == "status" else None)
    page = client.get("/").text
    assert f"/api/v1/images/{image_id}/screen" not in page  # no picture while it is off
    assert page.count('action="/control/on"') == 1  # only the big button in the frame
    assert "<span>Switch the screen on</span>" in page
    status["display_on"] = True
    page = client.get("/").text
    assert f"/api/v1/images/{image_id}/screen" in page and 'action="/control/on"' not in page


def test_check_update_stays_at_its_card_and_starts_a_due_update(client, paths, monkeypatch):
    from pishow import selfupdate, updatecheck

    core = client.app.state.core
    monkeypatch.setattr(selfupdate, "available", lambda: True)
    monkeypatch.setattr(selfupdate, "running", lambda: False)
    monkeypatch.setattr(selfupdate, "LOG", paths.data_dir / "missing.log")
    monkeypatch.setattr(updatecheck, "check_now", lambda version: None)
    woken = []
    monkeypatch.setattr(core.updater, "wake", lambda: woken.append(1))
    monkeypatch.setattr(core.updater, "due", lambda now: None)
    login(client)
    page = client.get("/settings/system").text
    assert 'action="#update"><input type="hidden" name="form" value="check_update">' in page
    page = client.post("/settings/system", headers=ORIGIN, data={"form": "check_update"}).text
    update = page[page.index('id="update"'):page.index('id="notify"')]
    assert 'class="banner ok"' in update and woken == []
    assert "data-countdown-auto" not in update
    assert 'class="banner ok"' not in page[:page.index('id="update"')]
    release = updatecheck.Release("9.9.9", "https://example.invalid")
    monkeypatch.setattr(updatecheck, "available", lambda current: release)
    monkeypatch.setattr(core.updater, "due", lambda now: object())  # in the time window
    page = client.post("/settings/system", headers=ORIGIN, data={"form": "check_update"}).text
    update = page[page.index('id="update"'):page.index('id="notify"')]
    # no immediate start: the page starts the 10 s countdown whose button cancels it
    assert woken == [] and "Update found." in update
    assert ('data-countdown="update-countdown" data-countdown-auto' in update
            and 'data-cancel="Cancel update"' in update)
    assert "data-update-running" not in update and 'class="banner ok"' in update


def test_credentials_are_read_again_when_another_process_changes_them(paths):
    store = CredentialStore(paths.credentials_file)
    store.ensure()
    first = store.load().api_token
    # another process (pishow passwd, the boot-time reset) writes the file
    CredentialStore(paths.credentials_file).update(api_token="changed-elsewhere")
    assert store.load().api_token == "changed-elsewhere" != first
    loaded = store.load()
    loaded.source_passwords["x"] = "y"  # callers may change what they got
    assert "x" not in store.load().source_passwords


def test_pages_are_compressed_pictures_are_not(client):
    login(client)
    r = client.get("/settings/system", headers={"accept-encoding": "gzip"})
    assert r.headers.get("content-encoding") == "gzip"
    r = client.get("/static/app.css", headers={"accept-encoding": "gzip"})
    assert r.headers.get("content-encoding") == "gzip"
    image_id = client.app.state.core.conn.execute("SELECT id FROM images").fetchone()[0]
    for kind in ("original", "thumb"):
        pic = client.get(f"/api/v1/images/{image_id}/{kind}", headers={"accept-encoding": "gzip"})
        assert pic.status_code == 200 and "content-encoding" not in pic.headers


def test_live_view_names_its_state_like_the_event_stream(client):
    import re

    from pishow.server.api import live_key
    page = client.get("/").text
    key = re.search(r'data-key="([0-9a-f]+)"', page).group(1)
    core = client.app.state.core
    assert key == live_key(core, {"ok": False})
    assert '<h1 class="visually-hidden">' in page


def test_bulk_actions_ask_for_a_selection(client):
    login(client)
    r = client.post("/settings/sources/uploads/remove", data={}, headers=ORIGIN)
    assert r.status_code == 200 and "Select at least 1 picture first." in r.text


def test_invalid_fields_are_marked_for_screen_readers(client):
    login(client)
    r = client.post("/settings/slideshow", data={"interval_s": "2"}, headers=ORIGIN)
    assert 'aria-invalid="true"' in r.text and 'id="e-interval_s"' in r.text
    assert 'aria-describedby="h-interval_s e-interval_s"' in r.text
    assert 'role="alert"' in r.text


def test_status_hub_waits_on_the_display_instead_of_polling():
    import asyncio
    import threading
    from types import SimpleNamespace

    from pishow.server.api import StatusHub

    class Display:
        def __init__(self):
            self.seq, self.image_id, self.calls = 1, 1, 0
            self.changed = threading.Event()

        def __call__(self, command, timeout=3.0, wait=None, wait_s=None):
            self.calls += 1
            if wait == self.seq:
                self.changed.wait(wait_s)
                self.changed.clear()
            return {"ok": True, "image_id": self.image_id, "seq": self.seq}

    display = Display()
    core = SimpleNamespace(display=display, image=lambda _id: None,
                           config=lambda: config.Config(),
                           sync=SimpleNamespace(current=None),
                           indexer=SimpleNamespace(running=False, last_finished=None))

    async def scenario():
        hub = StatusHub(core)
        hub.join()
        assert await hub.wait(-1, 3)
        first = hub.version
        assert hub.data["display"]["image_id"] == 1 and "seq" not in hub.data["display"]
        await asyncio.sleep(1.0)
        assert display.calls <= 2  # one answer, one waiting request: no polling
        display.seq, display.image_id = 2, 7
        display.changed.set()
        assert await hub.wait(first, 3)
        assert hub.data["display"]["image_id"] == 7
        core.sync.current = "nas"  # server-side state: noticed without the display
        second = hub.version
        assert await hub.wait(second, 3) and hub.data["sync"]["running"] == "nas"
        hub.leave()
        display.changed.set()

    asyncio.run(scenario())


def test_font_and_text_size_are_settings_of_the_screen_and_bold_of_each_element(client, paths):
    login(client)
    r = client.get("/settings/display")
    assert '<option value="crimson"' in r.text and 'name="bold"' not in r.text
    assert 'name="text_size_pct"' in r.text and 'name="startup_info_s"' not in r.text
    # from and until of the dimming side by side
    assert re.search(r'<div class="field-pair" data-show-when="dim_enabled=on">\s*'
                     r'<div class="field"[^>]*>\s*<div class="label-row"><label for="f-dim_from"',
                     r.text)
    r = client.post("/settings/display", headers=ORIGIN, data={
        "rotation": "0", "font": "crimson", "text_size_pct": "4.5"})
    assert r.status_code == 200
    text = config.load(paths.config_file).display
    assert (text.font, text.text_size_pct) == ("crimson", 4.5)
    # the drawing of the picture info uses them
    r = client.get("/settings/overlay")
    assert 'data-font="crimson" data-size="4.5">' in r.text and 'name="bold"' in r.text
    assert 'name="bold"' in client.get("/settings/cards").text
    client.post("/settings/cards", headers=ORIGIN, data={
        "form": "corner", "bold": "on", "margin_pct": "8", "width_pct": "30",
        "opacity_pct": "100", "background_pct": "50"})
    cfg = config.load(paths.config_file)
    assert cfg.infocard.bold and not cfg.overlay.bold
    config.save(replace(cfg, overlay=replace(cfg.overlay, bold=True)), paths.config_file)
    r = client.get("/settings/overlay")
    assert 'data-font="crimson" data-size="4.5" data-bold' in r.text
    assert "data-drag-hint hidden" in r.text
    # the browser loads the font for the drawing from the server itself
    assert client.get("/static/fonts/crimson/bold.ttf").status_code == 200
    r = client.post("/settings/display", headers=ORIGIN, data={
        "rotation": "0", "font": "papyrus"})
    assert r.status_code == 422


def test_recent_list_shows_adhoc_sessions_and_marks_their_pictures(client):
    c = client.app.state.core
    image_id = c.conn.execute("SELECT id FROM images").fetchone()[0]
    started = "2026-12-18T10:00:00.000000+00:00"
    ended = "2026-12-18T10:05:00.000000+00:00"
    session_id = c.conn.execute(
        "INSERT INTO adhoc_sessions (mode, started_at, ended_at, end_reason) "
        "VALUES ('favorites', ?, ?, 'exhausted')", (started, ended)).lastrowid
    c.conn.execute(
        "INSERT INTO history (image_id, shown_at, adhoc_session) VALUES (?, ?, ?)",
        (image_id, started, session_id))
    page = client.get("/", headers={"accept-language": "en"}).text
    recent = page[page.index('<ul class="history card">'):]
    assert "Spotlight started: Favorites" in recent
    assert "Spotlight ended: Favorites" in recent and "all pictures shown" in recent
    assert 'class="adhoc-mark"' in recent and "From a spotlight" in recent
    data = client.get("/api/v1/images/recent").json()["images"]
    assert data[0]["id"] == image_id and data[0]["adhoc"] is True


def test_logs_card_lists_events_of_the_last_30_days(client):
    from datetime import UTC, datetime, timedelta

    from pishow import logbook

    def logs():
        page = client.get("/settings/system").text
        return page.split('id="logs"')[1].split("</details>")[0]

    login(client)
    c = client.app.state.core
    assert "Signed in from testclient." in logs()
    old = (datetime.now(UTC) - timedelta(days=31)).isoformat()
    logbook.record(c.conn, "login_failed", "warn", at=old, ip="10.0.0.9")
    logbook.record(c.conn, "source_error", "error", name="Fotos", message="offline")
    card = logs()
    assert "10.0.0.9" not in card  # older than 30 days is not shown
    assert "Connection to picture source “Fotos” failed." in card and "offline" in card
    client.post("/logout", headers=ORIGIN)
    assert client.get("/settings/system", follow_redirects=False).status_code == 303
    login(client)
    assert "Signed out from" in logs()


def test_source_changes_are_logged(client, paths):
    from pishow import logbook

    login(client)
    c = client.app.state.core
    src = c.config().sources[0]
    c._sync_finished(src, "error", "timeout")
    c._sync_finished(src, "error", "timeout")
    c._sync_finished(src, "ok", "")
    rows = c.conn.execute(
        "SELECT kind, level FROM events WHERE kind LIKE 'source_%' ORDER BY id").fetchall()
    assert [(r["kind"], r["level"]) for r in rows] == [
        ("source_error", "error"), ("source_ok", "ok")]
    page = client.get("/settings/system").text
    assert "Picture source “Fotos” works again." in page
    # an entry of an older release still reads well
    logbook.record(c.conn, "mode_ended", "info", mode="newest", reason="stopped")
    logbook.record(c.conn, "update_ok", "ok", version="9.9.9")
    logbook.record(c.conn, "unknown_kind", "info")
    page = client.get("/settings/system").text
    assert "9.9.9" in page and "unknown_kind" in page


def test_hidden_pictures_page_handles_many_words(client, paths):
    login(client)
    terms = [f"Sonderwort {i:03d}" for i in range(500)]
    cfg = config.load(paths.config_file)
    cfg.slideshow.exclude = "\n".join(terms)
    config.save(cfg, paths.config_file)
    page = client.get("/settings/hidden").text
    assert "500 words or phrases" in page
    assert 'data-exclude-search' in page and 'data-count-many' in page
    assert page.count('class="exclude-item"') == 0  # the list is built in pages by JS
    assert "Sonderwort 000" in page  # the textarea still has all lines for saving
    slideshow = client.get("/settings/slideshow").text
    assert 'href="/settings/hidden"' in slideshow and "500 words or phrases" in slideshow
    r = client.post("/settings/hidden", headers=ORIGIN, follow_redirects=False,
                    data={"exclude": "\n".join([*terms, "Neu"])})
    assert r.status_code == 303
    assert config.load(paths.config_file).slideshow.exclude_terms()[-1] == "neu"
    c = client.app.state.core
    image_id = c.conn.execute("SELECT id FROM images").fetchone()[0]
    c.conn.execute("UPDATE images SET title = 'Geheimnis' WHERE id = ?", (image_id,))
    cfg = c.config()
    c.save_config(replace(cfg, slideshow=replace(cfg.slideshow, exclude="geheimnis")), base=cfg)
    page = client.get(f"/image/{image_id}").text
    assert 'href="/settings/hidden"' in page


def test_the_web_interface_is_an_installable_web_app(client, paths):
    """ADR 0066: manifest with the frame's name, PNG icons, service worker, offline page;
    all without sign-in, also when the live view needs one."""
    from PIL import Image

    from pishow.paths import PACKAGE_DIR
    from pishow.version import VERSION

    cfg = config.load(paths.config_file)
    cfg.system.name = "Wohnzimmer"
    cfg.companion.public = "off"
    config.save(cfg, paths.config_file)
    r = client.get("/manifest.webmanifest")
    assert r.status_code == 200 and r.headers["content-type"].startswith(
        "application/manifest+json")
    data = r.json()
    assert data["name"] == "pishow · Wohnzimmer" and data["short_name"] == "Wohnzimmer"
    assert data["start_url"] == "/" and data["scope"] == "/" and data["id"] == "/"
    assert data["display"] == "standalone" and data["theme_color"] == "#004225"
    for item in data["icons"]:
        file = PACKAGE_DIR / "server" / item["src"].lstrip("/").split("?")[0]
        assert file.is_file(), item["src"]
        if item["type"] == "image/png":
            with Image.open(file) as img:
                assert f"{img.width}x{img.height}" == item["sizes"]
    assert any(i["purpose"] == "maskable" for i in data["icons"])
    assert all(i["type"] == "image/png" for i in data["icons"])  # iOS cannot draw SVG
    sw = client.get("/sw.js")
    assert sw.status_code == 200 and sw.headers["content-type"].startswith("text/javascript")
    assert sw.headers["cache-control"] == "no-cache"
    assert f'"{VERSION}"' in sw.text and "__VERSION__" not in sw.text
    assert "/api/" not in sw.text  # nothing of the API is kept
    offline = client.get("/offline")
    assert offline.status_code == 200 and "Wohnzimmer cannot be reached" in offline.text
    assert "/logout" not in offline.text and "/settings" not in offline.text
    page = client.get("/login").text
    assert 'rel="manifest" href="/manifest.webmanifest"' in page
    assert 'rel="apple-touch-icon"' in page
    assert f'icons/apple-touch-icon.png?v={VERSION}"' in page  # a phone loads it again
    # where iOS and shortcuts look without reading the page
    for path in ("/apple-touch-icon.png", "/apple-touch-icon-precomposed.png", "/favicon.ico"):
        icon = client.get(path)
        assert icon.status_code == 200 and icon.headers["content-type"] == "image/png", path


def test_the_service_worker_needs_a_trusted_certificate(paths):
    """ADR 0068: with the self-signed certificate the page removes the worker; with an
    uploaded one (and over plain HTTP, only on localhost) it registers it."""
    from pishow.server import tls

    app = create_app(paths, https_port=8443)
    with TestClient(app, base_url="https://pi.test:8443") as c:
        assert 'data-sw="off"' in c.get("/login").text
        assert 'data-sw="off"' in c.get("/offline").text  # the old worker's escape
        tls.custom_marker(paths).parent.mkdir(parents=True, exist_ok=True)
        off = c.get("/sw.js")  # ADR 0070: a worker that removes the old one
        assert off.status_code == 200 and "unregister()" in off.text
        assert "addEventListener(\"fetch\"" not in off.text
        tls.custom_marker(paths).touch()
        assert 'data-sw="on"' in c.get("/login").text
        assert "unregister()" not in c.get("/sw.js").text
    with TestClient(create_app(paths)) as c:
        assert 'data-sw="on"' in c.get("/help").text


def test_factory_reset_only_after_a_backup(client, paths, monkeypatch):
    """ADR 0074: the server leaves a mark and restarts; the reset runs at the next start."""
    from pishow import factory
    from pishow.server import web

    restarts = []
    monkeypatch.setattr(web, "_factory_restart", lambda: restarts.append(True))
    login(client)
    page = client.get("/settings/system").text
    card = page.split('id="power"')[1]
    assert 'data-needs-backup disabled' in card and "data-backup-hint>" in card
    assert 'data-countdown="reset-countdown"' in card and "Delete all settings" in card
    r = client.post("/settings/system", headers=ORIGIN, data={"form": "factory_reset"},
                    follow_redirects=False)
    assert r.headers["location"] == "/settings/system?msg=factory_reset_failed&at=power#power"
    assert not factory.mark(paths).exists() and restarts == []
    assert client.post("/settings/system/backup", headers=ORIGIN,
                       data={"action": "export_plain"}).status_code == 200
    page = client.get("/settings/system").text
    assert "data-needs-backup>" in page and "data-backup-hint hidden" in page
    r = client.post("/settings/system", headers=ORIGIN, data={"form": "factory_reset"},
                    follow_redirects=False)
    assert r.headers["location"] == "/settings/system?msg=factory_reset_started&at=power#power"
    for _ in range(100):  # the restart runs in a thread
        if restarts:
            break
        time.sleep(0.01)
    assert factory.mark(paths).exists() and restarts == [True]


def test_writes_to_the_sd_card_are_judged(client, monkeypatch):
    from pishow import stats, system

    login(client)
    monkeypatch.setattr(system, "info", lambda data_dir: {"hostname": "pi", "uptime_s": 60,
                                                          "disk_written": 10**9})
    page = client.get("/settings/system").text
    assert "Writes to the SD card" in page and "Measuring" in page  # too short to judge
    c = client.app.state.core
    now = int(time.time())
    for i in range(12 * 6):  # 6 hours of samples, 10 MB each: 2.8 GB a day
        c.conn.execute("INSERT INTO stats (ts, written) VALUES (?, ?)",
                       (now - i * stats.SAMPLE_S, 10 * 1024**2))
    c.conn.commit()
    page = client.get("/settings/system").text
    row = page.split("Writes to the SD card")[1].split("</dd>")[0]
    assert 'badge warn' in row and "High" in row and "2.8 GB" in row
    c.conn.execute("UPDATE stats SET written = ?", (1024**2,))
    c.conn.commit()
    row = client.get("/settings/system").text.split("Writes to the SD card")[1].split("</dd>")[0]
    assert 'badge ok' in row and "Normal" in row


def test_picture_sources_show_one_state(client, paths, monkeypatch):
    from pishow.server.core import Core

    offline = []
    monkeypatch.setattr(Core, "display", lambda self, cmd, **a: {"offline_sources": offline})
    login(client)
    page = client.get("/settings/sources").text
    # fine: only the icon, named "OK"; a problem keeps its word (ADR 0078)
    assert '<span class="end"><span class="badge ok alone" title="OK"><svg' in page
    assert '<span class="dot">' not in page
    offline.append("local")
    page = client.get("/settings/sources").text
    assert "badge err" in page and "Error" in page
    # every kind of source in one closed card
    assert '<details class="card fold">' in page and "?type=photoprism" in page


def test_wifi_status_only_without_a_saved_connection(client, monkeypatch):
    from pishow import wifi

    st = wifi.State(available=True, device=True, connected_ssid="Heim", saved=["Heim"])
    monkeypatch.setattr(wifi, "state", lambda: st)
    login(client)
    page = client.get("/settings/wifi").text
    assert "<h2>Status</h2>" not in page  # the saved networks mark the connected one
    fallback = page.index('value="fallback"')
    assert page.rindex("<form") == page.rindex("<form", 0, fallback)  # the setup network last
    st.connected_ssid = "Nachbar"
    assert "<h2>Status</h2>" in client.get("/settings/wifi").text


def test_start_keeps_a_config_that_does_not_parse(paths, monkeypatch):
    """A typo in a hand-edited config.toml must not cost the configuration: the server
    starts on defaults but writes nothing over the file."""
    monkeypatch.setenv("PISHOW_UPDATE_CHECK", "false")
    text = '[[sources]]\nid = "nas"\ntype = "local"\npath = "/srv/a\n'  # missing quote
    paths.config_file.parent.mkdir(parents=True, exist_ok=True)
    paths.config_file.write_text(text)
    app = create_app(paths)
    assert app.state.core.config().sources == []
    assert paths.config_file.read_text() == text


def test_a_sandboxed_page_cannot_control_the_frame(client):
    """Browsers send Origin: null from sandboxed frames; no cookie comes along
    (SameSite=strict), so this looked like a script without Origin."""
    r = client.post("/control/off", headers={"origin": "null"})
    assert r.status_code == 403


def test_control_routes_take_only_small_bodies(client):
    r = client.post("/api/v1/slideshow/show", headers=ORIGIN, content=b"x" * 20_000)
    assert r.status_code == 413
    r = client.post("/control/mode", headers=ORIGIN, files={"f": ("a", b"x" * 20_000)})
    assert r.status_code == 413
    r = client.post("/api/v1/slideshow/show", headers=ORIGIN, json={"id": 999})
    assert r.status_code == 404


def test_a_locked_client_writes_one_logbook_line(client, paths, monkeypatch):
    from pishow.server import web

    async def no_wait(_s):
        return None

    monkeypatch.setattr(web.asyncio, "sleep", no_wait)
    for _ in range(web.LOGIN_MAX_FAILURES + 5):
        client.post("/login", data={"password": "wrong"}, headers=ORIGIN)
    conn = client.app.state.core.conn
    kinds = [r[0] for r in conn.execute("SELECT kind FROM events")]
    assert kinds.count("login_failed") == web.LOGIN_MAX_FAILURES
    assert kinds.count("login_locked") == 1


def test_less_tested_source_types_are_marked_experimental(client):
    login(client)
    page = client.get("/settings/sources").text
    assert page.count('class="experimental"') == len(config.EXPERIMENTAL_TYPES)
    assert 'class="experimental"' in client.get("/settings/sources/new?type=immich").text
    assert 'class="experimental"' not in client.get("/settings/sources/new?type=webdav").text



def test_sftp_page_shows_the_host_key_and_can_trust_a_new_one(client, paths, monkeypatch):
    from pishow.sources import hostkeys, rclone

    cfg = config.load(paths.config_file)
    src = config.Source(id="nas", name="NAS", type="sftp", host="nas.example", enabled=False)
    config.save(replace(cfg, sources=[*cfg.sources, src]), paths.config_file)
    monkeypatch.setattr(client.app.state.core.sync, "write_rclone_config", lambda: None)
    monkeypatch.setattr(hostkeys, "_scan", lambda host, port: [("ssh-ed25519", "QUJD")])
    monkeypatch.setattr(rclone, "test_command", lambda src, conf: ["true"])
    login(client)
    assert "/settings/sources/nas/host_key" not in client.get("/settings/sources/nas").text
    client.post("/settings/sources/nas/test", headers=ORIGIN)
    page = client.get("/settings/sources/nas").text
    assert "/settings/sources/nas/host_key" in page and "SHA256:tdQEXD9G" in page
    monkeypatch.setattr(hostkeys, "_scan", lambda host, port: [("ssh-ed25519", "REVG")])
    client.post("/settings/sources/nas/test", headers=ORIGIN)  # a test keeps the old key
    assert "SHA256:tdQEXD9G" in client.get("/settings/sources/nas").text
    r = client.post("/settings/sources/nas/host_key", headers=ORIGIN, follow_redirects=False)
    assert r.status_code == 303
    assert "SHA256:tdQEXD9G" not in client.get("/settings/sources/nas").text
    assert client.post("/settings/sources/uploads/host_key", headers=ORIGIN).status_code == 404


def test_the_sources_come_first_in_the_slideshow_settings(client):
    login(client)
    page = client.get("/settings/slideshow").text
    assert page.index('id="mix-label"') < page.index('name="interval_s"') \
        < page.index('href="/settings/hidden"')


@pytest.mark.parametrize("strict", [False, True])
def test_bold_text_of_the_screen_moves_to_both_elements(strict):
    cfg = config.from_dict({"display": {"bold": True, "font": "arvo"},
                            "overlay": {"margin_pct": 5}}, strict=strict)
    assert cfg.overlay.bold and cfg.infocard.bold
    assert (cfg.display.font, cfg.overlay.margin_pct) == ("arvo", 5)
    assert "bold" not in cfg.to_dict()["display"]
    assert not config.from_dict({"display": {"bold": True}, "overlay": {"bold": False}},
                                strict=strict).overlay.bold


def test_missing_pictures_load_two_at_a_time(client, tmp_path, monkeypatch):
    """ADR 0088: many requests must not start as many downloads."""
    import threading
    from concurrent.futures import ThreadPoolExecutor

    from pishow.server import api

    c = client.app.state.core
    image = make_jpeg(tmp_path / "loaded.jpg")
    row = c.conn.execute("SELECT id FROM images").fetchone()
    c.conn.execute("UPDATE images SET remote = 1, path = ? WHERE id = ?",
                   (str(tmp_path / "missing.jpg"), row["id"]))
    for kind in api.PREVIEW_KINDS.values():
        api.preview_path(c.paths, row["id"], kind).unlink(missing_ok=True)
    guard, running, most = threading.Lock(), 0, 0

    def load(*_):
        nonlocal running, most
        with guard:
            running += 1
            most = max(most, running)
        time.sleep(0.05)
        with guard:
            running -= 1
        return image

    monkeypatch.setattr(api, "_load", load)
    with ThreadPoolExecutor(6) as pool:
        codes = list(pool.map(
            lambda _: client.get(f"/api/v1/images/{row['id']}/preview").status_code, range(6)))
    assert codes == [200] * 6 and 1 <= most <= 2


def test_source_page_follows_a_running_sync(client, paths):
    c = client.app.state.core
    cfg = c.config()
    share = config.Source(id="nc", name="NC", type="nextcloud_share",
                          url="https://cloud.invalid/s/abc")
    c.sync.stop()  # no real sync in this test
    c.save_config(replace(cfg, sources=[*cfg.sources, share]))
    assert client.get("/api/v1/sources/nc/sync").status_code == 401
    login(client)
    c.conn.execute("DELETE FROM sync_runs WHERE source_id = 'nc'")
    c.conn.execute("INSERT INTO sync_runs (source_id, started_at, status) "
                   "VALUES ('nc', '2026-12-25T15:00:00+00:00', 'running')")
    c.sync.current = "nc"
    (paths.sync_logs / "nc.log").write_text("one\ntwo\n")
    page = client.get("/settings/sources/nc").text
    assert 'data-sync-running="/api/v1/sources/nc/sync"' in page
    state = client.get("/api/v1/sources/nc/sync").json()
    assert state["syncing"] and state["log"] == ["one", "two"]
    assert state["last_sync"]["status"] == "running"
    c.sync.current = None
    c.sync.queued.clear()
    c.sync.requested.clear()
    assert not client.get("/api/v1/sources/nc/sync").json()["syncing"]
    assert "data-sync-running" not in client.get("/settings/sources/nc").text
