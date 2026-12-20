# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""Factory reset at the next start (ADR 0074)."""

from __future__ import annotations

from pishow import config, factory, uploads
from pishow.credentials import CredentialStore


def test_reset_deletes_everything_once_and_the_frame_starts_fresh(paths, tmp_path):
    drive = tmp_path / "usb"
    (drive / "pishow-cache" / "cloud").mkdir(parents=True)
    (drive / "mine.txt").write_text("not ours")
    cfg = config.Config()
    cfg.system.cache_dir = str(drive)
    cfg.system.name = "Wohnzimmer"
    config.save(cfg, paths.config_file)
    CredentialStore(paths.credentials_file).ensure()
    for name in ("pishow.db", "pishow.db-wal", "rclone.conf", "telegram.json"):
        (paths.data_dir / name).write_text("x")
    (paths.data_dir / "uploads").mkdir()
    (paths.data_dir / "uploads" / "a.jpg").write_text("x")
    (paths.data_dir / "tls").mkdir()
    assert not factory.apply_pending(paths)  # no mark: nothing happens
    assert paths.config_file.exists()
    factory.request(paths)
    assert factory.apply_pending(paths)
    assert not factory.apply_pending(paths)  # the other process finds the work done
    assert not paths.config_file.exists() and not paths.credentials_file.exists()
    assert sorted(p.name for p in paths.data_dir.iterdir()) == [factory.LOCK]
    assert not (drive / "pishow-cache").exists() and (drive / "mine.txt").exists()
    uploads.seed(paths)  # then the start continues as after the installation
    assert config.load(paths.config_file).source(uploads.SOURCE_ID) is not None
    assert config.load(paths.config_file).system.name == ""
