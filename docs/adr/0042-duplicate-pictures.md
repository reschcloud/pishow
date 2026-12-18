# 0042 – Similar pictures are shown only once

- Status: accepted
- Date: 2026-12-18

## Context

The same picture often exists in more than one source, for example in a local folder
and in a Nextcloud backup, or it was uploaded again. The slideshow should not show it
twice.

## Decision

- `cache.read_fields` stores a 64-bit difference hash and the mean RGB colour of every
  picture that is read (local files at scan time, remote files when first loaded) in
  `images.fingerprint`. `indexer.META_REV` was raised so old rows are updated once.
- `playlist.load_candidates` collapses pictures whose hashes differ in at most 3 bits and
  whose mean colours are close (max 12 per channel). It keeps one copy: favorite first,
  then local before remote, then source and path for a stable choice. Pictures without
  a fingerprint stay.
- `slideshow.duplicates` (default on) turns this off in Settings › Slideshow. Filtered
  candidates and the source shares use the same rule.

## Consequences

A duplicate that is no longer listed at its source or switched off disappears from the
frame, while the remaining copy stays. Duplicate detection costs one extra small decode
when metadata is read. Very similar photos can be treated as duplicates; the colour check
avoids grouping solid pictures of different colours.

## Alternatives considered

- **Exact file hash only** – misses resized or recompressed copies.
- **Hide duplicates permanently in the database** – would keep a duplicate hidden even
  when the preferred copy is deleted or its source is switched off.
