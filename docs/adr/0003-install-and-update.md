# 0003 – Install and update with install.sh on Raspberry Pi OS

- Status: accepted; updates from every older release superseded by 0080
- Date: 2026-12-15

## Context

The shared standard (STANDARD.md, section 3) describes a Docker contract for server apps
and `install.sh` for Linux desktop apps. pishow is neither: it is an appliance that draws
directly on the HDMI output of a Raspberry Pi, needs `/dev/dri`, `/dev/cec0`, the video
groups, a sudoers rule for shutdown and systemd units. Users install it on a fresh
Raspberry Pi OS Lite and expect one command, from a Pi Zero to a Pi 5.

## Decision

pishow follows the "Desktop (Linux)" row of the standard, as root:

- Install and update with the same command:
  `curl -fsSL https://github.com/reschcloud/pishow/releases/latest/download/install.sh | sudo sh`.
  Uninstall with `… | sudo sh -s -- --uninstall`; it removes program, units and rules and
  asks before deleting `/etc/pishow` and `/var/lib/pishow` (`--yes` keeps them).
  `--rollback` returns to the previous version; `--source DIR` installs a checkout.
- No Docker (see ADR 0006). No git on the Pi.
- Each version gets its own venv in `/opt/pishow/releases/<version>-<timestamp>`;
  `/opt/pishow/current` points to the active one; the three newest are kept for rollback.
  The switch happens only after the new venv installed and `pishow version` ran.
- The wheel is a release asset (`pishow-X.Y.Z-py3-none-any.whl`) together with
  `install.sh` and `requirements.txt` (exact versions of the pure-Python dependencies,
  used as pip constraints). `install.sh` asks `releases/latest` for the version and falls
  back to `FALLBACK_VERSION`, which `scripts/release.sh` sets.
- Settings survive updates: `/etc/pishow/config.toml`, `credentials.toml` and
  `pishow.env` (`PISHOW_PORT`, `PISHOW_BIND`, `PISHOW_UPDATE_CHECK`) are created once and
  never overwritten. Database migrations run forward at start; there is no downgrade
  except `--rollback` to a version with the same schema.
- The first install generates an admin password and shows it once;
  `sudo pishow passwd` sets a new one. Without shell access, a file
  `pishow-password.txt` on the boot partition (FAT, readable on any computer) sets it at
  the next boot (`pishow-reset-password.service`, runs as root before the server, deletes
  the file); an empty file removes the password so that `/setup` asks for a new one.
- The installer fixes what it can and asks first: a running desktop (switch to console
  boot), a missing or fake KMS driver in `config.txt`.

## Consequences

`install.sh` must work for updates from every older release and stay POSIX `sh`
(shellcheck in CI). Changes to units, rules or the env file need upgrade notes. The
installer cannot be tested in CI; it is tested on real Pis before a release.
