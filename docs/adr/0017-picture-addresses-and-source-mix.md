# 0017 – Picture addresses as a source, and how the slideshow mixes sources

- Status: accepted; the three weights are extended to five steps on a slider by 0027;
  the part about the source type `image_url` is superseded by 0033; every-N is limited to
  one-picture sources by 0040; the choice of the mix superseded by a switch in 0073
- Date: 2026-12-16

## Context

Users want webcam stills and single pictures on the web in the slideshow, and they want
to decide how often a source appears. Until now shuffle treated every picture alike: a
source with 50 pictures next to one with 5 000 was almost never seen, and a webcam with
one picture never.

## Decision

- Source type `image_url`: up to 20 addresses (http or https, also in the home network,
  optional HTTP Basic sign-in). `python -m pishow.sources.download images` fetches them in
  the normal sync job, from every minute on. It sends `If-None-Match`/`If-Modified-Since`
  and compares a SHA-256 of the content, so a picture is stored only when it changed, as
  `cam-<hash of the address>-<time of the change>.<ext>`; a new file gets a new row, so
  the display and the companion view pick it up like any new picture. Pillow must open
  the content (error pages are refused). `keep` 0 keeps only the newest picture, N keeps N;
  `max_age_min` drops pictures that have not changed for that long (camera off). The
  password is read by the download process from `credentials.toml`, never passed on the
  command line. Pictures without a date get the time of the change as `taken_at`.
- Slideshow `mix`: `pictures` (default, as before: every picture equally often) or
  `weights`: shuffle picks a source by its weight (`rare` 1, `normal` 3, `often` 9),
  then the next picture of that source's own round.
- Per source `every_n`: when N > 0, the source is left out of the normal pick and its
  newest picture (highest id) comes after every N other pictures, in every order.
- `Playlist.peek_next` reserves the picture `next` will return, so prefetching and the
  companion view's preview stay right with random choices.
- Settings › Slideshow lists the sources with weight, every-N and the expected share
  (`playlist.shares`, the same formula in `app.js` while editing).

## Consequences

Default behavior does not change. Weights only count for shuffle; the sequential orders
and "on this day" keep their order and only take every-N in. A webcam that updates
every minute adds a row and a preview every minute; `keep` limits the rows.

## Alternatives considered

- **Weights as a multiplier per picture** – a small source stays rare however high its
  weight; not what users asked for.
- **Fetch a webcam just before it is shown** – the freshest picture, but the display
  process would need network access and could hang on a slow camera; the interval of one
  minute is close enough.
- **Overwrite one file per webcam** – the row would keep its id; previews and the
  companion view would show the old picture until they are made again.
