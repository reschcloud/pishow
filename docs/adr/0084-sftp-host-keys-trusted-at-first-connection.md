# 0084 – SFTP host keys: trusted at the first connection, checked afterwards

- Status: accepted
- Date: 2026-12-23

## Context

rclone accepts any host key when `known_hosts_file` is not set (noted in ADR 0007).
Someone in the network path could pose as the server and read the password. Users of a
photo frame do not know the fingerprint of their NAS and have no shell on the frame.

rclone (1.60 in Debian) negotiates the key type itself and refuses a server when the file
holds only a key of another type.

## Decision

- `sources/hostkeys.py` reads the host keys of all types with `ssh-keyscan` before the first
  connection and stores them in `/var/lib/pishow/known_hosts/<host>_<port>`; `rclone.conf`
  points to that file. Without a stored key there is no connection.
- Stored keys never change by themselves. When the server shows another key, the source
  fails with a message that says so. The page of the source shows the fingerprints and has
  a button to trust the current key.
- Another host or port is another file, so changing the address needs no confirmation.
- `install.sh` installs `openssh-client` (it is part of Raspberry Pi OS anyway).

## Consequences

- Existing SFTP sources store the key at the first listing or loading after the update.
- After a new installation of the server, an admin must confirm the new key.
- The very first connection is not protected; the fingerprints on the page allow a check.
- Backups do not hold the keys: a restored frame trusts at its first connection again.

## Alternatives considered

- **Ask for the fingerprint when adding the source** – safest, but hardly anyone could
  answer; most would confirm without looking.
- **Fingerprint as an optional field** – one more setting for the same check.
