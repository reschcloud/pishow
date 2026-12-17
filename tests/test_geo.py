# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
from pishow import db, geo, overlay


def test_nearest_town_offline():
    places = geo.places()
    assert places.nearest(47.66, 9.17) == ("Konstanz", "DE")
    assert places.nearest(45.0, -30.0) is None  # the middle of the Atlantic
    assert places.nearest(0, 0) is None  # no position, not a place
    assert places.nearest(91, 0) is None
    assert geo.label("de", "Konstanz", "DE") == "Konstanz, Deutschland"
    assert geo.label("en", "Konstanz", "DE") == "Konstanz, Germany"
    assert geo.label("en", "", "DE") == ""


def test_rows_get_their_place_once_and_the_picture_wins(paths):
    conn = db.open_db(paths.database)
    for i, (lat, lon, place) in enumerate([(47.66, 9.17, None), (45.0, -30.0, None),
                                           (47.66, 9.17, "Insel Mainau")]):
        conn.execute("INSERT INTO images (source_id, path, relpath, size, mtime, status, "
                     "indexed_at, gps_lat, gps_lon, place) VALUES "
                     "('s', ?, ?, 1, 0, 'ok', '', ?, ?, ?)", (f"/p{i}", f"p{i}", lat, lon, place))
    assert geo.fill(conn) == 3
    assert geo.fill(conn) == 0  # looked up once, also where there is no town
    rows = [dict(r) for r in conn.execute("SELECT * FROM images ORDER BY id")]
    assert [(r["geo_place"], r["geo_country"]) for r in rows] == [
        ("Konstanz", "DE"), ("", None), ("Konstanz", "DE")]
    assert overlay.values(rows[0], "de")["place"] == "Konstanz, Deutschland"
    assert overlay.values(rows[0], "de", gps_place=False)["place"] == ""
    assert overlay.values(rows[1], "de")["place"] == ""
    assert overlay.values(rows[2], "de")["place"] == "Insel Mainau"
