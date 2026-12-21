# 0072 – A weekly schedule with a line per day, edited on a timeline

- Status: accepted; conversion of the old schedule fields superseded by 0080
- Date: 2026-12-20

## Context

The display and every info card had two text fields of time windows, one for Monday to
Friday and one for the weekend (ADR 0044, 0059). Users want a different plan for each
weekday and several windows per day, and they want to see when which info card shows
without opening each card. Text fields with one window per line are hard to read for
seven days, and a window across midnight that "belongs to its start day" is easy to
misread.

## Decision

- One field `schedule` replaces `schedule_weekdays` and `schedule_weekend`, in
  `display` and in each card. Its text has one line per day or range of days, each with
  its windows: `mon-fri 06:30-08:00 17:00-23:00`. Days are `mon` … `sun`, ranges
  (`mon-fri`) and lists (`sat,sun`) are allowed. A window lies inside its day: start
  before end, end at the latest `24:00`. A day without a line is off. A window over
  midnight is two windows (`fri 22:00-24:00`, `sat 00:00-02:00`); the screen does not
  switch at midnight because the state does not change.
- `schedule.normalize` stores the shortest form: overlapping windows merge, equal
  neighbouring days share a line. `config.load` converts the old fields (and the older
  `on_time`/`off_time`): a window across midnight goes on the next morning, equal times
  become `00:00-24:00`. A bad old value keeps the default.
- The web interface shows a timeline (app.js, `data-week`): on Settings › Display a row
  per day; on Settings › Info cards, which becomes a menu item of its own, one row per
  card for the day of a tab, in the order of the list, with the parts hatched where a
  card higher in the list shows. Clicking or dragging adds, moves and resizes windows in
  steps of 15 min; a chosen window has time fields, "copy to Mon–Fri", "copy to all days"
  and delete. The timeline writes the same text as `schedule.format_week` into the text
  field, which stays the form value and the fallback without JavaScript. The card page
  no longer has schedule fields.
- Night dimming and the update window keep their simple daily window (ADR 0044, 0010).

## Consequences

Every weekday can differ, and the order of the cards is visible on one screen. The text
format is the same for the display and the cards, in `config.toml`, the backup and
`PUT /api/v1/config`. Scripts that wrote `schedule_weekdays`/`schedule_weekend` through
the API must write `schedule`; the old keys are converted only when `schedule` is
missing. An older release that reads a new `config.toml` does not know `schedule` and
falls back to its default schedule. The parser in app.js and in `schedule.py` must
accept and write the same text.

## Alternatives considered

- **Seven text fields per schedule** – longer pages, still no overview of the cards.
- **A table in TOML (`[display.schedule] mon = "…"`)** – the forms and `PUT /config`
  handle flat values; one string keeps them simple.
- **A schedule per card on its own page** – no view of which card covers which.
- **Windows across midnight in the new format** – the timeline would need rows that
  spill into the next day; two windows say the same plainly.
