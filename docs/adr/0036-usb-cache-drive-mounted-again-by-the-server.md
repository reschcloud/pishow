# 0036 – The server mounts the USB cache drive again and repairs it

- Status: accepted
- Date: 2026-12-18

## Context

ADR 0024 mounts the cache drive with a systemd mount unit bound to its device. When the
mount fails (a file system that was not unmounted cleanly, a mount that timed out at
boot) or the unit stopped while the drive stayed plugged in, the frame used the SD card
until someone pulled the drive out and plugged it in again, or pressed "Use again". The
cache must prefer the drive and use the card only while the drive cannot be used.

## Decision

- `usb.Keeper`, a thread of the server, looks every 60 s: when the cache folder is the
  drive (`system.cache_dir` = `/media/pishow-cache`), a drive with the label is plugged in
  and it is not mounted, it runs `pishow-usb mount` (existing sudoers line). After a
  failure it waits 10 minutes.
- "Eject" leaves a flag (`/var/lib/pishow/usb-ejected`); the keeper does not mount the
  drive while it exists. The flag goes when the drive is pulled out, "Use again" is
  pressed or a drive is formatted.
- `pishow-usb mount` checks the file system first when it is not mounted
  (`fsck.ext4 -p`, then `-y` if that cannot repair it: the drive holds only copies),
  clears a failed state of the unit, mounts it and gives the top folder back to `pishow`.
- `cache.root` is unchanged: the drive when it can be used, else the card.

## Consequences

- The drive comes back without a visit to the frame; the web interface explains that the
  frame tries by itself.
- `fsck -y` may delete damaged files of the cache; the frame loads them again.
- The server calls sudo at most every 10 minutes for a drive it cannot mount.

## Alternatives considered

- **`x-systemd.automount`** – mounts on access, but a failed fsck or mount still needs
  a person, and the cache code checks the folder often, which would mount and time out.
- **A udev rule that runs fsck** – runs as root on every plug event without the frame's
  knowledge of an "Eject"; harder to test.
