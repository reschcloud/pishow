# 0082 – Copies of webcam pictures and picture addresses in memory

- Status: accepted
- Date: 2026-12-22
- Refines: 0033, 0069, 0081

## Context

A webcam picture (ADR 0081) and a picture address (ADR 0033) are loaded again shortly
before each showing. Until now the scaled copy went into the cache on the SD card, like
the pictures of a remote folder: one file written per showing, and one cached file per
camera of a directory. A webcam picture changes within minutes, so the copy is almost
never used again; the next showing loads a new picture anyway. The page of a webcam
source showed hundreds of "cached" pictures, which is what ADR 0069 wants to avoid.

## Decision

- The copy of a picture of a live source (`Source.live`) goes to the memory folder of
  ADR 0069 (`/dev/shm/pishow-<uid>/live/<source>/`, `cache.live_path`) when it exists and
  at least 128 MB plus 3 × 16 MB of memory are free; else to the cache as before.
- After each such load, memory keeps only the newest copies: the 2 newest and those
  loaded in the last 2 minutes (`cache.evict` with limit 0 on that folder, without a
  log line).
- A copy that moves (card to memory, or back) deletes the old file.
- Copies in memory do not count as cache: not in the size of the cache, not on the page
  of a source; live sources show no cache part there.
- The preview of the web pages is still made from each new picture.

## Consequences

- A webcam or a picture address writes only its preview to the card, no picture.
- After a restart the copies are gone; the frame loads the picture again, which it does
  for each showing anyway. ETag and date (ADR 0033) save a load only while the copy is
  still in memory.
- At most a few screen-sized JPEGs are in memory (some 100 KB to a few MB each).

## Alternatives considered

- **No copy, decode straight from the download** – the display and the live view read
  the picture as a file by its row; a file in memory keeps that one path.
- **Keep the cache on the card, but count it apart** – hides the number, not the writes.
