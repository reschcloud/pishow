# 0024 – A USB drive becomes the cache drive in the web interface: erased, ext4, mounted by label

- Status: accepted; the sudoers rule also allows `pishow-usb mount` (used by 0036)
- Date: 2026-12-17

## Context

ADR 0018 lets the cache live on a drive below `/media` or `/mnt`, but Raspberry Pi OS
Lite does not mount USB drives by itself, and FAT/exFAT sticks need mount options for the
user `pishow`. Setting this up needs a terminal; users of a photo frame should not need
one. The cache should keep the SD card from wearing out, and a stick that is pulled must
never stop the frame.

## Decision

- The drive is only a cache drive: the web interface (Settings › System › USB drive for
  the cache) erases it and makes one GPT partition with ext4, label `pishow-cache`,
  no reserved blocks, top folder owned by `pishow`. There is no other format and no
  mixed use.
- Only through the root helper `/usr/local/sbin/pishow-usb` with two sudoers lines
  (`format *`, `eject`). The helper accepts only `sd[a-z]` or `sd[a-z][a-z]`, checks that
  the disk is on the USB bus (sysfs path and `lsblk TRAN`), that it holds none of `/`,
  `/boot`, `/boot/firmware`, `/var`, `/var/lib/pishow`, `/opt` or swap, that nothing of
  it is mounted (except the cache drive itself), that it has at least 1 GB, and that no
  other drive with the label is connected.
- The web interface asks twice: a checkbox "Erase all data on this drive" (required) and
  a confirmation that names maker, model and size (decimal GB, as printed on the drive).
- Mounting: install.sh writes `media-pishow\x2dcache.mount` (`/dev/disk/by-label/
  pishow-cache` on `/media/pishow-cache`, `noatime,nofail`), bound to the device unit and
  wanted by it, so systemd mounts the drive when it is plugged in or at boot and
  unmounts it when it is pulled. No fstab line, no udev rule.
- After erasing, `system.cache_dir` becomes `/media/pishow-cache`. Without the drive the
  cache uses the card (ADR 0018); "Remove safely" stops the mount unit.

## Consequences

- No terminal needed; the drive works on any frame that has the mount unit.
- The data on the drive is lost when it is set up; the checks keep the system disk and
  drives in use safe, but a wrong USB stick can be erased after two confirmations.
- A drive set up on one frame works on another one; old files are removed as strays.
- `e2fsprogs` and `fdisk` (sfdisk) become installed packages.

## Alternatives considered

- **Use the drive as it is (FAT/exFAT)** – mount options for the user, no permissions,
  and other files on the drive can be mistaken for the cache.
- **udisks2 / automount of every stick** – mounts every drive with root-chosen names;
  more packages and a daemon for one folder.
- **fstab with `x-systemd.automount`** – access to the folder without the drive waits
  for the device timeout and blocks the display.
