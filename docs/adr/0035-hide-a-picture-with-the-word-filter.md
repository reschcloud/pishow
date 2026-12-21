# 0035 – Hide a picture by putting its path into the word filter

- Status: accepted, extended by 0038; conversion of hidden pictures at the start superseded by 0080
- Date: 2026-12-18

## Context

ADR 0027 kept hidden pictures in `images.hidden` and listed them under Settings ›
Slideshow › Hidden pictures. Next to "Hide pictures with these words" (the word filter,
`slideshow.exclude`) users could not tell which of the two a "hidden picture" was, and
the two lists had to be searched in two places.

## Decision

- "Hide" (live view, picture page, `PATCH /api/v1/images/{id}` with `hidden`) adds the
  path of the picture in its source (`relpath`) as a line of `slideshow.exclude`, once.
  "Show again" removes exactly that line. A picture is hidden when its path is a line of
  the filter; the page Hidden pictures is gone (`/settings/hidden` redirects to the
  slideshow settings).
- Level as before: `control` may hide and show again (ADR 0027).
- At the first start of the server, rows with `images.hidden = 1` from older versions
  become lines of the filter, and the column is set to 0. The column stays (no migration
  that drops it).
- This supersedes the part on hidden pictures of ADR 0027; favorites and new pictures stay.

## Consequences

- One place shows everything that keeps pictures out; a hidden picture stays hidden when
  its source is deleted and added again.
- The word filter matches parts of texts: a path line also hides a picture with the same
  path in another source, or a longer path that contains it.
- The filter grows with each hidden picture; it is text in the config and a substring
  test per candidate.

## Alternatives considered

- **Keep `images.hidden` and rename the page** – two lists stay two lists.
- **An exact path match (a second list `hidden_paths`)** – exact, but again a second place.
