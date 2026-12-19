# 0061 – The live view shows a small copy of the screen

- Status: accepted
- Date: 2026-12-19

## Context

The live view showed the picture as the server prepared it (`/medium`), without the
picture info, the map or QR code, the ad-hoc badge and the info card. Users could not
see from the browser what the frame shows. Drawing the overlays a second time in the
server would duplicate the layout code of the display, and the result could differ.

## Decision

- After each new picture (and when the info card changes) the display writes
  `screen.jpg` (at most 960 px wide, JPEG quality 80) and `screen.json` (`{"id": …}`)
  into the data folder, in its own thread (`screenshot.py`). The picture is the laid-out
  picture with the map or QR code; the picture info and the card are scaled one by one
  and pasted; the ad-hoc badge is drawn on the small copy.
- `GET /api/v1/images/{id}/screen` (level `view`) answers that copy while it belongs to
  the picture `id`. It waits up to 3 s for it; otherwise it answers the `medium` preview.
- The live view loads `/screen` with `shown_at` as cache key. The preloaded next and
  previous pictures stay `medium`: they are shown at once on a press and replaced by the
  copy when the frame has changed.

## Consequences

- The browser sees the same layout as the screen, roughly: the picture info is always
  in the copy, also when the screen hides it after its display time.
- The card does not refresh in the browser until the next picture.
- One small JPEG is written per picture: a few kB per minute on the SD card.

## Alternatives considered

- **Overlays in HTML/CSS over the picture** – a second layout that differs from the
  screen in fonts, sizes and places.
- **Draw the overlays in the server** – duplicates the display's code and needs the
  screen size and the state of the display.
