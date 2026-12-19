# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
from pishow import config, geomap


def test_point_on_land_gets_its_country_and_part():
    shapes = geomap.Shapes()
    assert shapes.locate(48.2, 16.37, "AT")[0] == "AT"
    assert shapes.locate(48.85, 2.35)[0] == "FR"  # without a hint too
    assert shapes.locate(45.0, -30.0) is None  # the Atlantic
    # a beach: the simplified coast may miss it, a coast within 50 km counts
    assert shapes.locate(43.5085, 16.4402, "HR")[0] == "HR"


def test_far_parts_of_a_country_are_maps_of_their_own():
    shapes = geomap.Shapes()
    paris = shapes.locate(48.85, 2.35, "FR")
    corsica = shapes.locate(42.0, 9.0, "FR")
    reunion = shapes.locate(-21.1, 55.5, "RE")  # GeoNames code; outline of France
    assert reunion[0] == "FR"
    groups = shapes.groups("FR")
    assert groups[paris[1]] == groups[corsica[1]]  # Corsica belongs to the mainland map
    assert groups[paris[1]] != groups[reunion[1]]
    mainland = shapes.view(*paris)
    assert all(p.box[0] > -10 and p.box[2] < 12 for p in mainland)


def test_a_country_across_180_degrees_stays_in_one_piece():
    shapes = geomap.Shapes()
    parts = shapes.view(*shapes.locate(55.75, 37.6, "RU"))
    west = min(p.box[0] for p in parts)
    east = max(p.box[2] for p in parts)
    assert east - west < 200  # Chukotka east of 180° comes after the rest, not at -180


def test_map_tile_has_the_size_and_a_dot():
    tile = geomap.country_map(48.2, 16.37, 120, "AT")
    assert tile is not None and tile.mode == "RGBA" and max(tile.size) == 120
    reds = [p for p in tile.getdata() if p[3] > 200 and p[0] > 200 and p[1] < 100]
    assert reds  # the red dot
    assert tile.getpixel((0, 0))[3] == 0  # transparent outside the country
    faint = geomap.country_map(48.2, 16.37, 120, "AT", opacity_pct=50)
    assert max(p[3] for p in faint.getdata()) <= 128
    assert geomap.country_map(0, 0, 120) is None and geomap.country_map(95, 0, 120) is None


def test_old_qr_settings_move_to_the_corner(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text('[overlay]\nposition = "top-right"\nqr = true\nqr_position = "top-left"\n'
                    'qr_size_pct = 20\nqr_opacity_pct = 70\nqr_margin_x_pct = 4\n'
                    'qr_text = "https://example.org/"\n', encoding="utf-8")
    ov = config.load(path).overlay
    assert (ov.corner, ov.corner_size_pct, ov.corner_opacity_pct) == ("qr", 20, 70)
    assert ov.corner_margin_x_pct == 4 and ov.qr_text == "https://example.org/"
    path.write_text("[overlay]\nqr = false\n", encoding="utf-8")
    assert config.load(path).overlay.corner == "off"  # it showed nothing: no surprise
    path.write_text("", encoding="utf-8")
    assert config.load(path).overlay.corner == "map"  # a new frame shows the map
    saved = config.Config()
    config.save(saved, path)
    text = path.read_text(encoding="utf-8")
    assert "qr_position" not in text and "\nposition" not in text


def test_a_small_island_does_not_join_far_groups():
    shapes = geomap.Shapes()
    bergen = shapes.locate(60.39, 5.32, "NO")
    svalbard = shapes.locate(78.2, 15.6, "NO")
    groups = shapes.groups("NO")
    assert groups[bergen[1]] != groups[svalbard[1]]  # Bear Island lies between them
    bali, sumatra = shapes.locate(-8.4, 115.2, "ID"), shapes.locate(0.5, 101.4, "ID")
    assert shapes.groups("ID")[bali[1]] == shapes.groups("ID")[sumatra[1]]  # an archipelago
