# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
import pytest

from pishow import config


def test_defaults_when_file_missing(tmp_path):
    cfg = config.load(tmp_path / "missing.toml")
    assert cfg.slideshow.interval_s == 30
    assert cfg.system.cache_scale and cfg.system.cache_jpeg_quality == 90
    assert cfg.sources == []


def test_invalid_values_fall_back_to_defaults(tmp_path):
    path = tmp_path / "c.toml"
    path.write_text('[slideshow]\ninterval_s = "x"\norder = "nope"\nfit = "cover"\n')
    cfg = config.load(path)
    assert cfg.slideshow.interval_s == 30
    assert cfg.slideshow.order == "shuffle"
    assert cfg.slideshow.fit == "cover"


def test_broken_toml_gives_defaults(tmp_path):
    path = tmp_path / "c.toml"
    path.write_text("[[[ not toml")
    assert config.load(path).slideshow.order == "shuffle"


def test_tolerant_config_handles_wrong_section_types_and_nonfinite_integers(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text("sources = 1\n[system]\nmax_file_mb = inf\nname = 'Frame'\n")
    cfg = config.load(path)
    assert cfg.sources == [] and cfg.system.max_file_mb == config.System().max_file_mb
    assert cfg.system.name == "Frame"
    for data in ({"sources": 1}, {"system": {"max_file_mb": float("inf")}}, {"system": []}):
        with pytest.raises(config.ConfigError):
            config.from_dict(data, strict=True)


def test_roundtrip(tmp_path):
    cfg = config.Config()
    cfg.overlay.template = "{title}\n{date}"
    cfg.sources.append(config.Source(id="nas", name="NAS", type="smb", host="nas", share="fotos"))
    path = tmp_path / "c.toml"
    config.save(cfg, path)
    again = config.load(path)
    assert again == cfg


def test_invalid_source_is_skipped():
    cfg = config.from_dict({"sources": [
        {"id": "ok", "type": "local", "path": "/srv/a"},
        {"id": "bad", "type": "local", "path": "relative"},
        {"id": "ok", "type": "local", "path": "/srv/b"},
    ]})
    assert [s.id for s in cfg.sources] == ["ok"]


def test_strict_raises():
    with pytest.raises(config.ConfigError) as err:
        config.from_dict({"display": {"schedule_weekdays": "25:00-07:00"}}, strict=True)
    assert err.value.field == "display.schedule_weekdays"


def test_short_intervals_of_older_releases_become_the_minimum(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text("[slideshow]\ninterval_s = 5\n")
    assert config.load(path).slideshow.interval_s == config.MIN_INTERVAL_S == 15
    with pytest.raises(config.ConfigError):
        config.from_dict({"slideshow": {"interval_s": 5}}, strict=True)


def test_older_slideshow_choice_becomes_the_switch_of_each_source(tmp_path):
    cfg = config.from_dict({
        "slideshow": {"sources": ["a"]},
        "sources": [{"id": "a", "type": "local", "path": "/a"},
                    {"id": "b", "type": "local", "path": "/b"},
                    {"id": "c", "type": "local", "path": "/c", "enabled": False}]})
    assert [(s.id, s.enabled) for s in cfg.sources] == [("a", True), ("b", False), ("c", False)]
    config.save(cfg, tmp_path / "config.toml")
    assert "sources = [" not in (tmp_path / "config.toml").read_text().split("[[sources]]")[0]


def test_older_picture_addresses_and_file_limits():
    cfg = config.from_dict({"sources": [
        {"id": "cam", "type": "image_url", "urls": "https://a.example/1.jpg\nhttps://b/2.jpg",
         "keep": 5, "max_age_min": 60, "max_file_mb": 300},
        {"id": "nas", "type": "webdav", "url": "https://nas.example/dav", "max_file_mb": 20}]})
    assert [s.id for s in cfg.sources] == ["cam", "nas"]
    assert cfg.source("cam").url == "https://a.example/1.jpg"  # the first address stays
    assert cfg.system.max_file_mb == 300  # the largest limit of before (ADR 0033)
    assert config.from_dict({}).system.max_file_mb == 100


def test_old_display_times_become_weekday_and_weekend_schedule():
    cfg = config.from_dict({"display": {"on_time": "06:00", "off_time": "22:00"}})
    assert cfg.display.schedule_weekdays == "06:00-22:00"
    assert cfg.display.schedule_weekend == "06:00-22:00"
    assert cfg.display.dim_enabled is False
