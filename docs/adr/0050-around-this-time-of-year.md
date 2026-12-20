# 0050 – “Around this time of year” widens from days to weeks

- Status: accepted; as a slideshow order superseded by 0073 (it stays a spotlight)
- Date: 2026-12-19

## Context

The slideshow order and ad-hoc mode “On this day” matched only the exact month and day in
earlier years. Many people have few pictures from one exact day, so the mode often runs
empty or repeats the same few pictures (extends 0047).

## Decision

- The order keeps its internal id `on_this_day` for existing configuration files, but
  its label is “Around this time of year” (“Um diese Jahreszeit”).
- Pictures are ordered in tiers around the current day: exact day first, then within one
  week before or after, then within two weeks before or after, then the remaining
  pictures. The comparison uses the month and day across the year and treats leap years
  without a special case.
- Within each tier the order stays random, as before.

## Consequences

A mode on this order has pictures to show more often. The configured order and every
seasonal ad-hoc session show each picture once per round or session as before.

## Alternatives considered

- **Only widen the ad-hoc mode** – the permanent slideshow order benefits from the same
  fallback, and one rule keeps both consistent.
