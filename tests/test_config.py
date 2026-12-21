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
    path.write_text('[slideshow]\ninterval_s = "x"\nfit = "nope"\nweighted = "maybe"\n')
    cfg = config.load(path)
    assert cfg.slideshow.interval_s == 30
    assert cfg.slideshow.fit == "blur" and not cfg.slideshow.weighted


def test_broken_toml_gives_defaults(tmp_path):
    path = tmp_path / "c.toml"
    path.write_text("[[[ not toml")
    assert config.load(path).slideshow.interval_s == 30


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


def test_one_bad_field_keeps_the_source():
    cfg = config.from_dict({"sources": [
        {"id": "nas", "type": "local", "path": "/srv/a", "min_rating": "lots"},
    ]})
    assert [s.id for s in cfg.sources] == ["nas"]
    assert cfg.sources[0].min_rating == config.Source().min_rating


def test_a_file_that_does_not_parse_is_kept(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text('[[sources]]\nid = "nas"\ntype = "local"\npath = "/srv/a\n')  # no quote
    assert not config.readable(path)
    assert config.load(path).sources == []
    config.save(config.Config(), path)
    assert (tmp_path / "config.toml.broken").read_text().startswith("[[sources]]")
    assert config.readable(path) and config.readable(tmp_path / "missing.toml")


def test_strict_raises():
    with pytest.raises(config.ConfigError) as err:
        config.from_dict({"display": {"schedule": "mon 25:00-07:00"}}, strict=True)
    assert err.value.field == "display.schedule"


def test_older_slideshow_choice_becomes_the_switch_of_each_source(tmp_path):
    cfg = config.from_dict({
        "slideshow": {"sources": ["a"]},
        "sources": [{"id": "a", "type": "local", "path": "/a"},
                    {"id": "b", "type": "local", "path": "/b"},
                    {"id": "c", "type": "local", "path": "/c", "enabled": False}]})
    assert [(s.id, s.enabled) for s in cfg.sources] == [("a", True), ("b", False), ("c", False)]
    config.save(cfg, tmp_path / "config.toml")
    assert "sources = [" not in (tmp_path / "config.toml").read_text().split("[[sources]]")[0]


def test_schedule_is_stored_in_its_shortest_form():
    cfg = config.from_dict({"display": {"schedule": "fri 08:00-10:00 09:00-12:00\n"
                                                    "mon-thu 08:00-12:00\nsat,sun 10:00-11:00"}})
    assert cfg.display.schedule == "mon-fri 08:00-12:00\nsat-sun 10:00-11:00"


def test_keys_of_releases_before_0_23_are_ignored(tmp_path):
    # updates come from 0.23.0 or newer, whose install.sh rewrote the file (ADR 0080)
    path = tmp_path / "config.toml"
    path.write_text('[overlay]\nbackground = 0.3\nqr = true\n[slideshow]\ninterval_s = 5\n'
                    'mix = "weights"\n[display]\nschedule_weekdays = "07:00-09:00"\n',
                    encoding="utf-8")
    cfg = config.load(path)
    assert cfg.overlay.corner == config.Overlay().corner
    assert cfg.slideshow.interval_s == config.Slideshow().interval_s  # out of range
    assert cfg.display.schedule == config.Display().schedule
    config.save(cfg, path)
    assert "schedule_weekdays" not in path.read_text(encoding="utf-8")
