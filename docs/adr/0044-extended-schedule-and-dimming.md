# 0044 – Weekday/weekend schedule, several windows per day and night dimming

- Status: accepted; the format of the schedule superseded by 0072
- Date: 2026-12-18

## Context

The simple one-window schedule of ADR 0011 cannot express different weekend hours or a
break in the afternoon. Users also want the screen darker at night without switching it
off completely.

## Decision

- The display schedule has two multiline text fields, `schedule_weekdays` and
  `schedule_weekend`, each with one `HH:MM-HH:MM` window per line. Empty means off all
  day; equal times mean on all day; a window after midnight belongs to its start day.
  Old `on_time`/`off_time` config files are migrated to both fields on load.
- `schedule.wanted_on_schedule` decides whether the display should be on; it checks
  today's windows and yesterday's windows crossing midnight. `schedule.sleep_seconds_schedule`
  finds the next start across the week and keeps the update window awake.
- `display.dim_enabled`, `dim_from`, `dim_to`, `dim_pct` (0 to 90 %) darken the rendered
  frame with a black overlay at night. Dimming is independent of the power schedule and
  applies to pictures and info screens.
- Settings › Display shows the new fields; the dim time and percentage fields are hidden
  while dimming is off.

## Consequences

Existing schedules keep working. A manual screen switch still lasts until the next
switching time. Dimming only overlays pixels; it does not change HDMI brightness or CEC.

## Alternatives considered

- **Cron/systemd timer per window** – cannot change from the web interface without root
  helpers and duplicates display state.
- **Change the TV backlight by CEC** – not supported consistently.
