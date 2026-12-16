# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""Example pictures for a new frame, so that it shows something before the first source.

At the very first start (no config.toml yet) the pictures shipped in ``pishow/examples``
are copied to ``<data>/examples`` and a local source "examples" is set up for them. Both
processes call ``seed`` before they read the configuration; whichever comes first writes
it. The first own source or upload switches the examples off (``retire``).
"""

from __future__ import annotations

import logging
import os
import shutil
from dataclasses import replace
from importlib import resources
from pathlib import Path

from pishow import config as config_mod
from pishow import imaging
from pishow.config import Config, Source
from pishow.paths import Paths

log = logging.getLogger(__name__)

SOURCE_ID = "examples"


def shipped() -> list[Path]:
    folder = resources.files("pishow").joinpath("examples")
    if not folder.is_dir():
        return []
    return sorted(Path(str(f)) for f in folder.iterdir() if imaging.is_image(f.name))


def _name() -> str:
    lang = os.environ.get("LANG", "")
    return "Beispiele" if lang.startswith("de") else "Examples"


def seed(paths: Paths) -> None:
    """Set up the examples at the very first start; afterwards do nothing."""
    if paths.config_file.exists():
        return
    pictures = shipped()
    if not pictures:
        return
    target = paths.data_dir / "examples"
    target.mkdir(parents=True, exist_ok=True)
    for picture in pictures:
        tmp = target / f".{picture.name}.tmp{os.getpid()}"
        shutil.copyfile(picture, tmp)
        tmp.replace(target / picture.name)
    cfg = Config(sources=[Source(id=SOURCE_ID, name=_name(), type="local", path=str(target))])
    if not paths.config_file.exists():  # the other process may have been faster
        config_mod.save(cfg, paths.config_file)
        log.info("first start: %d example pictures", len(pictures))


def retire(cfg: Config) -> Config:
    """The user adds own pictures: switch the examples off (they can be switched on
    again or deleted under Settings › Picture sources)."""
    examples = cfg.source(SOURCE_ID)
    if examples is None or not examples.enabled:
        return cfg
    return replace(cfg, sources=[replace(s, enabled=False) if s.id == SOURCE_ID else s
                                 for s in cfg.sources])
