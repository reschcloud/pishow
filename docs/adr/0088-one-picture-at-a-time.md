# 0088 – The server prepares one picture at a time

- Status: accepted
- Date: 2026-12-25

## Context

A Pi Zero 2 W (415 MB usable) restarted when 2 browsers had the web interface open: the
memory ran out, the system hung and the hardware watchdog of Raspberry Pi OS reset it after
1 minute. The server process held 235 MB. `imaging.max_pixels` lets one picture take half
of the memory, but every request for a missing preview decoded its picture in a thread of
its own, and every picture missing in the cache started its own `rclone`. 12 requests at
once for previews of 24-megapixel pictures took 560 MB on a development machine.

## Decision

- `scale_for_screen`, `make_preview` and `fingerprint_image` share one lock per process.
  After each of them `malloc_trim` returns the free memory to the system.
- The web server loads at most 2 missing pictures and makes 1 preview at a time. Further
  requests wait in the event loop, not in a thread, so other pages still answer.

## Consequences

- Many missing previews appear one after the other. Existing ones do not wait.
- The display prepares the picture for the screen outside the lock: a preview must not
  delay the slideshow.

## Alternatives considered

- **`MALLOC_ARENA_MAX`** – does not limit the peak.
- **`MemoryMax` in the unit** – kills the server instead of preventing the peak.
- **A smaller `max_pixels`** – refuses pictures that work one at a time.
