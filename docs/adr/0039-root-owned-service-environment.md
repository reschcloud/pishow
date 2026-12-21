# 0039 – Keep the service environment outside the application's directory

- Status: accepted; take-over of the old env file superseded by 0080
- Amends: [0003](0003-install-and-update.md) (service environment location only)

## Context

The installer and systemd run with root privileges. The application needs to write its
settings and credentials in `/etc/pishow`, so it must not control paths that the installer
writes to as root or that systemd opens for service settings.

## Decision

- Put the service environment in root-owned `/etc/pishow.env`, separate from the
  application's writable directory. The installer, systemd units and CLI use this path.
- On the first upgrade, read the legacy file as the service user. Import only recognized,
  simple values for the bind address, ports, update check and language. Do not evaluate
  or change the legacy file. Use the new file on subsequent upgrades.

## Consequences

- Edit `/etc/pishow.env` as root for service-level changes. Other settings and credentials
  stay in `/etc/pishow`.
- Automatic rollback still switches the application release; the installed services keep
  using the migrated environment. The old file is not used by the new installer.

## Alternatives considered

- Make the old file root-owned inside `/etc/pishow`: the application could still replace
  its directory entry. Owning the file does not protect the path.
- Move application settings and credentials instead: that would add a second migration
  and require changing how older releases find their data on rollback.
