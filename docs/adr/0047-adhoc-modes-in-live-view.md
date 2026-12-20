# 0047 – Temporary ad-hoc modes in the live view

- Status: accepted, extended by 0049 and 0050, renamed “Spotlight” and the configured order replaced by the shuffle in 0073
- Date: 2026-12-18

## Context

A frame usually runs for days and is not started when someone sits in front of it. A
permanent order setting therefore helps less than a quick temporary mode started from
the phone.

## Decision

- The live view offers six temporary modes: newest, long unseen, oldest, favorites,
  on this day, and 4 stars and up (`rating >= 4`). The user selects a duration of 30
  minutes, 1 hour, 3 hours or 6 hours before starting; a running mode shows its name and
  remaining time and has a stop button.
- `Playlist.set_adhoc` keeps the configured `slideshow.order` as the default and applies
  the mode on top: sequential modes use their order, favorites/4-stars filter the
  candidates and play in shuffle. Every-N, weights, boosts and duplicate collapsing still
  apply to the filtered candidates.
- The display process stores the mode and a monotonic deadline; `POST /control/mode`
  talks to the display over IPC (`cmd = "adhoc"`). On expiry it clears the override and
  resumes the configured order; `status` reports `adhoc` and `adhoc_left`, so the SSE
  live view updates when the mode starts or ends.

## Consequences

The permanent order setting remains the normal behavior. An ad-hoc mode is not stored in
the config and survives a browser reload but not a display restart. Starting a mode shows
its first picture immediately; stopping keeps the current picture until the next turn.

## Alternatives considered

- **Only permanent order settings** – does not fit a frame that runs continuously.
- **Store modes in config** – would leave stale temporary modes after a restart and mix
  with normal settings.
