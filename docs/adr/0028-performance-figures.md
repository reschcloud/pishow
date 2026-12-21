# 0028 – Performance figures of 30 days in the database, charts drawn on the server

- Status: accepted; the value table per chart superseded by 0079
- Date: 2026-12-17

## Context

Operators want to see how the frame performs over a day and a month: how long pictures
take to load from a picture source, how much is written to the SD card, CPU, memory and
temperature. The browser loads nothing from third parties and the CSP forbids inline
scripts and style attributes, so no chart library can be used.

## Decision

- The server samples the system every 5 minutes (`stats.Sampler`): CPU use from
  `/proc/stat` since the last sample, load, memory in use, temperature, card use, bytes
  written to the card since the last sample (a smaller counter after a reboot counts from
  0) and cache size. One row per 5 minutes in `stats` (migration 7).
- Every load from a picture source (`cache.fetch`, in the display and the server process)
  adds a row to `loads`: network time, time to scale and read the picture info, bytes,
  success. A source that does not answer adds a failed row; a picture gone at the source
  adds none.
- Rows older than 31 days are deleted once an hour. About 9 000 sample rows and one row
  per loaded picture: a few MB at most, and one small write every 5 minutes.
- Settings › System shows the current use as bars (SD card, memory, cache, CPU,
  temperature of 85 °C) and a card "Performance" with 24 hours (bars per hour, lines in
  5-minute steps) or 30 days (bars per day, lines per hour). One measure per chart, no
  second axis. `server/charts.py` computes the geometry; `_charts.html` draws SVG. Each
  point and bar has a `<title>` as tooltip, and each chart a table of its values.
- Days and hours follow the time zone of the frame.

## Consequences

- The figures start with the update; older times have none.
- Load times only exist for remote picture sources; local folders show "no data".
- The page queries at most 30 days of rows with indexes; on a Pi Zero 2 W the page takes
  a moment longer with many loads.

## Alternatives considered

- **A chart library (Chart.js, uPlot)**: would have to be shipped and allowed in the CSP;
  the charts need no interaction beyond tooltips.
- **Figures in memory only**: lost at every restart and update, no 30 days.
- **A file per day (CSV)**: another format to write and to prune; SQLite is already open.
