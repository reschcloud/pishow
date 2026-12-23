# 0087 – Bold text is a setting of each element

- Status: accepted
- Date: 2026-12-23

## Context

ADR 0075 made font, bold text and text size settings of the screen, for the picture info
and the info cards together. In use, the two need different weights: a short line over a
picture reads better in bold, a card with several lines and bold headings does not.

## Decision

- `overlay.bold` (Settings › Picture info) and `infocard.bold` (Settings › Info cards ›
  Info text format) replace `display.bold`. Font and text size stay settings of the screen.
- Headings and text between `**` in a card are bold in any case.
- `config.from_dict` moves an old `display.bold` to both elements, so updates and older
  backups keep their look. Amends ADR 0075; `MIN_UPDATE_FROM` stays (ADR 0080).

## Consequences

- The drawing on the page of the picture info follows its switch at once.

## Alternatives considered

- **Keep the global switch and add exceptions** – three switches for two elements.
