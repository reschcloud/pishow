# 0040 – Fetch interval only for picture sources with one picture

- Status: accepted
- Date: 2026-12-18

## Context

The setting “newest picture every N pictures” (ADR 0017) was shown for every picture
source. For a folder with many pictures it is unclear which picture “the newest” means,
and the setting mostly serves webcams or other sources with one picture. The long label
also put the number field on a separate line.

## Decision

- The control is called “Alle N Bilder abrufen” (English “Fetch every N pictures”) and
  the number field sits in the sentence where the N is.
- Settings › Slideshow shows the control only for a source for which the slideshow has at
  most one picture. A source with more than one picture has no such control.
- Saving the slideshow settings clears `every_n` for a source with more than one picture.
  The playlist and the share calculation also ignore a stored `every_n` when the source
  has more than one picture (for example in an old `config.toml`).

## Consequences

A source with one picture (a webcam or a single picture) keeps its fetch interval in
every order. When a source grows to more than one picture, its interval stops working
and is removed on the next save. When it goes back to one picture, it works again with
the saved value until the next save of the slideshow settings.

## Alternatives considered

- **Keep the option for all sources** – the setting has no clear meaning for a folder of
  many pictures.
- **Remove the setting from the configuration** – old configurations still contain the
  field; ignoring it at runtime needs no migration and keeps inherited configurations
  readable.
