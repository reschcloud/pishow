# 0078 – States as icon and word, and a calmer live view

- Status: accepted
- Date: 2026-12-21

## Context

States were small pills: a colored dot and a word on a soft background (DESIGN.md of the
reschcloud standard, sections 2 and 5). Across the settings they looked like a generic
template and repeated words such as "OK" or "Connected" next to lists that already say
what they are. The live view showed the picture info and the info card twice: in the
copy of the screen and as text beside it. Its picture area took the shape of the copy of
the screen only once that copy had loaded, so the page jumped; the screen button showed
the current state instead of what it does; the first spotlight tile looked chosen while
no spotlight ran; and the party icon that marks spotlight pictures on the screen did not
appear where a spotlight is started.

## Decision

- A state is an icon in its color and a plain word (`m.badge`), no dot and no pill.
  Problems (`warn`, `err`) color the word too. Where the icon says as much as the word
  (a source that works, the connected WLAN), the icon stands alone and the word is its
  name (`title`, `aria-label`). This departs from DESIGN.md, sections 2 and 5, for
  pishow.
- The live view shows beside the copy of the screen only where the picture comes from
  ("From the picture source …", with a folder icon), the controls and the marks.
- The picture area has the shape of the visible screen (turned, without the covered
  edges), from the size the display reports, before and while a picture loads
  (`web._screen_shape`, an SVG of that shape in the same grid cell, no style attribute).
- The screen button shows what it does: "switch off" while the screen is on.
- No spotlight tile is chosen while none runs; one must be chosen to start. A running
  spotlight shows its time left in its stop button.
- The icon of a spotlight is a spotlight beam (MDI `spotlight-beam`): on the screen
  (`static/mdi/spotlight-beam.png`, amends ADR 0049), in the heading of the spotlight
  card and in the recent list.

## Consequences

- Fewer colored shapes on the pages; problems still stand out by color and word.
- The live view no longer tells the place, date or camera as text; they are in the
  picture info on the screen and on the picture page.
- Other reschcloud apps keep the dot and word until the standard changes.

## Alternatives considered

- **Keep the pill, drop only the dot** – still the template look the change is about.
- **Icons only everywhere** – a warning or an error needs its reason in words.
