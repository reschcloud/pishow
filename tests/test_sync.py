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

SRC = config.Source(id="cloud", name="Cloud", type="webdav", url="https://example.invalid/dav")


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
