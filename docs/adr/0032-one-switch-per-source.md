# 0032 – One switch per picture source: the check box in the slideshow settings

- Status: accepted
- Date: 2026-12-17

## Context

A picture source had two switches. "On" on the page of the source (`Source.enabled`)
stopped its sync and removed its pictures from the index. The check boxes under
Settings › Slideshow (`slideshow.sources`, empty meaning "all switched-on sources") chose
which of the switched-on sources the slideshow showed. People did not see the
difference: a source could be checked in the slideshow and show nothing because it was
off, or be on and checked while another check box excluded it. Two places answered the
same question, "does the frame show this source?".

## Decision

- `Source.enabled` is the only switch. Only the check boxes under Settings › Slideshow
  change it; the page of a source has no "On" field any more. A new source is on.
- A source that is off is not synced and not shown. Its rows stay in the index
  (favorites, hidden pictures, previews); only deleting the source removes them.
  Switching a remote source on again requests its sync at once.
- `slideshow.sources` is gone. An older config with a choice there is read once: a
  source stays on only if it was on and chosen. The next save writes the result.
- The list of sources and the page of a source that is off say "Not in the slideshow"
  and link to the slideshow settings.
- At least 1 source must stay checked when sources exist.

## Consequences

- One place to look; the share bar and the check boxes show the same state.
- Rows of sources that are off stay in the database; queries that count pictures for the
  slideshow must filter by the switched-on sources (the display does, through
  `_sources`).
- The API field `enabled` of `GET /api/v1/sources` keeps its name and meaning
  "shown in the slideshow".

## Alternatives considered

- **Keep both switches, explain the difference** – the texts would get longer and the
  question stays in two places.
- **Keep only `slideshow.sources` and sync every source** – a source nobody wants would
  still cost traffic and card space.
- **Remove the rows of a source that is off, as before** – a check box that people toggle
  would delete favorites and hidden marks.
