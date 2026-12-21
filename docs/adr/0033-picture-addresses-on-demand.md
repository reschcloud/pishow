# 0033 – Picture addresses are loaded just before they are shown; one file limit for all sources

- Status: accepted; conversion of older configurations superseded by 0080
- Date: 2026-12-17

## Context

ADR 0017 made picture addresses (`image_url`: webcams, single pictures on the web) a source
that the sync job fetched at an interval, with up to 20 addresses, `keep` and
`max_age_min`. Every change of a webcam added a row and a preview, the picture on the
screen could be one interval old, and the form had three settings that people did not
understand. ADR 0017 rejected loading just before showing because the display would need
network access. Since ADR 0018 the display loads pictures of remote folders itself
(`cache.fetch`, with a time limit and the offline list), so that reason is gone.

Each source also had its own "largest picture file" setting, which nobody needs per source.

## Decision

- A picture address has exactly one address (`url`) and one row in `images`
  (`cache.URL_FILE`), made by the indexer. It is never synced (`Source.synced` is false;
  `ON_DEMAND_TYPES`).
- The display asks the address when it prepares the picture: not one interval ahead like
  other pictures, but `ADDRESS_LEAD_S` (10 s) before its turn, and never in the warmer.
  The request carries `If-None-Match`/`If-Modified-Since`; an unchanged picture keeps the
  cached copy in screen size. Time limit 20 s. An address that fails puts the source on
  the offline list for 5 minutes: the picture is skipped, not shown old.
- The row keeps its id; its previews are made again when the content changes, and the web
  interface asks for its files with `Cache-Control: no-cache`.
- `interval_min`, `keep`, `max_age_min` and `urls` are gone for picture addresses. An older
  config keeps the first address; the others must be added as sources of their own.
- `system.max_file_mb` (default 100 MB, set on the page Picture sources) replaces the
  limit per source. An older config takes the largest of the old limits.

## Consequences

- The webcam on the screen is at most about 10 s old; there is no sync log, sync button or
  failure message for picture addresses (the source page says so).
- No more growing number of rows and previews for webcams; time lapses with `keep` are no
  longer possible.
- The display contacts the camera; a slow camera can delay the change of picture by up to
  20 s minus the lead time.

## Alternatives considered

- **Keep the sync with a 1-minute interval** – the picture is up to a minute old, and the
  frame loads it also while it shows other pictures.
- **Load it at the change of picture, without lead time** – every slow answer would hold
  the old picture on the screen.
- **A new row per changed picture (as in ADR 0017)** – the playlist would have to follow
  the new id; previews and rows would pile up.
