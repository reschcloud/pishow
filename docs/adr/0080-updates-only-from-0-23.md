# 0080 – Updates only from 0.23.0; settings of older releases are no longer converted

- Status: accepted
- Date: 2026-12-21

## Context

Each release that renamed or replaced a setting added a conversion to `config.load`
(ADR 0021, 0033, 0056, 0072, 0073, 0075 and smaller ones), and the server converted old
state at its start: hidden pictures into the word filter (ADR 0035), a deleted uploads
source back into the configuration (ADR 0064), redirects from moved pages (ADR 0064,
0073). The installer still read the env file of releases before 0.10.7 (ADR 0039).
`config.toml` is rewritten only when a setting is saved, so a frame that updates itself
without anyone saving keeps the old keys for a long time; none of this code could be
removed while ADR 0003 and 0010 asked the installer to update every older release.

pishow is young and has few installations. Every conversion is code that must stay
correct in each release and needs tests, and it makes `config.load` hard to read.

## Decision

- Updates to 0.24.0 and later start at 0.23.0 (`MIN_UPDATE_FROM` in `install.sh`). The
  installer refuses an older installed version before it changes anything, names the
  command to install 0.23.0 first (`--version 0.23.0`) and exits nonzero, also with
  `--unattended`.
- On an update from 0.23.x the installer rewrites `config.toml` once with the code of the
  installed 0.23 release (stopped services, as user `pishow`, before the switch of
  `/opt/pishow/current`). That release still converts every older key, so the file holds
  only keys that 0.24 knows. A file that is not valid TOML stays as it is.
- `config.load` reads only the keys of the current release. Unknown keys are ignored,
  as before; a value out of range falls back to its default (also a display time below
  15 s).
- Removed: the conversions in `config.load`, `schedule.parse_windows` and
  `from_weekdays_weekend`, the start-time steps of ADR 0035 (hidden pictures) and
  ADR 0064 (uploads source), the redirects `/settings/uploads`, `/settings/api` and
  `/settings/logs`, and the take-over of the old env file in `install.sh`.
- Kept: the database migrations (`db.py`) and the handling of rows and cached files of
  older releases in `cache.py`; they cost little and data can wait in a source that is
  switched off.

## Consequences

- `config.load` and its tests become much smaller.
- A frame older than 0.23.0 that updates itself fails the update and reports it (logbook,
  Telegram); the operator installs 0.23.0 once by hand, then updates again.
- A settings backup from before 0.23.0 loses the settings that were renamed since; the
  release notes say so.
- The next time conversions pile up, the same step can raise `MIN_UPDATE_FROM` again with
  a new ADR. The `--unattended` contract of ADR 0010 stays.

## Alternatives considered

- **Keep the conversions for good** – they grow with each release and are tested only by
  their own unit tests.
- **The installer installs 0.23.0 by itself on the way** – a second download and venv
  inside one update, with its own rollback cases, for few installations.
- **Rewrite the file with the new code** – the new code no longer knows the old keys;
  only the old release can convert them.
