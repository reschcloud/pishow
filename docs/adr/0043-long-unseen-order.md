# 0043 – Slideshow order “Long unseen”

- Status: accepted; as a slideshow order superseded by 0073 (it stays a spotlight)
- Date: 2026-12-18

## Context

Random order can repeat a small set of pictures in a way that feels uneven. Users asked
for a mode that brings back pictures that have not been seen for a long time.

## Decision

- `slideshow.order = "long_unseen"` (“Long unseen” / “Lange nicht gesehen”) sorts pictures
  by the last entry of `history` ascending: pictures never shown come first, then the
  oldest shown. The tie-breaker is the folder key.
- `load_candidates` reads `MAX(shown_at)` per picture from `history`; no new table is
  needed. The order is a sequential order like newest or folder.

## Consequences

The first round after starting the frame favors pictures long unseen; after the last
picture the sequence starts again. New pictures have no history entry and come first.

## Alternatives considered

- **Random with weights by age** – less predictable; a plain order is easier to explain.
- **Change the random order globally** – users still want pure random as a choice.
