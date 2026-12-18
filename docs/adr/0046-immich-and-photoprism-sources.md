# 0046 – Immich and PhotoPrism picture sources

- Status: accepted
- Date: 2026-12-18

## Context

Self-hosted photo collections are popular alternatives to folders and WebDAV. Users want
albums from Immich and PhotoPrism in the slideshow without exporting them.

## Decision

- New cached source types `immich` and `photoprism` list pictures over the server HTTP
  API (`sources/gallery.py`). Immich uses `x-api-key` (`/api/albums`, `/api/search/metadata`,
  `/api/assets/{id}/original`); PhotoPrism uses an access token or user/password session
  (`/api/v1/photos`, `/api/v1/photos/{uid}/dl`).
- The API key/token/password is stored in `credentials.toml` as the source password.
  `path` selects an Immich album (name or ID) or a PhotoPrism album ID/search query;
  empty lists all pictures.
- Listings are applied fully through `cache.apply_listing` like remote folders; pictures
  are loaded into the cache when needed via `cache.stream_original`. The source is read
  only; pishow never calls write endpoints. Gallery sources are skipped in rclone config.

## Consequences

Immich/PhotoPrism pictures use the same cache, scale/quality settings, cache drive and
eviction as other remote folders. API changes can require adapters; test connection and
sync logs show HTTP status without leaking keys.

## Alternatives considered

- **WebDAV in Immich/PhotoPrism** – not every server exposes the library as WebDAV and
  album filtering is missing.
- **Full download through rclone** – downloads the whole library instead of one album and
  bypasses album selection.
