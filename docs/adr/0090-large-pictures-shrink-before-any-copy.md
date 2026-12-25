# 0090 – Large pictures shrink before any copy, one at a time on the whole frame

- Status: accepted
- Date: 2026-12-25

## Context

After ADR 0088 a Pi Zero 2 W (415 MB) still ran out of memory. The kernel ended the display
process, which held about 350 MB; no `rclone` was running. A record of the memory showed
jumps of 40 to 75 MB while a picture was decoded and, at the same time, the list of 20,000
pictures was loaded again. A second record showed pictures over 4 megapixels after `draft`, in
a source with almost only JPEGs. Measured on a
development machine:

- A JPEG with a second picture in it (phones and cameras add a preview or a depth map) is
  "MPO" for Pillow. The code used `draft` only for "JPEG", so these were decoded in full
  size and copied: 21.5 megapixels took 165 to 247 MB. Most likely the main cause.
- A progressive JPEG with 21.5 megapixels takes 70 to 151 MB, a baseline one up to 48 MB:
  libjpeg holds all values of a progressive picture in full size, whatever `draft` says.
- Each reload of the list held all rows with their texts and a second copy of the list:
  25 MB more for a moment, every 30 s while new pictures are loaded.
- HEIC and PNG: JPEGs decode at a fraction of their size (`draft`), these do not: reading
  one 24-megapixel picture made 3 to 4 copies in full size and took 281 to 288 MB, a
  48-megapixel HEIC 572 MB, because the fingerprint did not check the size at all.

## Decision

- `draft` is used for "MPO" too (`imaging.JPEG_FORMATS`).
- A picture with more than 4 megapixels after `draft` is reduced right after decoding, before
  its orientation or color mode is changed (`imaging._shrunk`).
- `max_pixels` also applies to the fingerprint.
- Before decoding, the free memory is checked. If the picture does not fit now, `LowMemory`
  skips it for this round; it is not marked broken.
- What libjpeg holds for a progressive JPEG (`imaging._held`) counts in both checks and
  makes a picture a large one.
- The list of pictures is read row by row, and unchanged entries are used again
  (`load_candidates(known=…)`).
- The lock of ADR 0088 also covers large pictures of the display and, through a lock file in
  memory, both processes together. Extends ADR 0088.

## Consequences

- 24 megapixels take about 175 to 185 MB as HEIC and about 100 MB as PNG.
- The peak of a progressive JPEG stays; the frame only no longer starts it without room.
- On a frame with little memory, a large HEIC or progressive JPEG can be left out for a while.
- Fingerprints of MPO and large HEIC and PNG pictures read before can differ slightly from new ones.

## Alternatives considered

- **Refuse 24-megapixel HEIC** – the usual format of current phones.
- **Decode in a process of its own** – returns all memory, but does not lower the peak.
