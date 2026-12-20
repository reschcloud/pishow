# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from pishow.paths import Paths


@pytest.fixture
def paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Paths:
    p = Paths(config_dir=tmp_path / "etc", data_dir=tmp_path / "var")
    monkeypatch.setenv("PISHOW_CONFIG_DIR", str(p.config_dir))
    monkeypatch.setenv("PISHOW_DATA_DIR", str(p.data_dir))
    p.ensure()
    return p


def make_jpeg(path: Path, size: tuple[int, int] = (64, 48), exif: dict[int, object] | None = None,
              color: tuple[int, int, int] = (200, 100, 50)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", size, color)
    ex = Image.Exif()
    sub = {}
    for tag, value in (exif or {}).items():
        if tag in (0x9003, 0x829A, 0x829D, 0x8827, 0x920A, 0xA434):
            sub[tag] = value
        else:
            ex[tag] = value
    if sub:
        ex[0x8769] = sub
    img.save(path, "JPEG", exif=ex.tobytes())
    return path


@pytest.fixture(autouse=True)
def _ram_dir(tmp_path_factory, monkeypatch):
    """Originals wait in memory on the frame (ADR 0069); in tests in a folder of their own,
    not in the real /dev/shm."""
    from pishow import cache

    monkeypatch.setattr(cache, "RAM_DIR", tmp_path_factory.mktemp("shm"))
