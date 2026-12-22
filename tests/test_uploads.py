# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""Pictures at the first start, and uploads."""

import io

from pishow import config, uploads

from .conftest import make_jpeg
from .test_server import ORIGIN, client, login, token  # noqa: F401 – fixture


def jpeg_bytes(tmp_path, name="p.jpg"):
    return make_jpeg(tmp_path / "src" / name).read_bytes()


def test_safe_name():
    assert uploads.safe_name("../../etc/Ürlaub 2024 (1).JPG") == "Urlaub_2024_1.jpg"
    assert uploads.safe_name("C:\\Users\\x\\bild.heic") == "bild.heic"
    assert uploads.safe_name(".jpg") == "picture.jpg"


def test_samples_seeded_once_into_uploads(paths, tmp_path, monkeypatch):
    shipped = [make_jpeg(tmp_path / "ship" / f"s{i}.jpg") for i in range(3)]
    monkeypatch.setattr(uploads, "shipped", lambda: shipped)
    uploads.seed(paths)
    cfg = config.load(paths.config_file)
    src = cfg.source("uploads")
    assert src is not None and src.enabled and src.path == str(uploads.folder(paths))
    assert sorted(p.name for p in uploads.folder(paths).iterdir()) == [
        "s0.jpg", "s1.jpg", "s2.jpg"]
    cfg.sources.clear()  # the user removed everything: no second seeding
    config.save(cfg, paths.config_file)
    uploads.seed(paths)
    assert config.load(paths.config_file).sources == []


def test_no_samples_shipped(paths, monkeypatch):
    monkeypatch.setattr(uploads, "shipped", lambda: [])
    uploads.seed(paths)
    assert not paths.config_file.exists()


def test_upload_in_the_web_interface(client, paths, tmp_path):  # noqa: F811
    login(client)
    files = [("files", ("Urlaub 1.jpg", jpeg_bytes(tmp_path), "image/jpeg")),
             ("files", ("Urlaub 1.jpg", jpeg_bytes(tmp_path), "image/jpeg")),
             ("files", ("notes.txt", b"hello", "text/plain")),
             ("files", ("fake.jpg", b"\xff\xd8 not really", "image/jpeg"))]
    post = client.post("/settings/sources/uploads", headers=ORIGIN, files=files,
                       follow_redirects=False)
    assert post.status_code == 303
    r = client.get(post.headers["location"])
    assert r.status_code == 200
    assert "2" in r.text and "notes.txt" in r.text and "fake.jpg" in r.text
    assert client.get(post.headers["location"]).status_code == 200  # safe to reload
    stored = sorted(p.name for p in uploads.folder(paths).iterdir())
    assert stored == ["Urlaub_1-2.jpg", "Urlaub_1.jpg"]  # no temporary files left
    cfg = config.load(paths.config_file)
    assert cfg.source("uploads").enabled and cfg.source("examples") is None
    assert "data-upload-progress=" in r.text
    # nothing stored: a redirect too (app.js follows it), with the reasons on the page
    post = client.post("/settings/sources/uploads", headers=ORIGIN, follow_redirects=False,
                       files=[("files", ("notes.txt", b"hello", "text/plain"))])
    assert post.status_code == 303 and "uploaded=0" in post.headers["location"]
    r = client.get(post.headers["location"])
    assert "notes.txt" in r.text and 'class="banner ok"' not in r.text
    core = client.app.state.core
    assert core.counts().get("uploads") == 2


def test_upload_keeps_existing_source_off(client, paths, tmp_path):  # noqa: F811
    cfg = config.load(paths.config_file)
    cfg.sources = [s for s in cfg.sources if s.id != "uploads"]  # always there (ADR 0064)
    cfg.sources.append(config.Source(id="uploads", path=str(uploads.folder(paths)), enabled=False))
    config.save(cfg, paths.config_file)
    login(client)
    r = client.post("/settings/sources/uploads", headers=ORIGIN,
                    files={"files": ("ok.jpg", jpeg_bytes(tmp_path), "image/jpeg")})
    assert r.status_code == 200 and (uploads.folder(paths) / "ok.jpg").is_file()
    assert not config.load(paths.config_file).source("uploads").enabled


def test_upload_by_api(client, paths, tmp_path):  # noqa: F811
    headers = {"Authorization": f"Bearer {token(paths)}"}
    r = client.post("/api/v1/images", headers=headers,
                    files=[("files", ("a.png", b"png?", "image/png"))])
    assert r.status_code == 422 and r.json()["rejected"][0]["error"] == "not_image"
    r = client.post("/api/v1/images", headers=headers,
                    files=[("files", ("a.jpg", jpeg_bytes(tmp_path), "image/jpeg"))])
    assert r.status_code == 200 and r.json()["saved"] == ["a.jpg"]
    assert client.post("/api/v1/images", headers=ORIGIN, files=[
        ("files", ("b.jpg", io.BytesIO(b""), "image/jpeg"))]).status_code == 401


def test_upload_uses_configured_file_limit(client, paths):  # noqa: F811
    cfg = config.load(paths.config_file)
    cfg.system.max_file_mb = 1
    config.save(cfg, paths.config_file)
    headers = {"Authorization": f"Bearer {token(paths)}"}
    r = client.post("/api/v1/images", headers=headers,
                    files={"files": ("large.jpg", b"x" * (1024**2 + 1), "image/jpeg")})
    assert r.status_code == 422 and r.json()["rejected"][0]["error"] == "too_big"


def test_new_source_keeps_uploads_enabled(client, paths, tmp_path):  # noqa: F811
    cfg = config.load(paths.config_file)
    cfg.sources.append(config.Source(id="uploads", name="Hochgeladen",
                                     path=str(uploads.folder(paths))))
    config.save(cfg, paths.config_file)
    login(client)
    r = client.post("/settings/sources/new?type=local", headers=ORIGIN, data={
        "name": "Fotos 2", "path": str(tmp_path), "enabled": "on"}, follow_redirects=False)
    assert r.status_code == 303
    loaded = config.load(paths.config_file)
    assert loaded.source("uploads").enabled and loaded.source("examples") is None


def test_telegram_photo_lands_in_uploads(client, paths, tmp_path):  # noqa: F811
    core = client.app.state.core
    data = make_jpeg(tmp_path / "tg" / "x.jpg").read_bytes()
    name, error = core._store_telegram("telegram-1.jpg", io.BytesIO(data), len(data))
    assert error == "" and name == "telegram-1.jpg"
    cfg = config.load(paths.config_file)
    assert cfg.source("uploads") is not None and cfg.source("uploads").enabled
    assert core.counts().get("uploads") == 1


def test_three_samples_are_shipped():
    assert [p.name for p in uploads.shipped()] == [
        "sample-1-las-vegas.jpg", "sample-2-isle-of-skye.jpg", "sample-3-alta.jpg"]


def test_delete_single_uploaded_pictures(client, paths, tmp_path):  # noqa: F811
    login(client)
    files = [("files", (f"{n}.jpg", jpeg_bytes(tmp_path, f"{n}.jpg"), "image/jpeg"))
             for n in ("a", "b", "c")]
    client.post("/settings/sources/uploads", headers=ORIGIN, files=files)
    core = client.app.state.core
    rows = {r["relpath"]: r["id"] for r in core.conn.execute(
        "SELECT id, relpath FROM images WHERE source_id = 'uploads'")}
    assert 'href="/settings/sources/uploads"' in client.get("/settings/sources").text
    page = client.get("/settings/sources/uploads").text
    assert page.count('name="id"') == 3 and "Uploaded pictures (3)" in page
    assert 'enctype="multipart/form-data"' in page and "Telegram" in page
    r = client.post("/settings/sources/uploads/remove", headers=ORIGIN,
                    data={"id": [rows["a.jpg"], "x"]})
    assert "1 picture deleted." in r.text
    assert sorted(p.name for p in uploads.folder(paths).iterdir()) == ["b.jpg", "c.jpg"]
    b = rows["b.jpg"]
    assert f'action="/image/{b}/delete"' in client.get(f"/image/{b}").text
    r = client.post(f"/image/{rows['b.jpg']}/delete", headers=ORIGIN, follow_redirects=False)
    assert r.status_code == 303
    headers = {"Authorization": f"Bearer {token(paths)}"}
    assert client.delete(f"/api/v1/images/{rows['c.jpg']}", headers=headers).json()["ok"]
    assert list(uploads.folder(paths).iterdir()) == []
    # a picture of another source is never deleted here
    other = core.conn.execute("SELECT id FROM images WHERE source_id != 'uploads'").fetchone()
    if other is not None:
        assert client.delete(f"/api/v1/images/{other[0]}", headers=headers).status_code == 409
        assert uploads.delete(paths, core.conn, [other[0]]) == 0


def test_uploads_gallery_has_pages(client, paths, tmp_path, monkeypatch):  # noqa: F811
    from pishow.server import web

    monkeypatch.setattr(web, "UPLOADS_PER_PAGE", 2)
    login(client)
    files = [("files", (f"{n}.jpg", jpeg_bytes(tmp_path, f"{n}.jpg"), "image/jpeg"))
             for n in ("a", "b", "c", "d", "e")]
    client.post("/settings/sources/uploads", headers=ORIGIN, files=files)
    first = client.get("/settings/sources/uploads").text
    assert first.count('name="id"') == 2 and "Page 1 of 3" in first
    assert 'href="?page=2#gallery"' in first and 'rel="prev"' not in first
    last = client.get("/settings/sources/uploads?page=9").text
    assert last.count('name="id"') == 1 and "Page 3 of 3" in last and 'rel="next"' not in last


def test_uploads_page_without_the_source(client, paths, tmp_path):  # noqa: F811
    cfg = config.load(paths.config_file)
    cfg.sources = [s for s in cfg.sources if s.id != "uploads"]
    config.save(cfg, paths.config_file)
    login(client)
    page = client.get("/settings/sources/uploads")
    assert page.status_code == 200 and 'id="upload"' in page.text
    assert "/settings/sources/uploads/delete" not in page.text
    r = client.post("/settings/sources/uploads", headers=ORIGIN,
                    files={"files": ("ok.jpg", jpeg_bytes(tmp_path), "image/jpeg")})
    assert r.status_code == 200 and config.load(paths.config_file).source("uploads")


def test_upload_needs_a_length(client, paths):  # noqa: F811
    headers = {"Authorization": f"Bearer {token(paths)}",
               "Content-Type": "multipart/form-data; boundary=x"}

    def chunks():
        yield b"--x--\r\n"

    assert client.post("/api/v1/images", headers=headers,
                       content=chunks()).status_code == 411
    assert client.post("/api/v1/images", headers={**headers, "Content-Length": "abc"},
                       content=b"--x--\r\n").status_code in (400, 411)
