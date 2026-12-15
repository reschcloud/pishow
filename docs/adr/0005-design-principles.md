# 0005 – Follow the shared design principles

- Status: accepted
- Date: 2026-12-15

## Context

The reschcloud apps share users. A shared visual language and shared interaction rules
make each app easier to learn and save design work.

## Decision

- The web interface follows DESIGN.md of the project template
  (<https://github.com/reschcloud/project-template/blob/main/DESIGN.md>): calm main view,
  one text size, one accent, status colors only for state, Auto/Light/Dark, Material
  Design Icons as the icon set (shipped as inline SVG), no third-party resources, German
  and English.
- Deviations of this app:
  - The controls of the companion view (previous, pause, next, display) are 3.2 rem
    square buttons: they are the main purpose of the page on a phone.
  - The picture frame itself (the HDMI output) is not a web UI: it shows only the picture,
    the optional text box (white on translucent black, DejaVu Sans) and an info screen
    with the address when nothing else can be shown.
  - The only external link is "Map" on the image page (OpenStreetMap, new tab, on click).

## Consequences

New UI elements use the existing tokens; a new color needs a token for both themes.
