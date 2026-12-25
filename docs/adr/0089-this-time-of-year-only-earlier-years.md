# 0089 – "Around this time of year" shows only earlier years

- Status: accepted
- Date: 2026-12-25

## Context

The spotlight "Around this time of year" compares only month and day (ADR 0050). Pictures
taken a few days ago match best and came first, although the spotlight is meant to look
back at earlier years.

## Decision

- The spotlight takes only pictures that are at least 350 days old
  (`playlist.EARLIER_YEARS_DAYS`). That is 1 year less the 2 weeks of its widest tier, so
  that last year's pictures from the 2 weeks after today's date still count.
- Pictures without a date are left out: their age is not known.
- The tiers of ADR 0050 stay. Extends ADR 0050.

## Consequences

- If a frame has no picture that old, the spotlight ends at once, like "Favorites" without
  favorites.
- A remote picture that was never loaded has only the date of its file. It counts with the
  date it was taken after its first loading.

## Alternatives considered

- **Leave out the current calendar year** – in January, pictures from Christmas would count
  as an earlier year.
- **Exactly 365 days** – loses last year's pictures from the coming 2 weeks.
