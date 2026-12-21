# 0079 – Charts without a value table

- Status: accepted
- Date: 2026-12-21

## Context

ADR 0028 says that each chart on Settings › System has a table of its values. The charts
were built without it: each point and bar has a `<title>` as tooltip, and the card above
the charts shows the current values as bars. A table of 288 five-minute values or 720
hourly values per chart would make the page long, and the page must stay short on a phone.

## Decision

The performance charts have no value table. Each point and bar keeps its `<title>`; the
figures stay in the database (`stats`, `loads`) for 31 days.

## Consequences

- The page stays short; no extra markup for each of the up to 720 values per chart.
- Screen readers and browsers without hover get the values only through the `<title>`
  elements, not in a table.

## Alternatives considered

- **A table per chart in a `<details>` element** – long markup on every page load for
  figures that operators rarely read one by one.
- **A download of the figures (CSV)** – not asked for; can come later with its own ADR.
