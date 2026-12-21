# 0056 – Map of the country in the corner, fixed places for text, map and badge

- Status: accepted; conversion of the old QR settings superseded by 0080
- Date: 2026-12-19

## Context

Many pictures carry a GPS position. The frame already names the place (ADR 0025), but a
small map shows at one glance where in a country a picture was taken. The text, the QR
code and later the ad-hoc badge each had a choice of four corners; the settings for that
were long, and the items could cover each other.

## Decision

- Fixed places: the picture info is always bottom left, the map or the QR code always
  bottom right, the ad-hoc badge always top left (ADR 0049). Only the distances from the
  edges, the size and the opacity stay settings. `overlay.position` and
  `overlay.qr_position` are gone; long lines of text stop before the map or the code.
- `overlay.corner` = `off | map | qr` replaces the QR switch: the map and the QR code are
  never shown together. `corner_margin_*`, `corner_size_pct` and `corner_opacity_pct`
  replace the `qr_*` fields. `config.load` moves old settings: a frame with the QR code
  keeps it, one without gets nothing; a new frame starts with the map.
- The map shows only the country of the picture, as a white silhouette with a faint dark
  edge, and a red dot with a white ring at the GPS position. No text, no neighbours.
  Pictures without a GPS position, or with one in the sea more than about 50 km from a
  coast, get nothing in the corner.
- Outlines: Natural Earth 1:50m admin 0 countries (public domain), simplified per ring to
  0.3 % of its size by `tools/countries.py` into `geodata/shapes.tsv` (about 450 KB).
- The country is the one whose outline holds the point; the country of the place names
  (`geo_country`) is tried first. Parts of a country lie in groups: parts nearer to each
  other than 25 % of the size of its largest part belong together. The map shows the group
  of the picture (Corsica with France, Réunion alone). Longitudes are taken around that
  group, so that Russia or Fiji stay in one piece across 180°.
- The display draws the map in its prepare thread with Pillow, 3 times larger and
  scaled down for soft edges; a silhouette is kept per country group and size.

## Consequences

- Fewer settings; text, map, code and badge never collide.
- Somebody who had the text at the top or the QR code in another corner finds them at
  the fixed places after the update.
- A disputed area without a country code (Natural Earth "-99") gets no map.

## Alternatives considered

- **Tiles from a map service** – needs the internet and sends the positions away.
- **Neighbouring countries as context** – more to draw and to read; declined for a
  minimal map.
- **Map and QR code together** – too much in one corner of a photo.
