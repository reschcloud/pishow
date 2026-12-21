# 0075 – One text style for the screen, one edge distance and two opacities per element

- Status: accepted; take-over of older files superseded by 0080
- Date: 2026-12-21

## Context

The screen draws three things in its corners: the picture info (bottom left), the map or
the QR code (bottom right, ADR 0056) and the info card (top right, ADR 0059). Their
settings had grown apart:

- The font and bold text were settings of the picture info (ADR 0034), but the info
  cards used the same font; the text size was set twice, once per element.
- Each element had two distances, one from the side edge in % of the width and one from
  the top or bottom edge in % of the height. Equal values gave unequal distances on a
  wide screen, and the operator had to set two fields for one idea: how far the element
  stays from its corner.
- Opacity meant something else everywhere: the picture info and the card had only the
  opacity of the dark box, the map and the code only that of the whole tile.
- The time the screen shows the web address after switch-on was a setting nobody
  changes.

## Decision

- Font, bold text and text size are settings of the screen (`display.font`,
  `display.bold`, `display.text_size_pct`, Settings › Screen › Text). They apply to the
  picture info and the info cards; headings of a card stay larger in proportion.
- Each element has one **edge distance** (`overlay.margin_pct`,
  `overlay.corner_margin_pct`, `infocard.margin_pct`): the same number of pixels from
  both edges of its corner, in % of the shorter side of the screen. Default 8 %.
  Dragging an element in the drawing of Settings › Picture info sets the mean of both
  gaps.
- Each element has the same pair of opacities: the content (text, or map and QR code:
  `opacity_pct`, `corner_opacity_pct`, 20–100 %) and a dark box behind it
  (`background_pct`, `corner_background_pct`, 0–100 %). The map and the code get the box
  as a margin around the tile (`render.boxed`).
- The start screen shows the number of pictures and the web address for a fixed
  `config.STARTUP_INFO_S` = 15 s; `display.startup_info_s` is gone.
- Older files are taken over when they are read (`config._legacy_text`): the font, bold
  and the text size of the picture info move to the screen, the distance up or down (a
  share of the height, the shorter side of most screens) becomes the edge distance.

## Consequences

- One place for the look of the text; the pages of the picture info and the info cards
  hold only place and opacity.
- An element sits equally far from both edges of its corner on any screen.
- The info cards take the text size of the picture info (3 % instead of 2.5 % before
  for a frame with the defaults); an operator who wants them smaller narrows the card.
- Amends ADR 0034 (the fonts are no longer an option of the picture info alone), 0056
  (one distance per element) and 0059 (no text size of their own); their other parts
  stay.

## Alternatives considered

- **A text size of each element as a factor of the global one** – two places to look for
  one setting again.
- **A page of its own for the text** – one more short page in a menu that ADR 0073 made
  shorter.
- **Keep two distances, both in pixels of the shorter side** – still two fields for one
  idea.
