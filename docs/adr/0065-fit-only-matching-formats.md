# 0065 – Fit "only matching formats": the slideshow leaves out the other orientation

- Status: accepted
- Date: 2026-12-20

## Context

Fit to the screen (`slideshow.fit`) had blur, contain, cover and auto. "auto" fills the
screen with pictures in its orientation and puts the others on a blurred background.
Some users want a frame that is always full: on a landscape screen only landscape
pictures, on a portrait screen only portrait ones. Square pictures fit both well enough
and should not disappear.

## Decision

- New value `fit = "matching"`. The display passes the orientation of the screen
  (after `display.rotation`) to `load_candidates`, which keeps pictures of that
  orientation and square ones. A picture is square when its sides differ by at most
  5 % (`imaging.SQUARE_TOLERANCE`); sizes are the stored ones with the EXIF orientation
  applied.
- Pictures whose size is not known yet (remote pictures before their first load) and
  picture addresses (webcams, ADR 0033) stay in the slideshow.
- `imaging.compose` fills the screen (cover) with matching and square pictures. A
  picture of the other orientation that comes anyway gets the blurred background.

## Consequences

- With a portrait screen and a mostly landscape library, few pictures remain; the
  setting says what it does, the help explains it.
- A remote picture of the other orientation can come once before its size is known.
- Square pictures lose about 44 % of their height on a 16:9 screen; that is the price of
  "always full" and was asked for.

## Alternatives considered

- **Filter by size in the playlist only, keep the layout of "auto"** – square pictures
  would get the blurred background, the screen would not always be full.
- **A separate switch "only matching formats" next to fit** – two settings that depend
  on each other; one choice is clearer.
