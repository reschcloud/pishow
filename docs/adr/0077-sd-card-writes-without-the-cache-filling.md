# 0077 – The SD card wear without the cache filling

- Status: accepted
- Date: 2026-12-21

## Context

Settings › System judges the writes to the SD card: “High” above 2 GB a day in the last
24 hours (ADR 0069). After a new remote source was added, the cache fills: every picture
is loaded once and stored, often several GB in a day. The frame showed “High” for days,
although these writes happen only once and the card wears no more than with a full
cache. The figures of ADR 0028 already hold the size of the cache in each 5-minute
sample (`stats.cache_bytes`).

## Decision

`stats.written_day` counts, per sample, the bytes written minus what the cache grew by,
when the cache is on the card (not on a USB drive, ADR 0024). A full cache that replaces
old pictures with new ones does not grow, so these writes still count. The charts of
ADR 0028 keep showing all bytes written.

## Consequences

- A filling cache no longer shows “High”; writes that repeat (logs, database, a cache
  that turns over) still do.
- Cached pictures that are removed and loaded again in the same 5 minutes count as
  writes; this is the wear the indicator is for.

## Alternatives considered

- **The wear counter of the card** – SD cards do not report it to Linux; only eMMC
  (`life_time`) does.
- **A higher limit while the cache fills** – needs a guess when filling ends; the
  growth of the cache is measured.
