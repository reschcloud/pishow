# 0009 – Automatic OS security updates with unattended-upgrades, switched in the web interface

- Status: accepted
- Date: 2026-12-15

## Context

A picture frame runs for months without anyone logging in on the console. The operating
system then misses security updates. Running a full `apt-get upgrade` from the web
interface was considered and rejected for now: it can take half an hour on a Pi Zero,
restarts pishow's own services in the middle, needs a progress view and a lock against
power actions, and a power loss during dpkg can damage the system.

## Decision

- `install.sh` installs `unattended-upgrades`, preseeded *off*, so that installing pishow
  changes nothing until the user decides. An existing configuration is left as it is.
- Settings › System shows whether automatic security updates are on (the effective
  values of `APT::Periodic::Update-Package-Lists` and `APT::Periodic::Unattended-Upgrade`
  from `apt-config`) and when they last ran, and switches them on or off; the API has
  `POST /api/v1/system/auto-updates/on|off`. Admin only.
- Switching writes `/etc/apt/apt.conf.d/20auto-upgrades` through
  `/usr/local/sbin/pishow-auto-updates on|off`, a fixed root script; the sudoers rule
  allows exactly these two calls. The pishow user gets no write access to apt's
  configuration (apt configuration can run commands as root).
- Debian's defaults apply: security updates of the Debian archive only, no automatic
  reboot. Packages from the Raspberry Pi archive (kernel, firmware) are not included.
- pishow itself is still never updated automatically (ADR 0004).

## Consequences

- One more sudoers entry and helper script; both are removed by `--uninstall`.
- Kernel and firmware updates still need a manual `apt full-upgrade`.
- Installations from before this ADR get the package and the rule when the install
  command runs again (upgrade notes).

## Alternatives considered

- **"Update now" button running `apt-get full-upgrade`** – long runs, restarts our own
  services, risk on power loss; may come later as a separate decision.
- **Letting the pishow user write 20auto-upgrades** – apt configuration files can run
  arbitrary commands as root (`DPkg::Pre-Invoke`), so that would be root access.
- **Switching it on by default** – changes the system without the user's decision; the
  shared design principles ask for no surprises.
