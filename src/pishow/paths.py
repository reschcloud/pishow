# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""Where pishow keeps its files.

On the Pi: configuration in /etc/pishow, everything else in /var/lib/pishow. For
development both can be moved with PISHOW_CONFIG_DIR and PISHOW_DATA_DIR.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from importlib import resources
from pathlib import Path

# The installed package, with symlinks resolved once at import: the services start through
# /opt/pishow/current, which the installer points to the new release before it restarts
# them. Reading templates, texts and static files through that link would mix the new
# files with the old code still running (error 500 during an update).
PACKAGE_DIR = Path(str(resources.files("pishow"))).resolve()


@dataclass(frozen=True)
class Paths:
    config_dir: Path
    data_dir: Path

    @property
    def config_file(self) -> Path:
        return self.config_dir / "config.toml"

    @property
    def credentials_file(self) -> Path:
        return self.config_dir / "credentials.toml"

    @property
    def database(self) -> Path:
        return self.data_dir / "pishow.db"

    @property
    def library(self) -> Path:
        """Synchronized copies of remote sources, one folder per source id."""
        return self.data_dir / "library"

    @property
    def thumbs(self) -> Path:
        return self.data_dir / "cache" / "thumbs"

    @property
    def rclone_config(self) -> Path:
        return self.data_dir / "rclone.conf"

    @property
    def tls_dir(self) -> Path:
        """Self-signed certificate and key of the HTTPS listener (key mode 0600)."""
        return self.data_dir / "tls"

    @property
    def sync_logs(self) -> Path:
        return self.data_dir / "sync-logs"

    @property
    def display_socket(self) -> Path:
        # Unix socket paths are limited to 107 bytes; PISHOW_SOCKET helps deep dev folders
        return Path(os.environ.get("PISHOW_SOCKET") or self.data_dir / "display.sock")

    def ensure(self) -> None:
        for d in (self.config_dir, self.data_dir, self.library, self.thumbs, self.sync_logs):
            d.mkdir(parents=True, exist_ok=True)


def default_paths() -> Paths:
    return Paths(
        config_dir=Path(os.environ.get("PISHOW_CONFIG_DIR", "/etc/pishow")),
        data_dir=Path(os.environ.get("PISHOW_DATA_DIR", "/var/lib/pishow")),
    )
