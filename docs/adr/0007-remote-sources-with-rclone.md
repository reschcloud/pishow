# 0007 – Synchronize remote sources with rclone into a local copy

- Status: superseded by 0018 (folder sources)
- Date: 2026-12-15

## Context

Pictures come from local folders, Nextcloud/WebDAV, SFTP and SMB. The frame must keep
showing pictures when the network or the server is down, and remote reads on every
picture change would be slow and fragile.

## Decision

- The display reads only local files. Remote sources are copied into
  `/var/lib/pishow/library/<source id>/` and indexed there; local sources are indexed in
  place.
- Copying is done by rclone (Debian package), started per source by the server
  (`sources/sync.py`): `rclone sync` for "mirror", `rclone copy` for "only add", one job at
  a time, at the configured interval and on demand, with `nice 10`.
- pishow generates `rclone.conf` (mode 0600) from `config.toml` and the passwords in
  `credentials.toml`; users never edit rclone configuration.
- Filters: only picture extensions, no hidden files, a maximum file size; an optional
  overall storage limit (`--max-transfer`). Mirror runs pass `--max-delete` (half of the
  local files, at least 20).

## Consequences

- Every backend rclone offers could be added later with a form only.
- Pictures need local storage (SD card or USB disk).
- SFTP host keys are not verified (rclone default without `known_hosts_file`); see the
  backlog.
- Bookworm's rclone (1.60) writes files in place; a half-written file can be indexed as
  broken and is re-indexed when it changes.

## Alternatives considered

- **Python clients** (webdav4, asyncssh/paramiko, smbprotocol) – more of our own code for
  retries, partial transfers and deletions; paramiko and smbprotocol pull in
  `cryptography` (Rust).
- **Mounting** (davfs2, sshfs, cifs) – mounts hang when the server is away and the
  slideshow would block on reads.
