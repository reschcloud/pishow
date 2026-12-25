# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""SyncManager with a stand-in for rclone (a short Python process)."""

import os
import sys
import threading
import time
import urllib.request
import zipfile
from pathlib import Path

import pytest

from pishow import config, db
from pishow.credentials import CredentialStore
from pishow.indexer import Indexer
from pishow.sources import download, rclone, sync

from .conftest import make_jpeg

# a full copy (Dropbox link); remote folders use the cache (see test_cache.py)
SRC = config.Source(id="cloud", name="Cloud", type="dropbox_link",
                    url="https://www.dropbox.com/scl/fo/abc/xyz?rlkey=1")


def test_picture_redirects_keep_credentials_only_on_the_same_origin():
    handler = download._PictureRedirect()
    request = urllib.request.Request("https://camera.invalid/picture.jpg",
                                     headers={"Authorization": "Basic test", "If-None-Match": "x"})
    same = handler.redirect_request(request, None, 302, "", {},
                                    "https://camera.invalid:443/current.jpg")
    assert same.get_header("Authorization") == "Basic test"
    other = handler.redirect_request(request, None, 302, "", {}, "https://cdn.invalid/current.jpg")
    assert other.get_header("Authorization") is None
    assert other.get_header("If-none-match") is None
    assert handler.redirect_request(request, None, 302, "", {},
                                    "http://camera.invalid/current.jpg") is None


def test_dropbox_unzip_respects_the_total_budget(tmp_path):
    archive = tmp_path / "photos.zip"
    dest = tmp_path / "photos"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("first.jpg", b"1" * 100)
        zf.writestr("second.jpg", b"2" * 100)
    with pytest.raises(download.DownloadError, match="library_full"):
        download._unzip(archive, dest, max_file=100, budget=150)
    assert not dest.exists()  # no picture was replaced before the budget check


@pytest.fixture
def manager(paths, monkeypatch):
    cfg = config.Config(sources=[SRC])
    store = CredentialStore(paths.credentials_file)
    store.ensure()
    monkeypatch.setattr(sync.SyncManager, "write_rclone_config", lambda self: None)
    conn = db.open_db(paths.database)
    m = sync.SyncManager(paths, conn, Indexer(paths, db.connect(paths.database)), store,
                         lambda: cfg)
    return m


def fake_rclone(monkeypatch, script):
    monkeypatch.setattr(rclone, "sync_command",
                        lambda *a, **k: [sys.executable, "-c", script])


def test_reset_drops_the_old_copy(manager, paths, monkeypatch):
    old = make_jpeg(paths.library / "cloud" / "2012" / "old.jpg")
    fake_rclone(monkeypatch, "pass")
    manager._sync(SRC)
    assert old.exists()  # a normal sync keeps the copy
    manager.reset("cloud")
    manager._sync(SRC)
    assert not old.exists() and (paths.library / "cloud").is_dir()
    assert manager.last_run("cloud")["status"] == "ok"


def test_pictures_show_while_a_long_sync_runs(manager, paths, monkeypatch):
    monkeypatch.setattr(sync, "INDEX_DURING_SYNC_S", 0.3)
    done = make_jpeg(paths.data_dir / "staging" / "done.jpg")
    old = time.time() - 3600
    os.utime(done, (old, old))
    dest = paths.library / "cloud"
    # copies one finished picture (old mtime, as rclone sets it) and writes another one
    fake_rclone(monkeypatch, f"""
import os, shutil, time
shutil.copy2({str(done)!r}, {str(dest / "done.jpg")!r})
with open({str(dest / "writing.jpg")!r}, "wb") as fh:
    for _ in range(15):  # still writing, as rclone does with a large file
        fh.write(b"\\xff\\xd8 part")
        fh.flush()
        time.sleep(0.1)
""")
    manager._sync(SRC)
    paths_indexed = {r["path"] for r in manager.conn.execute("SELECT path FROM images")}
    assert str(dest / "done.jpg") in paths_indexed
    assert str(dest / "writing.jpg") not in paths_indexed  # still being written


def test_cancel_marks_the_run(manager, monkeypatch):
    fake_rclone(monkeypatch, "import time; time.sleep(30)")
    worker = threading.Thread(target=manager._sync, args=(SRC,))
    worker.start()
    for _ in range(100):
        if manager._process is not None:
            break
        time.sleep(0.05)
    manager.reset("cloud")
    worker.join(10)
    run = manager.last_run("cloud")
    assert run["status"] == "error" and run["message"] == "cancelled"
    assert "cloud" in manager.reset_ids  # the next sync starts with an empty copy


def test_nextcloud_share_link_becomes_a_read_only_webdav_remote():
    src = config.Source(id="nc", name="NC", type="nextcloud_share",
                        url="https://cloud.example.org/nc/index.php/s/AbC123")
    config.validate_source(src, set())
    assert rclone.remote_section(src, None) == {
        "type": "webdav", "url": "https://cloud.example.org/nc/public.php/webdav/",
        "vendor": "other", "user": "AbC123"}
    bad = config.Source(id="nc", name="NC", type="nextcloud_share",
                        url="https://cloud.example.org/remote.php/dav/files/me")
    with pytest.raises(config.ConfigError):
        config.validate_source(bad, set())


def test_dropbox_links_and_the_zip_copy(tmp_path, monkeypatch):
    import zipfile

    from pishow.sources import download

    assert download.dropbox_url("https://www.dropbox.com/scl/fo/abc/def?rlkey=x&dl=0") == (
        "https://www.dropbox.com/scl/fo/abc/def?rlkey=x&dl=1")
    assert download.dropbox_url("http://www.dropbox.com/s/abc/x.jpg") is None
    assert download.dropbox_url("https://evil.example/s/abc") is None

    def zipped(names):
        archive = tmp_path / "in.zip"
        with zipfile.ZipFile(archive, "w") as zf:
            for name in names:
                zf.writestr(name, make_jpeg(tmp_path / "src.jpg").read_bytes())
        return archive

    dest = tmp_path / "copy"
    archive = zipped(["/Urlaub/a.jpg", "b.JPG", "notes.txt", "../evil.jpg", ".hidden/c.jpg"])
    monkeypatch.setattr(download, "fetch", lambda *a: (archive, "application/zip", "x.zip"))
    url = "https://www.dropbox.com/scl/fo/abc/def?rlkey=x"
    assert download.sync(url, dest, True, 20, 100, None) == 2
    assert sorted(download._local_files(dest)) == ["Urlaub/a.jpg", "b.JPG"]
    assert not (tmp_path / "evil.jpg").exists()
    archive = zipped(["b.JPG"])
    with zipfile.ZipFile(archive) as zf:  # same file again: not written a second time
        info = zf.getinfo("b.JPG")
    os.utime(dest / "b.JPG", (time.mktime((*info.date_time, 0, 0, -1)),) * 2)
    before = (dest / "b.JPG").stat().st_mtime_ns
    monkeypatch.setattr(download, "fetch", lambda *a: (archive, "application/zip", "x.zip"))
    download.sync(url, dest, True, 20, 100, None)
    assert sorted(download._local_files(dest)) == ["b.JPG"]  # mirror: a.jpg is gone
    assert (dest / "b.JPG").stat().st_mtime_ns == before
    archive = zipped([])
    monkeypatch.setattr(download, "fetch", lambda *a: (archive, "application/zip", "x.zip"))
    with pytest.raises(download.DownloadError):
        download.sync(url, dest, True, 0, 100, None)  # emptied folder: refuses to delete
    assert (dest / "b.JPG").exists()
    src = config.Source(id="db", name="DB", type="dropbox_link", url=url)
    cmd = rclone.sync_command(src, tmp_path / "r.conf", dest, 10, None)
    assert cmd[1:3] == ["-m", "pishow.sources.download"] and "--mirror" in cmd


def test_picture_address_is_asked_just_when_it_is_needed(paths):
    """A small web server plays a webcam (ADR 0033): one row, no sync, conditional asks."""
    import http.server

    from pishow import cache, db
    from pishow.credentials import CredentialStore

    pics = {"/cam.jpg": make_jpeg(paths.data_dir / "1.jpg").read_bytes()}
    asked = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            asked.append((self.path, self.headers.get("Authorization"),
                          self.headers.get("If-None-Match")))
            if not self.headers.get("Authorization"):  # the password only when asked
                self.send_response(401)
                self.send_header("WWW-Authenticate", 'Basic realm="cam"')
                self.end_headers()
                return
            body = pics.get(self.path)
            if body is None:
                self.send_response(404)
                self.end_headers()
                return
            if self.headers.get("If-None-Match") == f'"{len(body)}"':
                self.send_response(304)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("ETag", f'"{len(body)}"')
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    src = config.Source(id="cam", name="Cam", type="image_url", url=f"{base}/cam.jpg",
                        user="u")
    cfg = config.Config(sources=[src])
    CredentialStore(paths.credentials_file).set_source_password("cam", "p")
    conn = db.open_db(paths.database)
    try:
        assert src.on_demand and not src.synced
        cache.ensure_address_row(conn, paths, cfg, src)
        cache.ensure_address_row(conn, paths, cfg, src)
        rows = conn.execute("SELECT * FROM images WHERE source_id = 'cam'").fetchall()
        assert len(rows) == 1 and rows[0]["remote"] == 1 and rows[0]["cached_at"] is None
        path = cache.fetch(conn, paths, cfg, rows[0], screen=(64, 48))
        assert path.is_file() and asked[0][1] is None and asked[-1][2] is None
        assert asked[-1][1].startswith("Basic ") and len(asked) == 2
        row = conn.execute("SELECT * FROM images WHERE id = ?", (rows[0]["id"],)).fetchone()
        assert row["cached_at"] and row["taken_at"]
        # asked again every time; Basic worked, so it goes along at once (ADR 0063);
        # unchanged (304): the copy stays
        before = path.stat().st_mtime_ns
        assert cache.fetch(conn, paths, cfg, row, screen=(64, 48)) == path
        assert len(asked) == 3 and asked[-1][1].startswith("Basic ")
        assert asked[-1][2] is not None
        assert path.stat().st_mtime_ns == before
        # changed: the copy is replaced
        pics["/cam.jpg"] = make_jpeg(paths.data_dir / "2.jpg", size=(80, 60),
                                     color=(10, 10, 10)).read_bytes()
        cache.fetch(conn, paths, cfg, row, screen=(80, 60))
        assert conn.execute("SELECT width FROM images WHERE id = ?",
                            (row["id"],)).fetchone()[0] == 80
        # an address that does not answer with a picture: skipped as offline
        gone = config.Source(id="cam", name="Cam", type="image_url", url=f"{base}/missing.jpg")
        with pytest.raises(cache.FetchError) as err:
            cache.fetch(conn, paths, config.Config(sources=[gone]), row)
        assert err.value.offline
    finally:
        server.shutdown()
    config.validate_source(src, set())
    with pytest.raises(config.ConfigError):
        config.validate_source(config.Source(id="x", type="image_url", url="ftp://x/a.jpg"), set())
    with pytest.raises(config.ConfigError):
        config.validate_source(config.Source(id="y", type="webdav", url="https://x",
                                             interval_min=1), set())


def test_picture_address_signs_in_with_digest(tmp_path):
    """Axis cameras accept only Digest (ADR 0063): answer the challenge, never send Basic."""
    import hashlib
    import http.server
    import re

    body = make_jpeg(tmp_path / "1.jpg").read_bytes()
    seen = []

    def md5(text):
        return hashlib.md5(text.encode()).hexdigest()  # noqa: S324 (the scheme needs it)

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            auth = self.headers.get("Authorization") or ""
            seen.append(auth.split(" ")[0])
            fields = dict(re.findall(r'(\w+)="?([^",]*)"?', auth[7:]))
            good = False
            if auth.startswith("Digest ") and fields.get("username") == "viewer":
                ha1 = md5("viewer:cam:secret")
                ha2 = md5(f"GET:{fields['uri']}")
                good = fields.get("response") == md5(
                    f"{ha1}:{fields['nonce']}:{fields['nc']}:{fields['cnonce']}:auth:{ha2}")
            if not good:
                self.send_response(401)
                self.send_header("WWW-Authenticate",
                                 'Digest realm="cam", nonce="abc123", algorithm=MD5, qop="auth"')
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}/axis-cgi/jpg/image.cgi"
    try:
        assert download.test_image(url, "viewer", "secret") == (True, "")
        seen.clear()
        assert download.test_image(url, "viewer", "wrong") == (False, "HTTP 401")
        assert seen == ["", "Digest"]  # one try, so that the camera does not lock it out
        assert download.test_image(url) == (False, "HTTP 401")
        state: dict = {}
        seen.clear()
        got = download.fetch_image(url, tmp_path, state, 10**6, "viewer", "secret")
        assert got is not None and got.read_bytes() == body
        assert seen == ["", "Digest"] and state["auth"] == ""
        download.fetch_image(url, tmp_path, state, 10**6, "viewer", "secret")
        assert "Basic" not in seen  # Digest needs a fresh challenge every time
    finally:
        server.shutdown()


def test_picture_address_can_disable_tls_verification(monkeypatch):
    import ssl

    assert download._ssl_context(True) is None
    context = download._ssl_context(False)
    assert context.verify_mode == ssl.CERT_NONE and not context.check_hostname
    calls = []
    monkeypatch.setattr(download, "test_image",
                        lambda *a, **k: calls.append((a, k)) or (True, ""))
    src = config.Source(id="cam", name="Cam", type="image_url",
                        url="https://cam.example/a.jpg", verify_tls=False)
    assert rclone.run_test(src, Path("unused.conf")) == (True, "")
    assert calls[-1][1]["verify_tls"] is False


def test_a_failed_sync_is_tried_again_soon_then_less_often(paths):
    from datetime import datetime, timedelta

    from pishow import config, db
    from pishow.credentials import CredentialStore
    from pishow.indexer import Indexer
    from pishow.sources.sync import RETRY_MIN, SyncManager

    src = config.Source(id="nc", name="NC", type="webdav", url="https://x.invalid",
                        interval_min=60)
    conn = db.open_db(paths.database)
    store = CredentialStore(paths.credentials_file)
    store.ensure()
    manager = SyncManager(paths, conn, Indexer(paths, db.connect(paths.database)), store,
                          lambda: config.Config(sources=[src]))
    start = datetime(2026, 1, 1, 8, 0)

    def run(status):
        conn.execute("INSERT INTO sync_runs (source_id, started_at, status) VALUES (?, ?, ?)",
                     ("nc", start.isoformat(), status))

    run("ok")
    assert manager.next_due(src) == start + timedelta(minutes=60)
    for n in range(1, 6):
        run("error")
        wanted = RETRY_MIN[min(n, len(RETRY_MIN)) - 1]
        assert manager.next_due(src) == start + timedelta(minutes=wanted)


def test_rclone_config_is_written_only_when_it_changes(paths, monkeypatch):
    src = config.Source(id="nc", name="NC", type="webdav", url="https://x.invalid")
    cfg = config.Config(sources=[src])
    store = CredentialStore(paths.credentials_file)
    store.ensure()
    writes = []
    monkeypatch.setattr(rclone, "write_config", lambda c, p, dest: (
        writes.append(dict(p)), dest.write_text("x")))
    m = sync.SyncManager(paths, db.open_db(paths.database),
                         Indexer(paths, db.connect(paths.database)), store, lambda: cfg)
    m.write_rclone_config()
    m.write_rclone_config()  # every listing: no new file, no rclone obscure
    assert len(writes) == 1
    cfg.sources[0] = config.Source(id="nc", name="NC", type="webdav", url="https://y.invalid")
    m.write_rclone_config()
    assert len(writes) == 2
    paths.rclone_config.unlink()
    m.write_rclone_config()
    assert len(writes) == 3


def test_an_unexpected_error_still_ends_the_run(manager, monkeypatch):
    monkeypatch.setattr(rclone, "sync_command",
                        lambda *a, **k: (_ for _ in ()).throw(KeyError("odd")))
    manager._sync(SRC)
    row = manager.last_run(SRC.id)
    assert row["status"] == "error" and row["message"] == "KeyError"


def test_a_sync_is_active_from_the_request_to_its_result(manager, monkeypatch):
    """The page of a source follows the sync: "ended" must come with the result."""
    fake_rclone(monkeypatch, "pass")
    assert manager.active(SRC)  # never synced: it starts soon
    manager._sync(SRC)
    assert not manager.active(SRC)
    manager.request(SRC.id)
    assert manager.active(SRC)
    assert [s.id for s in manager._due(manager.get_config())] == [SRC.id]
    assert manager.active(SRC)  # its turn comes
    seen = []
    manager.on_finish = lambda *_: seen.append(
        (manager.active(SRC), manager.last_run(SRC.id)["status"]))
    manager._sync(SRC)
    assert seen == [(True, "ok")]
