# 0010 – pishow updates itself from the web interface and, if switched on, in a time window

- Status: accepted; updates from every older release superseded by 0080
- Date: 2026-12-16
- Supersedes: [0004](0004-update-check.md)

## Context

ADR 0004 only informs about new releases; installing them needs SSH and the install
command. A picture frame is set up once, often for someone who never opens a shell, so
updates (and with them security fixes) are rarely installed. The shared standard
(STANDARD.md, section 4) says an app never installs anything automatically; pishow
deviates from that on purpose, but only after the user has switched it on.

The update itself must run as root (apt packages, units, sudoers rule) and restarts
pishow-server, so it cannot run inside the server process: systemd stops every process in
the service's cgroup when it restarts it. A broken release must not leave the frame dark.

## Decision

- The update check stays as in ADR 0004 (GitHub `releases/latest` at most once a day,
  nothing but the `User-Agent` sent, `PISHOW_UPDATE_CHECK` and the setting switch it off,
  development builds do not check, version and hint in the footer).
- **Update now**: Settings › System › pishow updates shows a button when a newer release
  is known; the API has `GET|POST /api/v1/system/update`. Admin only.
- **Automatic**: setting `system.auto_update` (off by default) with a time window
  `system.update_from`–`system.update_until` (local time, default 03:00–05:00). The server
  checks every 5 minutes and starts the update when a newer release is known, the clock
  is in the window and synchronized, and no update runs. It needs the daily check; with
  the check off there is no automatic update.
- The server starts the fixed root unit `pishow-update.service` through one more sudoers
  entry (`systemctl start --no-block pishow-update.service`, no arguments). The unit runs
  `/usr/local/sbin/pishow-self-update`, which downloads the latest `install.sh` from the
  GitHub release and runs it with `--unattended`. That is exactly the documented manual
  update; the pishow user cannot choose what is installed.
- `--unattended` answers every question of the installer with no, does not generate a
  password, and returns to the previous release (exit code 3) if the new one does not
  answer on `/healthz` within a minute. The release it comes from is never deleted.
- The unit writes its output to `/var/log/pishow-update.log` (root:pishow, 0640); the last
  line says `ok`, `rolled back` or `failed`. The web interface shows that result and the
  log, and polls while the update runs.
- An automatic attempt is recorded per version (`/var/lib/pishow/self-update.json`); the
  same version is never tried twice by itself. "Update now" can always try again.

## Consequences

- The frame is dark for about a minute during an update (on a Pi Zero longer, while apt
  and pip run); the default window lies in the night, when the schedule usually has the
  display off.
- A power loss during apt/dpkg can still damage the system; the risk is the same as for
  the manual update.
- Installations from before this ADR need the install command once more to get the unit,
  helper and sudoers entry (upgrade notes); until then the web interface says so.
- `install.sh` must keep the `--unattended` contract (no questions, exit 3 after a
  rollback) for every future release, because older helpers run the newest installer.

## Alternatives considered

- **Running install.sh from the server through sudo** – it would be killed when the
  installer restarts pishow-server; and sudo for a script with arguments is harder to
  restrict.
- **`systemd-run` with a transient unit** – needs a much wider sudoers rule.
- **A systemd timer for the window** – the window and the switch would live in a unit file
  that root reads, written by the pishow user; ruled out by the invariant that the pishow
  user never writes configuration that root reads.
- **Automatic updates on by default** – the standard and the design principles ask for
  no surprises; it stays the user's decision.
