# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""Webcam directories (ADR 0081): the lists, the rows and the fresh pictures."""

import json

import pytest

from pishow import cache, config, db
from pishow.playlist import Playlist, load_candidates
from pishow.sources import download, webcams

from .conftest import make_jpeg

ANSWERS = {
    "fotowebcam": {"cams": [
        {"id": "garda", "title": "Bardolino - Lago di Garda", "keywords": "Gardasee,Italien",
         "imgurl": "https://www.foto-webcam.eu/webcam/garda/current/400.jpg",
         "country": "it", "latitude": 45.5, "longitude": 10.7, "offline": False},
        {"id": "gone", "title": "Offline", "offline": True,
         "imgurl": "https://www.foto-webcam.eu/webcam/gone/current/400.jpg"},
        {"id": "partner", "title": "Partner", "imgurl": "https://terra-hd.com/x/400.jpg"},
    ]},
    "vegvesen": {"features": [
        {"geometry": {"coordinates": [7.1, 60.9]}, "properties": {
            "cameraId": "1429020_1", "description": "Flåm", "roadNumber": "E16",
            "orientationDescription": "Aurland",
            "stillImageUrl": "https://kamera.atlas.vegvesen.no/api/images/1429020_1"}},
        {"geometry": {"coordinates": [7, 60]}, "properties": {"cameraId": "x_1",
                                                              "description": "No picture"}},
    ]},
    "digitraffic": {"features": [
        {"geometry": {"coordinates": [24.0, 60.1, 0]}, "properties": {
            "name": "vt2_Karkkila_Korpi", "collectionStatus": "GATHERING",
            "presets": [{"id": "C0150401", "inCollection": True},
                        {"id": "C0150402", "inCollection": True},
                        {"id": "C0150409", "inCollection": False}]}},
        {"properties": {"name": "kt1_Off", "collectionStatus": "REMOVED_TEMPORARILY",
                        "presets": [{"id": "C9", "inCollection": True}]}},
    ]},
    "hpwren": 'var sites = {"mlo": {"name": "Mount Laguna", "lat": 32.8, "long": -116.4, '
              '"cams": {"mlo-n-mobo-c": {"name": "Mount Laguna Observatory", "imager": '
              '"color", "owner": "hpwren", "active": "y", "experimental": "n"}, '
              '"mlo-n-mobo-m": {"imager": "monochrome", "owner": "hpwren", "active": "y", '
              '"experimental": "n"}, "mlo-ptz": {"imager": "color", "owner": "alert", '
              '"active": "y", "experimental": "n"}}}};',
    "nps": {"data": [
        {"id": "ABC-1", "title": "Half Dome", "status": "Active", "isStreaming": False,
         "url": "https://www.nps.gov/media/webcam/view.htm?id=ABC-1",
         "relatedParks": [{"fullName": "Yosemite National Park"}],
         "latitude": "37.7", "longitude": "-119.5"},
        {"id": "S-2", "title": "Stream", "status": "Active", "isStreaming": True,
         "url": "https://www.nps.gov/media/webcam/view.htm?id=S-2"},
        {"id": "AQ", "title": "Air", "status": "Active", "isStreaming": False,
         "url": "https://www.nps.gov/subjects/air/webcams.htm?site=yose"},
    ]},
    "trafikverket": {"RESPONSE": {"RESULT": [{"Camera": [
        {"Id": "SE_1", "Name": "Falutorget Norra", "Type": "Trafikflödeskamera",
         "HasFullSizePhoto": True, "Geometry": {"WGS84": "POINT (11.98 57.71)"},
         "PhotoUrl": "https://api.trafikinfo.trafikverket.se/v2/Images/data/"
                     "road.infrastructure.camera/TrafficFlowCamera_39636048.jpg"},
        {"Id": "SE_2", "Name": "Small", "HasFullSizePhoto": False,
         "PhotoUrl": "https://api.trafikinfo.trafikverket.se/v2/Images/x/Small_1.jpg"},
    ]}]}},
    "chmi": [{"name": "Sněžka", "name2": "Snezka", "file": "snezka", "lat": "50.73",
              "lon": "15.74", "vyska": "1603"}],
    "meteogalicia": {"listaCamaras": [
        {"identificador": 10901, "nomeCamara": "Burela", "concello": "Burela",
         "provincia": "Lugo", "lat": 43.6, "lon": -7.3, "imaxeCamara":
         "https://www.meteogalicia.gal/datosred/camaras/MeteoGalicia/Burela/ultima.jpg"},
        {"nomeCamara": "Elsewhere", "imaxeCamara": "https://example.org/x/ultima.jpg"}]},
    "opendatahub": {"Items": [
        {"Id": "DSS_1", "Active": True, "Source": "dss", "Webcamname": {"de": "Seceda"},
         "Webcamurl": "https://panodata.panomax.com/cams/1/seceda.jpg",
         "GpsInfo": [{"Latitude": 46.6, "Longitude": 11.7, "Altitude": 2500.0}],
         "LicenseInfo": {"License": "CC0", "LicenseHolder": "https://www.dolomitisuperski.com"}},
        {"Id": "FERATEL_1", "Active": True, "Source": "feratel", "Webcamname": {"de": "F"},
         "Webcamurl": "https://x.org/a.jpg", "LicenseInfo": {"License": "CC0"}},
        {"Id": "IDM_1", "Active": True, "Source": "idm", "Webcamname": {"de": "No licence"},
         "Webcamurl": "https://x.org/b.jpg", "LicenseInfo": {}},
        {"Id": "LTS_1", "Active": True, "Source": "lts", "Webcamname": {"de": "Page"},
         "Webcamurl": "https://x.org/viewer?cam=1", "LicenseInfo": {"License": "CC0"}}]},
    "arso": ('<?xml version="1.0" encoding="UTF-8"?><data><metData>'
             "<domain_longTitle>Kredarica</domain_longTitle>"
             "<domain_meteosiId>KREDA-ICA_</domain_meteosiId><domain_lat>46.38</domain_lat>"
             "<domain_lon>13.85</domain_lon><domain_altitude>2513</domain_altitude>"
             '<webcam view-direction="n">KREDA-ICA_dir/siwc_20261221-1200_KREDA-ICA_n.jpg'
             '</webcam><webcam view-direction="sw">KREDA-ICA_dir/siwc_20261221-1200_'
             "KREDA-ICA_sw.jpg</webcam></metData><metData>"
             "<domain_meteosiId>NOCAM_</domain_meteosiId></metData></data>"),
}


WINDY_CAMERA = {"webcamId": 1179853135, "status": "active", "images": {
    "current": {"icon": "https://imgproxy.windy.com/i.jpg?token=a",
                "preview": "https://imgproxy.windy.com/p.jpg?token=b",
                "thumbnail": "https://imgproxy.windy.com/t.jpg?token=c"},
    "sizes": {"icon": {"width": 48}, "preview": {"width": 400}, "thumbnail": {"width": 200}}}}


def windy_page(url):
    """60 cameras in two pages; every tenth one is not active."""
    from urllib.parse import parse_qs, urlsplit

    offset = int(parse_qs(urlsplit(url).query)["offset"][0])
    cams = [{"webcamId": 1000 + n, "status": "inactive" if n % 10 == 9 else "active",
             "title": f"Lake {n}" if n % 2 else f"Peak {n}",
             "location": {"city": "Zell", "region": "Salzburg", "country": "Austria",
                          "country_code": "AT", "latitude": 47.3, "longitude": 12.8}}
            for n in range(offset, min(offset + webcams.WINDY_PAGE, 60))]
    return {"total": 60, "webcams": cams}


@pytest.fixture
def answers(monkeypatch):
    asked: list[tuple[str, dict]] = []

    def fake(url, headers=None, limit=webcams.MAX_LIST_BYTES, data=None):
        asked.append((url, {**(headers or {}), **({"body": data.decode()} if data else {})}))
        if url == webcams.PICTURES["opendatahub"].format(id="DSS_1"):
            return json.dumps(ANSWERS["opendatahub"]["Items"][0]).encode()
        if url == webcams.PICTURES["arso"].format(id="KREDA-ICA"):
            return ANSWERS["arso"].encode()
        if "view.htm" in url:
            return (b'<div><img alt="" class="Multimedia__Webcam" id="webcamRefreshImage" '
                    b'src="https&#x3a;&#x2f;&#x2f;www.nps.gov&#x2f;webcams-yose&#x2f;hd.jpg" />')
        for name, url_ in webcams.LISTS.items():
            if url == url_:
                data = ANSWERS[name]
                return (data if isinstance(data, str) else json.dumps(data)).encode()
        if url.startswith(webcams.LISTS["windy"] + "?"):
            return json.dumps(windy_page(url)).encode()
        if url.startswith(webcams.LISTS["windy"] + "/"):
            return json.dumps(WINDY_CAMERA).encode()
        raise AssertionError(url)

    monkeypatch.setattr(webcams, "_get", fake)
    monkeypatch.setattr(webcams, "_key", lambda src, paths: "KEY")
    webcams._page_urls.clear()
    return asked


def source(directory, **kw):
    return config.Source(id="cams", name="Cams", type="webcams", directory=directory, **kw)


@pytest.mark.parametrize(("directory", "ids"), [
    ("fotowebcam", ["garda"]), ("vegvesen", ["1429020_1"]),
    ("digitraffic", ["C0150401", "C0150402"]), ("hpwren", ["mlo-n-mobo-c"]),
    ("nps", ["ABC-1"]), ("trafikverket", ["TrafficFlowCamera_39636048"]),
    ("chmi", ["snezka"]), ("meteogalicia", ["Burela"]), ("opendatahub", ["DSS_1"]),
    ("arso", ["KREDA-ICA_n", "KREDA-ICA_sw"])])
def test_each_directory_lists_its_open_cameras(answers, directory, ids):
    cams = webcams.list_cameras(source(directory), None)
    assert [c.id for c in cams] == ids
    assert all(c.title and c.lat is not None and c.lon is not None for c in cams)


def test_names_places_and_filter(answers):
    garda = webcams.list_cameras(source("fotowebcam"), None)[0]
    assert (garda.place, garda.keywords) == ("", "Gardasee, Italien, IT")
    flam = webcams.list_cameras(source("vegvesen"), None)[0]
    assert (flam.title, flam.place) == ("Flåm", "E16 · → Aurland")
    fin = webcams.list_cameras(source("digitraffic"), None)
    assert [c.title for c in fin] == ["Karkkila Korpi (1/2)", "Karkkila Korpi (2/2)"]
    assert fin[0].place == "VT2"
    assert webcams.list_cameras(source("hpwren"), None)[0].title == \
        "Mount Laguna Observatory (N)"
    # a camera passes when its name, place or keywords contain one of the words
    assert [c.id for c in webcams.list_cameras(source("fotowebcam", path="tirol, italien"),
                                               None)] == ["garda"]
    assert webcams.list_cameras(source("fotowebcam", path="Tirol"), None) == []


def test_a_strange_answer_is_an_error_not_an_empty_directory(answers, monkeypatch):
    monkeypatch.setitem(ANSWERS, "vegvesen", {"features": "nope"})
    with pytest.raises(webcams.WebcamError):
        webcams.list_cameras(source("vegvesen"), None)
    monkeypatch.setitem(ANSWERS, "vegvesen", {"features": []})
    with pytest.raises(webcams.WebcamError):
        webcams.list_cameras(source("vegvesen"), None)


def test_nps_needs_its_key_and_reads_the_camera_page(answers, monkeypatch):
    src = source("nps")
    assert webcams.picture_url(src, "ABC-1.jpg") == "https://www.nps.gov/webcams-yose/hd.jpg"
    assert webcams.picture_url(src, "ABC-1.jpg") == "https://www.nps.gov/webcams-yose/hd.jpg"
    assert sum("view.htm" in url for url, _ in answers) == 1  # the page is asked once
    assert all(url != webcams.LISTS["nps"] for url, _ in answers)  # no list request
    webcams.list_cameras(src, None)
    assert next(h for url, h in answers if url == webcams.LISTS["nps"])["X-Api-Key"] == "KEY"
    monkeypatch.setattr(webcams, "_key", lambda src, paths: "")
    with pytest.raises(webcams.WebcamError, match="HTTP 401"):
        webcams.list_cameras(src, None)
    assert webcams.page_picture("<img src='x.jpg'>") == ""
    with pytest.raises(webcams.WebcamError):
        webcams.picture_url(src, "../etc.jpg")


def test_windy_pages_through_the_list_and_asks_each_picture_with_the_key(answers,
                                                                      monkeypatch):
    src = source("windy", path="at, mountain, lake 1")
    cams = webcams.list_cameras(src, None)
    lists = [(url, h) for url, h in answers if "?" in url]
    assert len(lists) == 2 and all(h["x-windy-api-key"] == "KEY" for _, h in lists)
    assert "countries=AT" in lists[0][0] and "categories=mountain" in lists[0][0]
    assert "offset=50" in lists[1][0]
    # the free words filter the names; countries and categories went to Windy
    assert cams and all(c.title.startswith("Lake") for c in cams)
    assert "1009" not in [c.id for c in cams]  # not active
    assert cams[0].place == "Zell · Salzburg · Austria"
    assert webcams.windy_query("AT, ch, Beach, Garda") == (["AT", "CH"], ["beach"], ["garda"])
    # the largest picture, asked again only after 5 minutes (its token ends after 10)
    assert webcams.picture_url(src, "1001.jpg", "paths") == \
        "https://imgproxy.windy.com/p.jpg?token=b"
    webcams.picture_url(src, "1001.jpg", "paths")
    assert sum("1001?include=images" in url for url, _ in answers) == 1
    assert webcams.windy_picture({"images": {"current": {"x": "http://a/b.jpg"}}}) == ""
    monkeypatch.setattr(webcams, "_key", lambda src, paths: "")
    with pytest.raises(webcams.WebcamError, match="HTTP 401"):
        webcams.list_cameras(src, None)


def test_the_new_directories_name_places_credits_and_pictures(answers, monkeypatch):
    swe = webcams.list_cameras(source("trafikverket"), None)[0]
    assert (swe.lat, swe.lon, swe.keywords) == (57.71, 11.98, "Trafikflödeskamera")
    body = next(h["body"] for url, h in answers if url == webcams.LISTS["trafikverket"])
    assert 'authenticationkey="KEY"' in body and "<EQ name=\"Active\" value=\"true\"/>" in body
    assert webcams.picture_url(source("trafikverket"), swe.relpath).endswith(
        "/road.infrastructure.camera/TrafficFlowCamera_39636048_fullsize.jpg")
    monkeypatch.setattr(webcams, "_key", lambda src, paths: 'a"b')  # escaped, not broken
    webcams.list_cameras(source("trafikverket"), None)
    assert "authenticationkey='a\"b'" in answers[-1][1]["body"]
    monkeypatch.setattr(webcams, "_key", lambda src, paths: "KEY")
    cz = webcams.list_cameras(source("chmi"), None)[0]
    assert (cz.title, cz.place) == ("Sněžka", "1603 m")
    assert webcams.picture_url(source("chmi"), cz.relpath).endswith("/kam/snezka.jpg")
    gal = webcams.list_cameras(source("meteogalicia"), None)[0]
    assert (gal.title, gal.place) == ("Burela", "Burela · Lugo")
    assert webcams.picture_url(source("meteogalicia"), gal.relpath).endswith(
        "/MeteoGalicia/Burela/ultima.jpg")
    # South Tyrol: only active CC0 records with a picture file; the operator is named
    odh = webcams.list_cameras(source("opendatahub"), None)[0]
    assert (odh.title, odh.place, odh.lat) == ("Seceda", "2500 m", 46.6)
    assert odh.credit == "Open Data Hub Südtirol, CC0 · dolomitisuperski.com"
    assert webcams.picture_url(source("opendatahub"), odh.relpath) == \
        "https://panodata.panomax.com/cams/1/seceda.jpg"
    # ARSO: one camera per view; the picture is the newest one named in the station file
    kre = webcams.list_cameras(source("arso"), None)
    assert [(c.title, c.place) for c in kre] == [("Kredarica (N)", "2513 m"),
                                                ("Kredarica (SW)", "2513 m")]
    assert webcams.picture_url(source("arso"), "KREDA-ICA_sw.jpg") == (
        webcams.ARSO_PICTURES + "KREDA-ICA_dir/siwc_20261221-1200_KREDA-ICA_sw.jpg")
    with pytest.raises(webcams.WebcamError):
        webcams._xml(b'<!DOCTYPE x [<!ENTITY a "aaaa">]><x>&a;</x>')


def test_the_operator_credit_of_a_camera_replaces_the_directory_credit(answers, paths):
    conn = db.open_db(paths.database)
    src = source("opendatahub")
    cache.apply_webcams(conn, paths, src, webcams.list_cameras(src, None))
    assert conn.execute("SELECT artist FROM images").fetchone()[0] == \
        "Open Data Hub Südtirol, CC0 · dolomitisuperski.com"


def test_picture_addresses_and_headers():
    assert webcams.picture_url(source("vegvesen"), "1429020_1.jpg") == \
        "https://kamera.atlas.vegvesen.no/api/images/1429020_1"
    assert webcams.picture_url(source("fotowebcam"), "garda.jpg").endswith(
        "/webcam/garda/current/1920.jpg")
    assert webcams.headers(source("digitraffic"))["Digitraffic-User"] == "pishow"
    assert "Digitraffic-User" not in webcams.headers(source("hpwren"))


def test_rows_follow_the_list_and_are_written_only_when_they_change(answers, paths):
    conn = db.open_db(paths.database)
    src = source("vegvesen")
    cams = webcams.list_cameras(src, None)
    result = cache.apply_webcams(conn, paths, src, cams)
    assert result.added == 1
    row = conn.execute("SELECT * FROM images WHERE source_id = 'cams'").fetchone()
    assert (row["relpath"], row["title"], row["place"], row["artist"], row["remote"]) == (
        "1429020_1.jpg", "Flåm", "E16 · → Aurland", "Statens vegvesen, NLOD", 1)
    assert (row["gps_lat"], row["gps_lon"]) == (60.9, 7.1)
    # a loaded picture has its size: the next listing must not count it as changed
    conn.execute("UPDATE images SET size = 1234, mtime = 99, cached_at = 1")
    conn.commit()
    before = conn.total_changes
    again = cache.apply_webcams(conn, paths, src, cams)
    assert (again.changed, conn.total_changes) == (0, before)
    # a renamed camera is updated; one the list no longer has leaves
    cams[0].title = "Flåm sentrum"
    cache.apply_webcams(conn, paths, src, cams)
    assert conn.execute("SELECT title FROM images").fetchone()[0] == "Flåm sentrum"
    assert cache.apply_webcams(conn, paths, src, []).removed == 1


def _fake_fetch(monkeypatch, color, calls):
    def fetch_image(url, dest, state, max_file, user="", password="", now=None,
                    timeout=20, verify_tls=True, extra=None):
        calls.append((url, extra))
        if url.endswith("404"):
            raise download.DownloadError("HTTP 404")
        if url.endswith("down"):
            raise download.DownloadError("timed out")
        path = dest / f"pic-{len(calls)}.jpg"
        make_jpeg(path, (320, 180), color=color)
        return path

    monkeypatch.setattr(download, "fetch_image", fetch_image)


def test_fetch_loads_fresh_keeps_the_directory_fields_and_skips_dark_pictures(
        answers, paths, monkeypatch):
    conn = db.open_db(paths.database)
    src = source("vegvesen")
    cfg = config.Config(sources=[src])
    cache.apply_webcams(conn, paths, src, webcams.list_cameras(src, None))
    row = conn.execute("SELECT * FROM images").fetchone()
    calls: list = []
    _fake_fetch(monkeypatch, (180, 200, 220), calls)
    path = cache.fetch(conn, paths, cfg, row)
    assert path.is_file() and calls[0][0].endswith("/api/images/1429020_1")
    row = conn.execute("SELECT * FROM images").fetchone()
    assert (row["title"], row["width"], row["fingerprint"]) == ("Flåm", 320, None)
    assert row["taken_at"]  # when the picture changed: the webcam's time
    _fake_fetch(monkeypatch, (5, 5, 5), calls)
    with pytest.raises(cache.FetchError) as dark:
        cache.fetch(conn, paths, cfg, row)
    assert str(dark.value) == "dark" and not dark.value.offline


def test_one_broken_camera_does_not_take_the_source_offline(paths, monkeypatch):
    conn = db.open_db(paths.database)
    src = source("hpwren")
    cfg = config.Config(sources=[src])
    calls: list = []
    _fake_fetch(monkeypatch, (180, 180, 180), calls)
    cams = [webcams.Camera("cam404", "A"), webcams.Camera("camdown", "B")]
    cache.apply_webcams(conn, paths, src, cams)
    monkeypatch.setattr(webcams, "picture_url",
                        lambda s, rel, *_: "https://x.invalid/" + rel.removesuffix(".jpg")[3:])
    rows = {r["relpath"]: r for r in conn.execute("SELECT * FROM images")}
    with pytest.raises(cache.FetchError) as missing:
        cache.fetch(conn, paths, cfg, rows["cam404.jpg"])
    assert not missing.value.offline
    with pytest.raises(cache.FetchError) as down:
        cache.fetch(conn, paths, cfg, rows["camdown.jpg"])
    assert down.value.offline


def test_webcam_copies_live_in_memory_and_only_the_newest_stay(paths, monkeypatch):
    """ADR 0082: a webcam picture is loaded for each showing; its copy goes to memory, an
    old copy on the card goes, and the cache on the card does not count it."""
    conn = db.open_db(paths.database)
    src = source("hpwren")
    cfg = config.Config(sources=[src])
    calls: list = []
    _fake_fetch(monkeypatch, (180, 180, 180), calls)
    monkeypatch.setattr(cache, "_available_memory", lambda: 1024**3)
    monkeypatch.setattr(cache, "FRESH_S", 0)
    monkeypatch.setattr(webcams, "picture_url", lambda s, rel, *_: "https://x.invalid/" + rel)
    cache.apply_webcams(conn, paths, src, [webcams.Camera(f"c{i}", "A") for i in range(4)])
    old = paths.library / "cams" / "c0.jpg"  # a copy of an older release on the card
    make_jpeg(old)
    conn.execute("UPDATE images SET path = ?, cached_at = 1 WHERE relpath = 'c0.jpg'",
                 (str(old),))
    ram = cache.ram_folder() / cache.LIVE_FOLDER
    shown = [cache.fetch(conn, paths, cfg, r) for r in
             conn.execute("SELECT * FROM images ORDER BY relpath").fetchall()]
    assert all(p.is_relative_to(ram) for p in shown) and not old.exists()
    assert sorted(p.name for p in (ram / "cams").iterdir()) == ["c2.jpg", "c3.jpg"]
    assert cache.usage(conn) == (0, 0) and cache.usage_by_source(conn) == {}


def test_the_webcam_spotlight_shuffles_webcams(paths):
    conn = db.open_db(paths.database)
    src = source("hpwren", enabled=False)
    cache.apply_webcams(conn, paths, src, [webcams.Camera(f"c{i}", f"C{i}") for i in range(5)])
    assert all(c.live for c in load_candidates(conn, {"cams": 0}, live={"cams"}))
    cands = load_candidates(conn, {"cams": 0})
    playlist = Playlist(lambda: cands, "shuffle", adhoc="webcams")
    seen = {playlist.next() for _ in range(5)}
    assert len(seen) == 5 and playlist.adhoc_remaining() == 0


def test_config_of_a_webcam_directory():
    src = source("nps", interval_min=30)
    with pytest.raises(config.ConfigError, match="interval_too_short_webcams"):
        config.validate_source(src, set())
    src.interval_min = 1440
    config.validate_source(src, set())
    assert src.synced and src.live and not src.on_demand
    assert config.Config(sources=[src]).is_live("cams")
