# 0034 – Ship five OFL fonts for the picture info

- Status: accepted
- Date: 2026-12-17

## Context

The picture info was drawn only with DejaVu Sans (from apt). Users want to choose the
look of the text, including bold. Text is drawn with Pillow (no `pygame.font`), and the
web interface draws a preview of the box with the same text. The frame must not depend on
fonts that differ between Raspberry Pi OS images, and the browser loads nothing from third
parties.

## Decision

- The package ships five fonts under the SIL Open Font License 1.1, regular and bold,
  unchanged files from google/fonts: Atkinson Hyperlegible, Cabin Condensed, Crimson Text,
  Arvo, Comic Neue. They live in `src/pishow/server/static/fonts/<id>/` with `OFL.txt`
  and `coverage.txt` (code points of both weights, written by `tools/fonts.py`).
- `overlay.font` is one of these ids or `""` (DejaVu Sans, the default); `overlay.bold`
  chooses the bold weight.
- The display draws a character a font lacks (★, other scripts, € in Arvo) with DejaVu
  Sans on the same baseline (`render.Face`), using `coverage.txt` so that it needs no font
  library beyond Pillow.
- The web interface loads the same files with `@font-face` from `/static/fonts` for the
  preview.

## Consequences

- The wheel grows by about 760 KB. A new font must stay small (no variable fonts, no
  large CJK sets), get a `coverage.txt`, a REUSE annotation and a line in
  `THIRD_PARTY_NOTICES.md`.
- Text in other scripts keeps working through the fallback, but then mixes two designs.

## Alternatives considered

- **Fonts from apt (fonts-\*)** – package names and contents differ between bookworm and
  trixie, and the browser could not load them for the preview.
- **Any system font by path** – not portable, no preview, and the setting would break when
  a package is removed.
- **Fonts loaded from the internet at first use** – the frame must work offline, and the
  browser loads nothing from third parties.
