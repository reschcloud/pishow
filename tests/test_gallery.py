# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""Immich and PhotoPrism sources against a stand-in for their HTTP APIs."""

import io
import json
import urllib.error

from pishow import cache, config, db
from pishow.credentials import CredentialStore
from pishow.sources import gallery

from .conftest import make_jpeg


class Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


def install(monkeypatch, routes):
    calls = []

    def opener(request, timeout):
        url = request.full_url
        calls.append((url, request.get_header("X-api-key"), request.get_header("X-auth-token")))
        for suffix, answer in routes:
            if suffix in url:
                if isinstance(answer, Exception):
                    raise answer
                if isinstance(answer, bytes):
                    return Response(answer)
                return Response(json.dumps(answer).encode())
        raise urllib.error.HTTPError(url, 404, "not found", None, None)

    monkeypatch.setattr(gallery.urllib.request, "urlopen", opener)
    return calls


def test_immich_album_listing_download_and_cache(paths, tmp_path, monkeypatch):
    jpeg = make_jpeg(tmp_path / "src.jpg", size=(400, 300)).read_bytes()
    src = config.Source(id="im", name="Immich", type="immich",
                        url="https://photos.example.org", path="Holiday", interval_min=60)
    config.validate_source(src, set())
    store = CredentialStore(paths.credentials_file)
    store.ensure()
    store.set_source_password("im", "secret-key")
    routes = [
        ("/api/albums/Holiday", {"id": "alb1", "albumName": "Holiday"}),
        ("/api/albums/alb1", {"assets": [
            {"id": "a1", "originalFileName": "Urlaub 1.jpg", "fileSizeInByte": len(jpeg),
             "fileCreatedAt": "2026-07-01T10:00:00Z"},
            {"id": "v1", "type": "VIDEO", "originalFileName": "clip.mp4"},
        ]}),
        ("/api/assets/a1/original", jpeg),
    ]
    calls = install(monkeypatch, routes)
    entries = gallery.list_entries(src, paths)
    assert entries == [("a1/Urlaub_1.jpg", len(jpeg), 1782900000)]
    assert calls[0][1] == "secret-key"
    assert b"".join(gallery.stream_original(src, "a1/Urlaub_1.jpg", paths, 10**6)) == jpeg
    assert gallery.test(src, paths) == (True, "0/1")

    conn = db.open_db(paths.database)
    cfg = config.Config(sources=[src])
    cache.apply_listing(conn, paths, src, entries)
    row = conn.execute("SELECT * FROM images").fetchone()
    cached = cache.fetch(conn, paths, cfg, row, screen=(200, 150))
    from PIL import Image

    assert cached.is_file()
    with Image.open(cached) as img:
        assert img.size == (200, 150)


def test_immich_all_pictures_uses_search_pages(paths, tmp_path, monkeypatch):
    src = config.Source(id="im", name="Immich", type="immich",
                        url="https://photos.example.org/api", path="", interval_min=60)
    store = CredentialStore(paths.credentials_file)
    store.ensure()
    store.set_source_password("im", "key")
    calls = install(monkeypatch, [
        ("/api/search/metadata", {"assets": {"items": [
            {"id": "a1", "originalFileName": "a.jpg", "type": "IMAGE"}], "nextPage": None}}),
    ])
    assert [e[0] for e in gallery.list_entries(src, paths)] == ["a1/a.jpg"]
    assert any("/api/search/metadata" in c[0] for c in calls)


def test_photoprism_listing_and_download(paths, tmp_path, monkeypatch):
    jpeg = make_jpeg(tmp_path / "src.jpg", size=(400, 300)).read_bytes()
    src = config.Source(id="pp", name="Prism", type="photoprism",
                        url="https://prism.example.org", path="album:Holiday", interval_min=60)
    config.validate_source(src, set())
    store = CredentialStore(paths.credentials_file)
    store.ensure()
    store.set_source_password("pp", "access-token")
    calls = install(monkeypatch, [
        ("/api/v1/photos?", [{
            "UID": "p1", "FileName": "2020/pic.jpg", "TakenAt": "2026-07-01T10:00:00Z",
            "Type": "image", "Files": [{"Primary": True, "Size": len(jpeg)}]}]),
        ("/api/v1/photos/p1/dl", jpeg),
    ])
    entries = gallery.list_entries(src, paths)
    assert entries == [("p1/pic.jpg", len(jpeg), 1782900000)]
    assert "q=album%3AHoliday" in calls[0][0]
    assert calls[0][2] == "access-token"
    assert b"".join(gallery.stream_original(src, "p1/pic.jpg", paths, 10**6)) == jpeg
    assert gallery.test(src, paths) == (True, "0/1")


def test_gallery_error_has_no_secret(paths, monkeypatch):
    src = config.Source(id="im", name="Immich", type="immich", path="Holiday",
                        url="https://photos.example.org", interval_min=60)
    store = CredentialStore(paths.credentials_file)
    store.ensure()
    store.set_source_password("im", "secret-key")
    install(monkeypatch, [("/api/albums/Holiday", urllib.error.HTTPError(
        "x", 401, "no", None, None))])
    assert gallery.test(src, paths) == (False, "HTTP 401")


def test_sync_job_lists_gallery_source(paths, monkeypatch):
    from pishow.credentials import CredentialStore
    from pishow.indexer import Indexer
    from pishow.sources.sync import SyncManager

    src = config.Source(id="im", name="Immich", type="immich",
                        url="https://photos.example.org", path="Holiday", interval_min=60)
    cfg = config.Config(sources=[src])
    store = CredentialStore(paths.credentials_file)
    store.ensure()
    monkeypatch.setattr(gallery, "list_entries", lambda s, p, max_file_mb=100: [
        ("a1/a.jpg", 123, 1782900000)])
    conn = db.open_db(paths.database)
    manager = SyncManager(paths, conn, Indexer(paths, db.connect(paths.database)), store,
                          lambda: cfg)
    manager._list(src, paths.library / "im")
    assert manager.last_run("im")["status"] == "ok"
    assert conn.execute("SELECT relpath FROM images WHERE source_id = 'im'").fetchone()[0] == (
        "a1/a.jpg")
    assert "1 pictures" in manager.log_text("im")


def test_photoprism_signs_in_again_when_the_session_ended(paths, monkeypatch):
    src = config.Source(id="pp", name="Prism", type="photoprism", user="me",
                        url="https://prism.example.org", interval_min=60)
    store = CredentialStore(paths.credentials_file)
    store.ensure()
    store.set_source_password("pp", "pw")
    gallery._tokens.clear()
    sessions = iter(["old", "new"])
    calls = []

    def opener(request, timeout):
        url = request.full_url
        if url.endswith("/session"):
            return Response(json.dumps({"id": next(sessions)}).encode())
        token = request.get_header("X-auth-token")
        calls.append(token)
        if token == "old":
            raise urllib.error.HTTPError(url, 401, "expired", None, None)
        if "/dl" in url:
            return Response(b"jpeg")
        return Response(json.dumps([{"UID": "p1", "FileName": "a.jpg"}]).encode())

    monkeypatch.setattr(gallery.urllib.request, "urlopen", opener)
    assert [e[0] for e in gallery.list_entries(src, paths)] == ["p1/a.jpg"]
    assert calls == ["old", "new"]
    gallery._tokens.clear()
    sessions = iter(["old", "new"])
    calls.clear()
    assert b"".join(gallery.stream_original(src, "p1/a.jpg", paths, 10**6)) == b"jpeg"
    assert calls == ["old", "new"]
    gallery._tokens.clear()


def test_immich_album_by_name_after_400(paths, monkeypatch):
    """Immich validates the id as a UUID and answers 400 for an album name."""
    src = config.Source(id="im", name="Immich", type="immich", path="Holiday",
                        url="https://photos.example.org", interval_min=60)
    store = CredentialStore(paths.credentials_file)
    store.ensure()
    store.set_source_password("im", "key")
    install(monkeypatch, [
        ("/api/albums/Holiday", urllib.error.HTTPError("x", 400, "bad", None, None)),
        ("/api/albums?name=Holiday", [{"id": "alb1", "albumName": "Holiday"}]),
        ("/api/albums/alb1", {"assets": [{"id": "a1", "originalFileName": "a.jpg"}]}),
    ])
    assert [e[0] for e in gallery.list_entries(src, paths)] == ["a1/a.jpg"]


def test_an_answer_of_another_shape_is_an_error(paths, monkeypatch):
    """An empty listing would remove every picture of the source (ADR 0022)."""
    src = config.Source(id="im", name="Immich", type="immich", path="",
                        url="https://photos.example.org", interval_min=60)
    store = CredentialStore(paths.credentials_file)
    store.ensure()
    store.set_source_password("im", "key")
    install(monkeypatch, [("/api/search/metadata", {})])
    assert gallery.test(src, paths) == (False, "unexpected answer")


def test_a_picture_deleted_in_the_gallery_is_gone(paths, monkeypatch):
    src = config.Source(id="im", name="Immich", type="immich", path="",
                        url="https://photos.example.org", interval_min=60)
    store = CredentialStore(paths.credentials_file)
    store.ensure()
    store.set_source_password("im", "key")
    install(monkeypatch, [])
    import pytest

    with pytest.raises(cache.FetchError) as err:
        b"".join(cache.stream_original(paths, src, "a1/a.jpg"))
    assert err.value.gone and not err.value.offline
