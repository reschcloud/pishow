# 0073 – Fewer settings for a frame that runs all day

- Status: accepted; conversion of older files and the redirects superseded by 0080
- Date: 2026-12-20

## Context

pishow runs for weeks without attention. Several settings made sense only for a short
show, not for a frame on the wall: the orders “Newest first”, “Oldest first”, “By folder”,
“Long unseen” and “Around this time of year” repeat the same sequence after every start
(ADR 0043, 0050); a frame without a cross-fade looks broken; the length of the fade and the
number of pictures in the live view list are tuning nobody needs. The same orders are also
offered for a while in the live view as ad-hoc modes (ADR 0047), which is the right place
for them. Choices with three levels (favorites and new pictures 1×/2×/4×, ADR 0027; how
the sources mix, ADR 0017; who may use the live view without sign-in, ADR 0053) were hard
to read, and Settings › System had grown into a long page next to two small pages for the
API and the logs (ADR 0051).

## Decision

- The slideshow always shuffles (every picture once per round, the boosts of ADR 0027,
  the source mix of ADR 0017). `slideshow.order` is gone. The orders stay as modes of
  the live view; in the interface they are called **Spotlight** (German too); code and
  API keep the name `adhoc`.
- The change of picture is always a cross-fade of `config.FADE_S` = 3 s.
  `slideshow.transition` and `slideshow.transition_s` are gone.
- Favorites and new pictures have a switch each (`slideshow.favorites`,
  `slideshow.new_pictures`): on = `config.BOOST` = 4 times as often. Defaults: favorites
  on, new pictures off.
- The mix is a switch `slideshow.weighted` (“Weight the sources by hand”): off = every
  picture equally often, on = the sliders of the sources set the shares.
- The live view list shows `config.RECENT_COUNT` = 24 pictures; `companion.recent_count`
  is gone.
- `companion.public` is a switch “Live view without sign-in”, default on: on = the level
  `control`, off = `off` (`Companion.level`). The level `view` alone is no longer offered.
- `config.load` converts older files: `mix = "weights"` → `weighted = true`;
  `favorites`/`new_pictures` `"normal"` → off, `"more"`/`"often"` → on; `public`
  `"control"` → on, `"off"` and `"view"` → off (closed rather than more open). The other
  removed keys are ignored. Older log entries “order changed” keep their text.
- Settings › System: the cards Status, Appearance (language, theme and the name of the
  frame), Load (the charts of ADR 0028), Storage (cache, USB drive and the largest file of
  ADR 0033, moved from Settings › Picture sources) are open; from Updates on every card is
  closed (`details.card.fold`) unless it shows a result or an error: Updates,
  Notifications, Settings backup, Access and password, HTTPS certificate (no longer “For
  experts”), API, Logs and, last, Restart and reset (restart, shut down, factory reset of
  ADR 0074). `/settings/api` and `/settings/logs` redirect (308) to their cards; a link to
  a closed card opens it (app.js).
- The status card judges the writes to the SD card: “High” above 2 GB a day
  (`web.WRITE_WARN_PER_DAY`), from the figures of the last 24 hours if they cover at least
  6 hours, else from the bytes since the start; before that “Measuring”.
- Settings › Picture sources shows one state per source: OK, Error (last sync failed or
  the display cannot reach it, ADR 0060) or Disabled. All kinds of sources to add are in
  one closed card. On Settings › Slideshow a source that is not ticked is grey and its name
  opens its settings.
- Settings › Wi-Fi names the connected network in the status only when it is not one of
  the saved networks; the switch of the setup network is the last card.

## Consequences

The slideshow page has five fields and the source list. A frame that showed newest first
shuffles after the update; the release notes say so and point to the spotlight. A frame
that allowed only viewing without sign-in now asks for sign-in until the switch is on
again. Tests that need a fixed order set it on the playlist; the display tests set
`FADE_S` to 0.

## Alternatives considered

- **Keep “Around this time of year” as an order** – it changes every day, but with few
  pictures per season it repeats the same ones all day; as a spotlight it has a duration.
- **Keep three levels for the boosts** – 2× was hardly different from 1× in a large
  library.
- **Map “view” to on** – it would give control to visitors whom the operator had allowed
  only to look.
- **Separate pages for API and logs** – one more menu item each for pages that are rarely
  opened.
