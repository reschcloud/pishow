# 0038 – Picture addresses are exempt from hiding and the word filter

- Status: accepted
- Date: 2026-12-18

## Context

ADR 0035 made "Hide" add the path of a picture to the word filter `slideshow.exclude`,
which matches file names, folders and metadata. A picture address (`image_url`, ADR 0033)
is a single evolving picture with one row whose relative path is its address; hiding it
with a line in the word filter is confusing and a matching word hides the webcam without
the user intending it. A webcam is a source of its own that is switched on or off as a
whole (ADR 0032).

## Decision

- Picture sources with `Source.on_demand` (`ON_DEMAND_TYPES`, today `image_url`) are
  exempt from the word filter: `load_candidates` ignores `exclude` for their rows, and
  the settings mix count does the same.
- Such pictures are never reported as hidden: the live view, the picture page and the
  API show `hidden: false`; they are never marked as not shown because of the word
  filter or hiding.
- The web interface shows no "Hide" button (live view, recent list, picture page) for
  their pictures. The API answers `PATCH /api/v1/images/{id}` with `hidden: true` with
  `409 not_hideable`; `hidden: false` is a no-op. Favorites stay available.
- Lines in `slideshow.exclude` that match a picture address stay in the config but have
  no effect on that source.

## Consequences

- Webcams and other picture addresses cannot disappear because of a word filter or an
  old hidden path. To remove one, switch its picture source off or delete it.
- The rule from ADR 0035 now has an exception documented in the API and help texts.
- The mix preview on the settings page counts the pictures of a picture address
  regardless of the filter.

## Alternatives considered

- **Hide the picture address as a whole** – that is already the switch of the source
  under Settings › Slideshow (ADR 0032).
- **Keep hiding with the path of the address** – the address changes with the picture
  or is a URL the user never sees; "Show again" is hard to find there.
