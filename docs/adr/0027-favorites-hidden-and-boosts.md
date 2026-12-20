# 0027 – Favorites, hidden pictures, and new pictures more often

- Status: accepted; the part on hidden pictures superseded by 0035; the levels of the boosts superseded by a switch in 0073
- Date: 2026-12-17

## Context

Users want to mark a picture they like and to take a picture out of the slideshow from
the live view, without changing the source (sources are read only). They also want new
pictures to come more often, and the source weights of ADR 0017 (rare, normal, often in a
list) were hard to understand without seeing what they do.

## Decision

- `images.favorite` and `images.hidden` (migration 6), set with the heart and "Hide" in
  the live view and on the picture page (level `control`, like next/previous) or with
  `PATCH /api/v1/images/{id}`. Hidden pictures are no candidates; Settings › Slideshow ›
  Hidden pictures (admin) shows them again. The marks belong to the row: when a source
  removes a picture, its marks go with it.
- `images.added_at`: when the row was made (NULL for rows from before migration 6, so an
  update does not make every picture new). A picture is new for `NEW_DAYS` = 30 days.
- `slideshow.favorites` (default 2 times as often) and `slideshow.new_pictures` (default
  as often as the others): normal, 2 times or 4 times as often, in shuffle only. Such a
  picture keeps its turn in the round and comes f − 1 more times in between: a share
  extra / (extra + pictures) of the picks comes from a bag of these pictures, where extra is
  the sum of f − 1. When every picture would get the same factor, nothing is preferred.
  The same picture never comes twice in a row.
- Source weights: five steps on a slider (rare 1, less 2, normal 3, more 5, often 9; the
  three old values stay). Settings › Slideshow draws the shares of the sources as one bar
  (SVG, colors `--mix-1` … `--mix-6` in both themes), updated while the sliders move;
  without JavaScript it shows the saved state.
- The display reloads its list when a mark changes (IPC `reload`; the index signature also
  counts the marks).

## Consequences

- Hiding needs no admin, as skipping a picture needs none; showing it again does.
- Favorites and new pictures bend the expected shares of the sources a little; the bar does
  not show that.
- Marks are lost when a source is deleted and added again, or a file is renamed.

## Alternatives considered

- **Favorites as rating (XMP)**: would write to the source; sources are read only.
- **Hidden as a list of paths in the config**: survives deleting the source, but grows
  without limit and needs a scan of the list for each candidate.
- **"New" by the date taken**: favors recent photos, not those just added; "newest first"
  already exists as an order.
- **A weight per picture in the round** (favorites twice in each round): the round would no
  longer show each picture once, and the round logic of ADR 0017 would need a second
  meaning.
