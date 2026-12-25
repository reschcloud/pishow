# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""Picture cache of remote folders (ADR 0018) with a stand-in for rclone."""

import json
import os
import sys

import pytest

from pishow import cache, config, db
from pishow.indexer import preview_path
from pishow.playlist import load_candidates
from pishow.sources import rclone

from .conftest import make_jpeg

SRC = config.Source(id="cloud", name="Cloud", type="webdav", url="https://example.invalid/dav")


@pytest.fixture
def remote(tmp_path, monkeypatch):
    """A folder that plays the remote server; ``rclone cat src-cloud:<rel>`` reads it."""
    folder = tmp_path / "remote"
    folder.mkdir()
    script = tmp_path / "rclone"
    script.write_text(f"""#!{sys.executable}
import sys, pathlib
args = sys.argv[1:]
if args[0] == "cat":
    rel = args[1].split(":", 1)[1]
    p = pathlib.Path({str(folder)!r}) / rel
    if (pathlib.Path({str(folder)!r}) / "OFFLINE").exists():
        sys.stderr.write("ERROR : connection refused\\n"); sys.exit(1)
    if not p.exists():
        sys.stderr.write("ERROR : object not found\\n"); sys.exit(3)
    import time
    if (pathlib.Path({str(folder)!r}) / "SILENT").exists():
        time.sleep(5)
    if (pathlib.Path({str(folder)!r}) / "SLOW").exists():  # data, but in small pieces
        for b in p.read_bytes():
            sys.stdout.buffer.write(bytes([b])); sys.stdout.buffer.flush(); time.sleep(0.05)
    sys.stdout.buffer.write(p.read_bytes())
""")
    script.chmod(0o755)
    monkeypatch.setattr(rclone, "binary", lambda: str(script))
    return folder


@pytest.fixture
def conn(paths):
    return db.open_db(paths.database)


def listing(folder):
    out = []
    for p in sorted(folder.rglob("*.jpg")):
        st = p.stat()
        out.append({"Path": str(p.relative_to(folder)), "Size": st.st_size, "IsDir": False,
                    "ModTime": "2024-05-01T10:00:00.123456789Z"})
    return json.dumps(out)


def cfg(**system):
    return config.Config(sources=[SRC], system=config.System(**system))


def test_listing_parses_rclone_and_skips_hidden_files():
    text = json.dumps([
        {"Path": "2020/a.jpg", "Size": 10, "ModTime": "2024-05-01T10:00:00.5+02:00"},
        {"Path": ".hidden/b.jpg", "Size": 10, "ModTime": "2024-05-01T10:00:00Z"},
        {"Path": "notes.txt", "Size": 10, "ModTime": "2024-05-01T10:00:00Z"},
        {"Path": "dir", "IsDir": True},
    ])
    assert cache.parse_listing(text) == [("2020/a.jpg", 10, 1714550400)]
    for invalid in ("not json", "", "{}", "[null]", '[{"Path":"a.jpg","Size":"invalid"}]'):
        with pytest.raises(cache.ListingError):
            cache.parse_listing(invalid)
    assert cache.parse_listing("[]") == []


def test_changed_remote_file_is_stopped_at_actual_transfer_limit(paths, conn, remote):
    make_jpeg(remote / "a.jpg")
    cache.apply_listing(conn, paths, SRC, cache.parse_listing(listing(remote)))
    row = conn.execute("SELECT * FROM images").fetchone()
    (remote / "a.jpg").write_bytes(b"x" * (1024**2 + 1))
    with pytest.raises(cache.FetchError, match="larger than the limit"):
        cache.fetch(conn, paths, cfg(max_file_mb=1), row)
    assert not os.path.exists(row["path"])
    assert not list(paths.library.rglob("*.part"))
    assert conn.execute("SELECT cached_at FROM images").fetchone()[0] is None


def test_listing_adds_rows_without_files_and_loading_fills_them(paths, conn, remote):
    make_jpeg(remote / "2020" / "a.jpg", exif={0x9003: "2020:01:02 10:00:00"})
    make_jpeg(remote / "b.jpg")
    result = cache.apply_listing(conn, paths, SRC, cache.parse_listing(listing(remote)))
    assert (result.added, result.removed) == (2, 0)
    rows = conn.execute("SELECT * FROM images ORDER BY relpath").fetchall()
    assert all(r["remote"] == 1 and r["cached_at"] is None for r in rows)
    assert not (paths.library / "cloud" / "2020" / "a.jpg").exists()  # nothing loaded yet
    path = cache.fetch(conn, paths, cfg(), rows[0])
    assert path.read_bytes() == (remote / "2020" / "a.jpg").read_bytes()
    row = conn.execute("SELECT * FROM images WHERE id = ?", (rows[0]["id"],)).fetchone()
    assert row["cached_at"] and row["taken_at"].startswith("2020-01-02")  # from the file
    assert not list((paths.library / "cloud").rglob("*.part"))


def test_the_source_is_the_truth_also_when_it_was_emptied(paths, conn, remote):
    for i in range(30):
        make_jpeg(remote / f"{i}.jpg")
    cache.apply_listing(conn, paths, SRC, cache.parse_listing(listing(remote)))
    row = conn.execute("SELECT * FROM images WHERE relpath = '0.jpg'").fetchone()
    cached = cache.fetch(conn, paths, cfg(), row)
    result = cache.apply_listing(conn, paths, SRC, [])
    assert result.removed == 30
    assert conn.execute("SELECT COUNT(*) FROM images").fetchone()[0] == 0
    assert not cached.exists()
    assert not preview_path(paths, row["id"], "t").exists()


def test_oldest_loaded_pictures_leave_first_and_the_last_two_stay(paths, conn, remote,
                                                                  monkeypatch):
    monkeypatch.setattr(cache, "FRESH_S", -1)  # no grace time for files loaded just now
    for i in range(4):
        make_jpeg(remote / f"{i}.jpg")
    cache.apply_listing(conn, paths, SRC, cache.parse_listing(listing(remote)))
    rows = conn.execute("SELECT * FROM images ORDER BY relpath").fetchall()
    off = cfg(cache=False)  # cache off: only the shown and the next picture stay
    for row in rows:
        cache.fetch(conn, paths, off, row)
    kept = conn.execute("SELECT relpath FROM images WHERE cached_at IS NOT NULL "
                        "ORDER BY relpath").fetchall()
    assert [r[0] for r in kept] == ["2.jpg", "3.jpg"]
    assert sorted(p.name for p in (paths.library / "cloud").iterdir()) == ["2.jpg", "3.jpg"]
    size = rows[0]["size"]
    on = cfg(cache_gb=size * 3.5 / 1024**3)  # room for three
    for row in rows[:2]:
        cache.fetch(conn, paths, on, conn.execute(
            "SELECT * FROM images WHERE id = ?", (row["id"],)).fetchone())
    kept = conn.execute("SELECT relpath FROM images WHERE cached_at IS NOT NULL").fetchall()
    assert sorted(r[0] for r in kept) == ["0.jpg", "1.jpg", "3.jpg"]  # 2.jpg was oldest


def test_offline_source_fails_fast_and_only_cached_pictures_remain(paths, conn, remote):
    make_jpeg(remote / "a.jpg")
    make_jpeg(remote / "b.jpg")
    cache.apply_listing(conn, paths, SRC, cache.parse_listing(listing(remote)))
    a, b = conn.execute("SELECT * FROM images ORDER BY relpath").fetchall()
    cache.fetch(conn, paths, cfg(), a)
    (remote / "OFFLINE").touch()
    with pytest.raises(cache.FetchError) as err:
        cache.fetch(conn, paths, cfg(), b)
    assert err.value.offline
    ids = {c.id for c in load_candidates(conn, ["cloud"], offline={"cloud"})}
    assert ids == {a["id"]}
    (remote / "OFFLINE").unlink()
    (remote / "b.jpg").unlink()
    with pytest.raises(cache.FetchError) as err:
        cache.fetch(conn, paths, cfg(), b)
    assert not err.value.offline and err.value.gone  # removed at the source
    # the source is the truth: the picture leaves the frame before the next listing
    assert conn.execute("SELECT COUNT(*) FROM images WHERE id = ?", (b["id"],)).fetchone()[0] == 0


def test_copies_of_older_releases_become_the_cache(paths, conn, remote, monkeypatch):
    make_jpeg(remote / "a.jpg")
    copy = paths.library / "cloud" / "a.jpg"
    copy.parent.mkdir(parents=True)
    copy.write_bytes((remote / "a.jpg").read_bytes())
    stray = paths.library / "cloud" / ".a.jpg.123.part"  # left by a power loss
    stray.write_bytes(b"x")
    os.utime(stray, (1, 1))  # old: a part file of a running download would be new
    cache.apply_listing(conn, paths, SRC, cache.parse_listing(listing(remote)))
    row = conn.execute("SELECT * FROM images").fetchone()
    assert row["cached_at"] is not None and copy.exists() and not stray.exists()


def test_exclude_list_matches_name_path_and_metadata(paths, conn):
    folder = paths.data_dir / "pics"
    make_jpeg(folder / "Urlaub" / "a.jpg")
    make_jpeg(folder / "b.jpg")
    make_jpeg(folder / "c.jpg")
    from pishow.indexer import Indexer

    local = config.Source(id="pics", name="Pics", path=str(folder))
    Indexer(paths, conn).scan(config.Config(sources=[local]))
    conn.execute("UPDATE images SET keywords = 'Privat, Familie' WHERE relpath = 'b.jpg'")
    names = {c.folder_key for c in load_candidates(conn, ["pics"], ["urlaub", "privat"])}
    assert names == {"pics/c.jpg"}
    terms = config.Slideshow(exclude="  URLAUB \n\nprivat").exclude_terms()
    assert terms == ["urlaub", "privat"]


def test_unread_remote_pictures_pass_the_rating_filter(paths, conn, remote):
    make_jpeg(remote / "a.jpg")
    cache.apply_listing(conn, paths, SRC, cache.parse_listing(listing(remote)))
    assert len(load_candidates(conn, {"cloud": 3})) == 1  # rating not known yet
    row = conn.execute("SELECT * FROM images").fetchone()
    cache.fetch(conn, paths, cfg(), row)
    assert load_candidates(conn, {"cloud": 3}) == []  # read: no stars


def test_sync_job_lists_the_folder(paths, conn, remote, monkeypatch):
    from pishow.credentials import CredentialStore
    from pishow.indexer import Indexer
    from pishow.sources import sync

    make_jpeg(remote / "a.jpg")
    out = paths.data_dir / "listing.json"
    out.write_text(listing(remote))
    monkeypatch.setattr(cache, "list_command",
                        lambda *a: [sys.executable, "-c", f"print(open({str(out)!r}).read())"])
    monkeypatch.setattr(sync.SyncManager, "write_rclone_config", lambda self: None)
    store = CredentialStore(paths.credentials_file)
    store.ensure()
    m = sync.SyncManager(paths, conn, Indexer(paths, db.connect(paths.database)), store,
                         lambda: cfg())
    m._sync(SRC)
    assert m.last_run("cloud")["status"] == "ok"
    assert conn.execute("SELECT COUNT(*) FROM images WHERE remote = 1").fetchone()[0] == 1
    assert "1 pictures" in m.log_text("cloud")
    assert os.listdir(paths.sync_logs) == ["cloud.log"]


def test_usb_drive_holds_the_cache_and_the_card_takes_over_without_it(
        paths, conn, remote, tmp_path, monkeypatch):
    mounts = tmp_path / "mounts"
    mounts.write_text("/dev/root / ext4 rw 0 0\n/dev/sda1 /media/USB\\040Stick vfat rw 0 0\n"
                      "tmpfs /media/ram tmpfs rw 0 0\n/dev/sdb1 /srv/disk ext4 rw 0 0\n")
    assert cache.drives(str(mounts)) == ["/media/USB Stick"]

    stick = tmp_path / "stick"
    # a folder on the same file system as the data: an unmounted stick, not a drive
    stick.mkdir()
    assert cache.drive_problem(cfg(cache_dir=str(stick)), paths) == "not_mounted"
    assert cache.root(cfg(cache_dir=str(stick)), paths) == paths.library
    assert cache.drive_problem(cfg(cache_dir=str(tmp_path / "gone")), paths) == "missing"
    assert cache.drive_problem(cfg(), paths) is None

    # the USB cache drive: pulled out, ejected, or plugged in and not mounted yet
    label = tmp_path / "by-label"
    monkeypatch.setattr(cache.usb, "MOUNT_POINT", stick)
    monkeypatch.setattr(cache.usb, "LABEL_DEVICE", label)
    usb_cfg = cfg(cache_dir=str(stick))
    assert cache.drive_problem(usb_cfg, paths) == "unplugged"
    label.touch()
    assert cache.drive_problem(usb_cfg, paths) == "not_mounted"
    cache.usb.ejected_flag(paths.data_dir).touch()
    assert cache.drive_problem(usb_cfg, paths) == "ejected"
    cache.usb.ejected_flag(paths.data_dir).unlink()

    # with the drive mounted, new pictures go there; a picture on the card stays usable
    make_jpeg(remote / "a.jpg")
    make_jpeg(remote / "b.jpg")
    place = stick / cache.DRIVE_FOLDER
    monkeypatch.setattr(cache, "drive_problem", lambda c, p: None)
    cache.apply_listing(conn, paths, SRC, cache.parse_listing(listing(remote)), place)
    rows = conn.execute("SELECT * FROM images ORDER BY relpath").fetchall()
    path = cache.fetch(conn, paths, cfg(cache_dir=str(stick)), rows[0])
    assert path == place / "cloud" / "a.jpg" and path.is_file()
    assert conn.execute("SELECT path FROM images WHERE id = ?",
                        (rows[0]["id"],)).fetchone()[0] == str(path)

    # the stick is pulled: the picture is loaded again, onto the card
    monkeypatch.setattr(cache, "drive_problem", lambda c, p: "not_mounted")
    path.unlink()
    row = conn.execute("SELECT * FROM images WHERE id = ?", (rows[0]["id"],)).fetchone()
    again = cache.fetch(conn, paths, cfg(cache_dir=str(stick)), row)
    assert again == paths.library / "cloud" / "a.jpg" and again.is_file()


def test_fresh_files_survive_eviction_and_clean_up(paths, conn, remote):
    for i in range(3):
        make_jpeg(remote / f"{i}.jpg")
    cache.apply_listing(conn, paths, SRC, cache.parse_listing(listing(remote)))
    for row in conn.execute("SELECT * FROM images").fetchall():
        cache.fetch(conn, paths, cfg(cache=False), row)
    # loaded just now: the other process may show or send it, so it stays for a while
    assert conn.execute("SELECT COUNT(*) FROM images WHERE cached_at IS NOT NULL"
                        ).fetchone()[0] == 3
    part = paths.library / "cloud" / ".x.jpg.abc.part"  # a download of the other process
    part.write_bytes(b"x")
    cache.apply_listing(conn, paths, SRC, cache.parse_listing(listing(remote)))
    assert part.exists()


def test_cache_size_never_fills_the_drive(paths, conn, monkeypatch):
    import shutil
    from collections import namedtuple

    disk = namedtuple("disk", "total used free")
    monkeypatch.setattr(shutil, "disk_usage", lambda p: disk(32 * 1024**3, 0, 6 * 1024**3))
    limit = cache.limit_bytes(cfg(cache_gb=50), paths, conn)
    assert limit == 5 * 1024**3  # free space minus 1 GB, not the 50 GB that were set


@pytest.mark.parametrize("tz", ["UTC", "Europe/Berlin", "America/New_York"])
def test_listing_times_do_not_depend_on_the_local_time_zone(tz, monkeypatch):
    import time

    monkeypatch.setenv("TZ", tz)
    time.tzset()
    try:
        assert cache._mtime("2024-05-01T10:00:00.5+02:00") == 1714550400
        assert cache._mtime("2024-05-01T08:00:00.123456789Z") == 1714550400
        assert cache._mtime("2024-05-01T08:00:00") == 1714550400
        assert cache._mtime("garbage") == 0
    finally:
        monkeypatch.undo()
        time.tzset()


def test_cached_pictures_are_scaled_to_the_screen_and_reloaded_for_a_larger_one(
        paths, conn, remote):
    from PIL import Image

    make_jpeg(remote / "big.jpg", size=(1600, 1200), exif={0x9003: "2021:03:04 05:06:07"})
    make_jpeg(remote / "small.jpg", size=(320, 240))
    Image.new("RGB", (800, 600), (10, 20, 30)).save(remote / "art.png")
    items = json.loads(listing(remote)) + [{
        "Path": "art.png", "Size": (remote / "art.png").stat().st_size,
        "ModTime": "2024-05-01T10:00:00Z"}]
    cache.apply_listing(conn, paths, SRC, cache.parse_listing(json.dumps(items)))
    rows = {r["relpath"]: r for r in conn.execute("SELECT * FROM images")}

    big = cache.fetch(conn, paths, cfg(), rows["big.jpg"], screen=(400, 300))
    with Image.open(big) as img:
        assert img.size == (400, 300) and img.format == "JPEG"  # covers the screen, no more
    row = conn.execute("SELECT * FROM images WHERE relpath = 'big.jpg'").fetchone()
    assert row["cached_for"] == "400x300" and row["cached_bytes"] == big.stat().st_size
    assert row["taken_at"].startswith("2021-03-04")  # read from the original
    assert cache.usage(conn)[1] == big.stat().st_size

    # a smaller screen uses the copy; a larger one loads the picture again
    assert cache.fetch(conn, paths, cfg(), row, screen=(200, 150)) == big
    big = cache.fetch(conn, paths, cfg(), row, screen=(800, 600))
    with Image.open(big) as img:
        assert img.size == (800, 600)

    small = cache.fetch(conn, paths, cfg(), rows["small.jpg"], screen=(400, 300))
    assert small.read_bytes() == (remote / "small.jpg").read_bytes()  # never enlarged
    art = cache.fetch(conn, paths, cfg(), rows["art.png"], screen=(400, 300))
    with Image.open(art) as img:
        assert img.format == "JPEG" and img.size == (400, 300)  # faster to decode
    assert not list((paths.library / "cloud").rglob("*.part"))


def test_fits_checks_screen_scaling_and_quality():
    assert cache.fits("400x300", (400, 300))
    assert cache.fits("400x300@90", (400, 300), quality=90)
    assert not cache.fits("400x300", (400, 300), quality=80)
    assert cache.fits("400x300@80", (400, 300), quality=80)
    assert not cache.fits("400x300@80", (400, 300), scale=False)
    assert cache.fits("original", (400, 300), scale=False)
    assert not cache.fits("original", (400, 300), scale=True)
    assert cache.fits(None, (400, 300))


def test_cache_scaling_and_quality_are_settings(paths, conn, remote):
    import random

    from PIL import Image

    rng = random.Random(1)
    noise = bytes(rng.randrange(256) for _ in range(800 * 600 * 3))
    Image.frombytes("RGB", (800, 600), noise).save(remote / "big.jpg", quality=95)
    original = (remote / "big.jpg").read_bytes()
    cache.apply_listing(conn, paths, SRC, cache.parse_listing(listing(remote)))
    row = conn.execute("SELECT * FROM images").fetchone()

    off = cfg(cache_scale=False, cache_jpeg_quality=30)
    path = cache.fetch(conn, paths, off, row, screen=(400, 300))
    assert path.read_bytes() == original  # original stored unchanged
    row = conn.execute("SELECT * FROM images").fetchone()
    assert row["cached_for"] == "original" and row["cached_bytes"] == len(original)

    low = cache.fetch(conn, paths, cfg(cache_scale=True, cache_jpeg_quality=30), row,
                      screen=(400, 300))
    row = conn.execute("SELECT * FROM images").fetchone()
    assert row["cached_for"] == "400x300@30"
    with Image.open(low) as img:
        assert img.size == (400, 300)
    low_size = low.stat().st_size

    high = cache.fetch(conn, paths, cfg(cache_scale=True, cache_jpeg_quality=95), row,
                       screen=(400, 300))
    row = conn.execute("SELECT * FROM images").fetchone()
    assert row["cached_for"] == "400x300@95"
    assert high.stat().st_size > low_size

    again = cache.fetch(conn, paths, cfg(cache_scale=False), row, screen=(400, 300))
    assert again.read_bytes() == original
    assert conn.execute("SELECT cached_for FROM images").fetchone()[0] == "original"


def test_the_server_loads_for_the_screen_the_display_reported(paths):
    assert cache.screen_size(paths) == cache.DEFAULT_SCREEN
    cache.remember_screen(paths, (1280, 1024))
    assert cache.screen_size(paths) == (1280, 1024)
    assert cache.fits("1920x1080", (1080, 1920)) and not cache.fits("1280x720", (1920, 1080))


def test_a_slow_transfer_is_not_an_offline_source(paths, remote):
    """ADR 0058: data that comes slowly is not "no answer"; only silence is."""
    make_jpeg(remote / "a.jpg", size=(64, 64))
    (remote / "SLOW").touch()
    with pytest.raises(cache.FetchError) as err:
        b"".join(cache.stream_original(paths, SRC, "a.jpg", timeout=2, limit=0.5))
    assert err.value.slow and not err.value.offline and not err.value.gone
    (remote / "SLOW").unlink()
    (remote / "SILENT").touch()
    with pytest.raises(cache.FetchError) as err:
        b"".join(cache.stream_original(paths, SRC, "a.jpg", timeout=0.5, limit=10))
    assert err.value.offline and not err.value.slow


def test_the_original_comes_from_the_source_piece_by_piece(paths, remote):
    make_jpeg(remote / "2020" / "a.jpg", size=(900, 700))
    data = b"".join(cache.stream_original(paths, SRC, "2020/a.jpg", chunk=1000))
    assert data == (remote / "2020" / "a.jpg").read_bytes()


def test_originals_wait_in_memory_and_only_the_copy_reaches_the_card(paths, conn, remote,
                                                                     monkeypatch):
    """ADR 0069: the original goes to the memory folder, the cache gets the scaled copy;
    also across file systems (EXDEV) and back on the card when memory is short."""
    import errno

    from pishow import imaging

    make_jpeg(remote / "a.jpg", size=(800, 600))
    make_jpeg(remote / "small.jpg", size=(200, 150))
    cache.apply_listing(conn, paths, SRC, cache.parse_listing(listing(remote)))
    used: list[str] = []
    real_mkstemp = cache.tempfile.mkstemp

    def spy(*args, **kwargs):  # only the downloads, not the copies of imaging
        if str(kwargs.get("prefix", "")).endswith(".jpg."):
            used.append(str(kwargs.get("dir")))
        return real_mkstemp(*args, **kwargs)

    monkeypatch.setattr(cache.tempfile, "mkstemp", spy)
    real_replace = os.replace

    def cross_device(src, dest):  # memory and card are different file systems
        if str(src).startswith(str(cache.RAM_DIR)):
            raise OSError(errno.EXDEV, "cross-device link")
        return real_replace(src, dest)

    monkeypatch.setattr(imaging.os, "replace", cross_device)
    monkeypatch.setattr(cache, "_available_memory", lambda: 1024**3)
    rows = {r["relpath"]: r for r in conn.execute("SELECT * FROM images")}
    big = cache.fetch(conn, paths, cfg(), rows["a.jpg"], screen=(400, 300))
    small = cache.fetch(conn, paths, cfg(), rows["small.jpg"], screen=(400, 300))
    ram = cache.RAM_DIR / f"pishow-{os.getuid()}"
    assert used and all(d == str(ram) for d in used)
    assert big.is_file() and small.read_bytes() == (remote / "small.jpg").read_bytes()
    assert [f for f in ram.iterdir() if f.name != "decode.lock"] == []  # nothing stays in memory
    assert (ram.stat().st_mode & 0o777) == 0o700

    used.clear()
    monkeypatch.setattr(cache, "_available_memory", lambda: 10 * 1024**2)  # short
    conn.execute("UPDATE images SET cached_at = NULL")
    row = conn.execute("SELECT * FROM images WHERE relpath = 'a.jpg'").fetchone()
    cache.fetch(conn, paths, cfg(), row, screen=(400, 300))
    assert used == [str(big.parent)]


def test_a_foreign_memory_folder_is_not_used(tmp_path, monkeypatch):
    monkeypatch.setattr(cache, "_available_memory", lambda: 1024**3)
    folder = cache.RAM_DIR / f"pishow-{os.getuid()}"
    folder.mkdir(mode=0o777)
    folder.chmod(0o777)  # open to others: not ours to trust
    assert cache.scratch_dir(tmp_path, 1000) == tmp_path
    folder.rmdir()
    folder.symlink_to(tmp_path / "elsewhere")
    assert cache.scratch_dir(tmp_path, 1000) == tmp_path
    folder.unlink()
    assert cache.scratch_dir(tmp_path, 1000) == folder
    assert cache.scratch_dir(tmp_path, cache.RAM_MAX_BYTES + 1) == tmp_path


def test_the_copy_of_the_screen_lives_in_memory(tmp_path, monkeypatch):
    """ADR 0069: the live view's copy goes to memory after every picture; with too little
    memory to the data folder, and the copy in memory no longer answers."""
    from PIL import Image

    from pishow import screenshot

    picture = Image.new("RGB", (320, 240), (10, 20, 30))
    monkeypatch.setattr(cache, "_available_memory", lambda: 1024**3)
    screenshot.write(tmp_path, 7, picture, [])
    ram = cache.RAM_DIR / f"pishow-{os.getuid()}"
    assert (ram / screenshot.IMAGE).is_file() and not (tmp_path / screenshot.IMAGE).exists()
    assert screenshot.path_for(tmp_path, 7) == ram / screenshot.IMAGE
    monkeypatch.setattr(cache, "_available_memory", lambda: 0)
    assert screenshot.path_for(tmp_path, 7) == ram / screenshot.IMAGE  # still found
    screenshot.write(tmp_path, 8, picture, [])
    assert screenshot.path_for(tmp_path, 8) == tmp_path / screenshot.IMAGE
    assert screenshot.path_for(tmp_path, 7) is None
    assert not (ram / screenshot.IMAGE).exists()  # the old copy in memory went


def test_eviction_leaves_the_pictures_of_a_missing_drive_alone(paths, conn, remote, tmp_path):
    """While the cache drive is missing the card is the cache; the drive's pictures must
    not count against the card's limit (the whole drive cache was lost)."""
    for i in range(3):
        make_jpeg(remote / f"{i}.jpg")
    cache.apply_listing(conn, paths, SRC, cache.parse_listing(listing(remote)))
    for row in conn.execute("SELECT * FROM images").fetchall():
        cache.fetch(conn, paths, cfg(cache=False), row)
    drive = tmp_path / "drive"
    conn.execute("UPDATE images SET path = ? || '/' || id || '.jpg', cached_at = 1",
                 (str(drive),))
    assert cache.evict(conn, paths, 0, under=paths.library) == 0
    assert cache.evict(conn, paths, 0, under=drive) == 1  # the 2 newest stay


def test_a_size_set_for_the_drive_does_not_apply_to_the_card(paths, conn, monkeypatch):
    import shutil
    from collections import namedtuple

    disk = namedtuple("disk", "total used free")
    monkeypatch.setattr(shutil, "disk_usage", lambda p: disk(32 * 1024**3, 0, 30 * 1024**3))
    settings = cfg(cache_gb=200)
    settings.system.cache_dir = "/media/missing"
    assert cache.limit_bytes(settings, paths, conn) == 32 * 1024**3 * cache.AUTO_SHARE


def test_a_download_that_outgrows_memory_moves_to_the_card(paths, remote, tmp_path, monkeypatch):
    """Immich lists no size, a picture address only a guess: /dev/shm must not fill up."""
    make_jpeg(remote / "big.jpg", size=(400, 300))
    ram = tmp_path / "ram"
    ram.mkdir()
    monkeypatch.setattr(cache, "scratch_dir", lambda fallback, size: ram)
    monkeypatch.setattr(cache, "RAM_MAX_BYTES", 100)
    target = paths.library / "cloud" / "big.jpg"
    got = cache._download(paths, SRC, "big.jpg", target, 10, 10**6)
    assert got.parent == target.parent
    assert got.read_bytes() == (remote / "big.jpg").read_bytes()
    assert list(ram.iterdir()) == []
