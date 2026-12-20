# 0069 – Short-lived files in memory, not on the SD card

- Status: accepted
- Date: 2026-12-20

## Context

A frame in use reported 951 MB written to the SD card per hour (22.3 GB a day). SD cards
wear out with writes. The largest writer was the cache of remote folders and picture
addresses (ADR 0018, 0021, 0033): every picture was loaded as an original (often 5–10 MB
from a phone) into a file beside the cache on the card, with `fsync`, scaled to screen
size and deleted seconds later. At one picture every 30 s that is close to 1 GB an hour.
Smaller writers: the copy of the screen for the live view (ADR 0061) after every picture,
and the scan of local folders, which marked every row of the `images` table every 15
minutes.

## Decision

- Originals wait in a folder of the pishow user in `/dev/shm` (tmpfs), mode 0700, which
  is checked before use (owner, no link, no access for others): `cache.scratch_dir`.
  Only the scaled copy goes to the cache on the card or drive.
- An original larger than 64 MB, or less free memory than 3 times its size plus 128 MB
  (`MemAvailable`), goes to the card as before. A picture address counts as 16 MB.
- No `fsync` for these temporary files: a crash loses nothing that the source does not
  still have.
- When the original is stored unchanged (scaling off, or a JPEG not larger than the
  screen), it is copied from memory to the card (`imaging.move_file`: a rename does not
  work across file systems).
- The copy of the screen for the live view is written to the same memory folder; the
  data folder only when memory is short. The server looks in both.
- The scan of local folders keeps the rows it saw in memory and deletes the rest; an
  unchanged folder writes nothing to the database.
- Settings › System also shows how much the Pi swapped out since the start
  (`/proc/vmstat`, `pswpout`): on Pi OS the swap file is on the card.

## Consequences

- The card gets one scaled copy per new picture (some 100–500 KB) instead of the
  original plus the copy.
- `/dev/shm` holds at most a few originals at a time (the shown picture is loaded while
  2 more load ahead); it is emptied at every restart of the Pi.
- With scaling off, the original is written to the card once (it is the cache).

## Alternatives considered

- **Stream the original into Pillow without a file** – Pillow needs to seek, HEIC and
  some RAW previews need a file; the memory use is the same.
- **`/tmp`** – on Pi OS bookworm `/tmp` is on the card, and the units use `PrivateTmp`.
- **A tmpfs of its own (`RuntimeDirectory`)** – needs a change of the units for both
  services and a shared folder; `/dev/shm` exists on every Pi OS.
