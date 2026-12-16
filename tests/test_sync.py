# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""SyncManager with a stand-in for rclone (a short Python process)."""

import os
import sys
import threading
import time

import pytest

from pishow import config, db
from pishow.credentials import CredentialStore
from pishow.indexer import Indexer
from pishow.sources import rclone, sync

from .conftest import make_jpeg

# a full copy (Dropbox link); remote folders use the cache (see test_cache.py)
SRC = config.Source(id="cloud", name="Cloud", type="dropbox_link",
                    url="https://www.dropbox.com/scl/fo/abc/xyz?rlkey=1")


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


def test_picture_addresses(tmp_path):
    """A small web server: a webcam that changes, one that does not, one that fails."""
    import http.server

    from pishow.sources import download

    pics = {"/cam.jpg": make_jpeg(tmp_path / "1.jpg").read_bytes()}
    seen_auth = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            seen_auth.append(self.headers.get("Authorization"))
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
    dest = tmp_path / "copy"
    try:
        urls = [f"{base}/cam.jpg", f"{base}/missing.jpg"]
        assert download.sync_images(urls, dest, 0, 0, 10, "u", "p", now=1000.0) == 1
        first = sorted(p.name for p in dest.iterdir() if p.name.startswith("cam-"))
        assert len(first) == 1 and first[0].startswith(download.url_key(urls[0]))
        assert seen_auth[0].startswith("Basic ")
        # unchanged (304): nothing new
        assert download.sync_images(urls[:1], dest, 0, 0, 10) == 0
        assert sorted(p.name for p in dest.iterdir() if p.name.startswith("cam-")) == first
        # changed: the new one replaces the old one (keep 0)
        changed = make_jpeg(tmp_path / "2.jpg", size=(80, 60), color=(10, 10, 10))
        pics["/cam.jpg"] = changed.read_bytes()
        download.sync_images(urls[:1], dest, 0, 0, 10)
        now = sorted(p.name for p in dest.iterdir() if p.name.startswith("cam-"))
        assert len(now) == 1 and now != first
        # too old: dropped
        download.sync_images(urls[:1], dest, 0, 1, 10, now=time.time() + 120)
        assert not [p for p in dest.iterdir() if p.name.startswith("cam-")]
        # an address that delivers no picture
        pics["/page.html"] = b"<html></html>"
        assert download.sync_images([f"{base}/page.html"], dest, 0, 0, 10) == 1
    finally:
        server.shutdown()
    src = config.Source(id="cam", name="Cam", type="image_url", user="u", keep=5,
                        urls=f"{base}/a.jpg\n\n{base}/b.jpg")
    cmd = rclone.sync_command(src, tmp_path / "r.conf", dest, 0, None)
    assert cmd[3:5] == ["images", str(dest)] and cmd.count("--url") == 2
    assert "--source-id" in cmd and "p" not in cmd  # the password is never on the command line
    config.validate_source(src, set())
    with pytest.raises(config.ConfigError):
        config.validate_source(config.Source(id="x", type="image_url", urls="ftp://x/a.jpg"), set())
    with pytest.raises(config.ConfigError):
        config.validate_source(config.Source(id="y", type="webdav", url="https://x",
                                             interval_min=1), set())
