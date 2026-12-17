# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
import pytest

from pishow import config


def test_defaults_when_file_missing(tmp_path):
    cfg = config.load(tmp_path / "missing.toml")
    assert cfg.slideshow.interval_s == 30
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
        config.from_dict({"display": {"on_time": "25:00"}}, strict=True)
    assert err.value.field == "display.on_time"


def test_short_intervals_of_older_releases_become_the_minimum(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text("[slideshow]\ninterval_s = 5\n")
    assert config.load(path).slideshow.interval_s == config.MIN_INTERVAL_S == 15
    with pytest.raises(config.ConfigError):
        config.from_dict({"slideshow": {"interval_s": 5}}, strict=True)
