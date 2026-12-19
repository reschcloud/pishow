# 0058 – A slow download is not a source that does not answer

- Status: accepted; when a source counts as offline: superseded by 0060
- Date: 2026-12-19

## Context

A cached remote picture is loaded with `rclone cat` when the display needs it (ADR 0021).
The load had one limit of 45 s for the whole file. When it was over, the source counted
as offline: for 5 minutes the display showed only cached pictures of it, and every other
picture of the source failed at once. On a frame with a slow upstream (a Pi Zero 2 W on
Wi-Fi, a Nextcloud at home behind a slow upload) a 14 MB original takes more than 45 s
while data keeps coming. One large picture then took the whole source off the screen,
and a picture chosen in the live view went by without being shown.

## Decision

- A source counts as offline only when it sends no data for `cache.FETCH_TIMEOUT_S`
  (45 s), or answers with an error.
- A transfer that sends data may take up to `cache.TRANSFER_LIMIT_S` (180 s). When it is
  still not complete then, it stops with `FetchError(slow=True)`: the display skips this
  picture for now (not `broken`, its source stays on) and goes on with the next.
- The display waits for a move or the first picture of a mode up to
  `PREPARE_TIMEOUT_S` = `TRANSFER_LIMIT_S` + 30 s (before: 60 s, ADR 0054, 0055).
- Each thread that prepares pictures has its own database connection.

## Consequences

- Large originals on slow lines come, they only take long. The cache keeps them for the
  next time.
- A move to such a picture keeps the current picture on screen longer before it changes.
- A source that really does not answer is still found after 45 s.

## Alternatives considered

- **A longer single limit** – a source that does not answer would block the display
  for that long before it counts as offline.
- **No limit while data comes** – a transfer at a few bytes a second would hold the
  preparing thread for a very long time.
