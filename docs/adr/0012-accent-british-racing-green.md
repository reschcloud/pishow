# 0012 – Accent color British racing green, layout as in the other reschcloud apps

- Status: accepted
- Date: 2026-12-16

## Context

ADR 0005 has pishow follow DESIGN.md, including its blue default accent. The operator
wants pishow to look like the other reschcloud web apps, `podcast-radio` in particular
(top bar, buttons, footer), but with an accent of its own so the apps are easy to tell
apart: British racing green. DESIGN.md (standard 1.6, section 2.1) allows a
project-specific accent when an ADR records it.

## Decision

- Accent tokens:

  | Token | Dark theme | Light theme |
  |---|---|---|
  | `--accent` | `#4a9d6c` | `#004225` (British racing green) |
  | `--accent-hover` | `#62b383` | `#0b5a35` |
  | `--on-accent` | `#0b1a12` | `#ffffff` |
  | `--accent-soft` | `rgba(74, 157, 108, .18)` | `rgba(0, 66, 37, .12)` |

  `#004225` has only 1.6:1 against the dark background, so the dark theme uses a lighter
  green with dark text on it (accent 5.7:1 on `--bg`, text 5.4:1 on the accent). The light
  theme uses the real color (10:1 on `--bg`, white text 11.6:1).
- Favicon, manifest and `theme-color` use the same palette.
- Surfaces, text, status colors and layout are those of `podcast-radio`: top bar with the
  name left, the menu (text only) in the middle and sign-in/out as an icon button on the
  right, the menu in a second row on phones; footer centered; switches for on/off
  settings; segmented controls for theme and language.
- The status color green (`--ok`) stays; state always has a dot plus a word, so it is not
  confused with the accent.

## Consequences

ADR 0005 stays valid; this ADR records the deviation from the default accent. A different
accent needs a new ADR and an update of the table in DESIGN.md, section 2.1.

## Alternatives considered

- **Keep the blue default** – the operator wants the apps to be told apart.
- **`#004225` in both themes** – links and focus rings would be nearly invisible in the
  dark theme.
