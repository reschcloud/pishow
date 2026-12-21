# 0021 – Cached pictures are scaled to the screen, and each picture shows at least 15 s

- Status: accepted; scaling and JPEG quality are settings by 0041; conversion of shorter display times superseded by 0080
- Date: 2026-12-17

## Context

ADR 0018 keeps the original of each loaded picture in the cache. A photo from a
current camera or phone has 5 to 15 MB; the frame shows it on a screen with 2 MP
(1920 × 1080) or 8 MP (4K). Most of the cache holds pixels that are never shown, and
decoding a large original on a Pi Zero 2 W takes several seconds. With short display
times, a slow source (WebDAV over the internet, SMB over WLAN) cannot deliver the next
picture in time.

## Decision

- `cache.fetch` loads the original into a temporary file, reads its metadata (EXIF,
  XMP, IPTC: only the original has all of them), scales it so that it covers the screen
  (`imaging.scale_for_screen`, JPEG quality 90, EXIF kept with orientation 1) and stores
  only the scaled file. A JPEG that is not larger than the screen is kept as it is.
  If scaling fails, the original stays in the cache.
- The display writes the size of its screen to `/var/lib/pishow/screen`
  (`cache.remember_screen`); the server and the warmer read it (default 1920 × 1080).
  Each row records the size it was made for (`cached_for`, `WIDTHxHEIGHT`) and its bytes
  on the card (`cached_bytes`, used by the limit). A picture made for a smaller screen
  (or the original of an older release, `cached_for` NULL) is loaded again when the
  screen became larger; a smaller screen uses the existing file.
- "Download original" in the web pages streams the original from the source
  (`rclone cat`) without storing it.
- The display prepares the next picture and loads the 2 after it into the cache in a
  thread of its own (`AHEAD = 3`, `Playlist.peek_ahead`).
- The display time has a fixed minimum of 15 s (`config.MIN_INTERVAL_S`); it is not a
  setting. Shorter values of older releases become 15 s when the config is loaded; the
  API and the forms refuse them.

## Consequences

- The cache holds 10 to 20 times more pictures in the same space.
- The original is loaded once for each picture and each screen enlargement; a change of
  screen to a larger one loads the whole cache again over time.
- Metadata come from the original, also when the scaled copy would lose XMP or IPTC.
- 15 s plus 2 pictures loaded ahead give a slow source about 45 s for each picture.

## Alternatives considered

- **Keep originals and scale when showing** – the cache stays 10 to 20 times larger, and
  each showing decodes the large file again.
- **Scale to a fixed size (for example 4K)** – wastes space on small screens and is
  too small for larger ones.
- **A setting for the minimum display time** – a value below what the source and the Pi
  can deliver gives black gaps; the frame should not offer it.
