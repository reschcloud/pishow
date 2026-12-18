# 0041 – Cache scaling and JPEG quality are settings

- Status: accepted
- Date: 2026-12-18

## Context

ADR 0021 always scales cached pictures to the screen with JPEG quality 90. Users want
to choose whether the cache scales pictures at all, for example to keep originals for
another purpose or to avoid re-encoding, and they want to choose the JPEG quality for
the space and quality trade-off.

## Decision

- `system.cache_scale` (default on) says whether cached pictures are scaled to the
  screen before storing. Off: `cache.fetch` stores the downloaded original file
  unchanged (also for picture addresses). On: it uses `imaging.scale_for_screen` as
  before; a JPEG that is not larger than the screen still stays unchanged.
- `system.cache_jpeg_quality` (default 90, range 1 to 100) is the JPEG quality passed to
  `imaging.scale_for_screen` when it re-encodes a picture (scaled pictures and formats
  that become JPEG).
- `cached_for` describes the stored variant: `WIDTHxHEIGHT` (or `WIDTHxHEIGHT@quality`
  when the quality is not 90) for a scaled file, `original` for an unscaled original,
  NULL for an original of an older release or a failed scaling. `cache.fits` checks the
  screen size, the scaling switch and the quality together: changed settings make a
  cached file unfit, so it is loaded again when needed. An older cached file with
  `WIDTHxHEIGHT` and no quality counts as quality 90.
- Settings › System › Cache shows both fields; the JPEG quality field is hidden while
  scaling is off (without JavaScript it stays available). Cache help and the help page
  describe both.

## Consequences

Defaults keep the behavior of ADR 0021. With scaling off the cache uses much more space
and the display decodes original pictures; users choose this deliberately. Changing
scaling or quality reloads each cached picture on its next use; emptying the cache does
not change these settings.

## Alternatives considered

- **A fixed quality** – users cannot trade quality against SD card space or decode time.
- **Apply settings only to newly loaded pictures** – existing files would keep old
  settings for a long time and the displayed quality or size would be inconsistent.
- **Scale locally stored pictures too** – local sources are not in the cache; they stay
  untouched.
