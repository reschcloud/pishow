# 0049 – Ad-hoc sessions in the history, on screen and ending early

- Status: accepted
- Date: 2026-12-19

## Context

An ad-hoc mode repeats its pictures when its round ends and normally runs until its
deadline, even when only a few suitable pictures exist. The live view shows only the
current mode, so a session that ended by itself is easy to miss, and the operator cannot
see later which pictures it selected and when it started or ended. Its pictures need a
visible mark on the screen and in the recent list (extends 0047).

## Decision

- An ad-hoc session shows every eligible picture at most once. When no unseen picture is
  left, the session ends before its deadline, resumes the configured order, and reports
  the end through the normal status event. Every-N, weights, boosts and duplicate
  collapsing still apply to the candidate set, but a session never repeats a picture.
- `adhoc_sessions` stores each session with mode, start, end and reason (time, exhausted,
  stopped, replaced or restart). `history.adhoc_session` names the session that selected
  a picture; open sessions are closed at display start.
- The live view lists the start and end of ad-hoc sessions between its pictures. Pictures
  from a session have a party-popper icon in that list, and the display draws a fixed
  party-popper badge in the top-left corner of the picture. The badge ignores the
  picture-info and QR code settings and cannot be moved.
- Starting a mode with no eligible picture ends it at once without disturbing the
  prepared next picture of the normal order. The first picture of a new mode loads in
  the background, so the live view and the stop button stay responsive. Ending a mode
  that already ended is a no-op without an error.

## Consequences

The history grows by a few session rows; the existing history limit removes old picture
rows as before. The display writes sessions and history rows on the same SQLite
connection, so the server sees them without extra IPC. The badge is part of the picture
frame, not the timed overlay.

## Alternatives considered

- **Repeat ad-hoc pictures until the deadline** – keeps a mode running with a single
  picture all day and makes the end invisible.
- **Store the session marker only on the image** – loses the start and end times and
  cannot show several sessions of the same picture.
