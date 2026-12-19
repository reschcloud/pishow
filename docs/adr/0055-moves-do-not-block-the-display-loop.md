# 0055 – Moves in the slideshow do not block the display loop

- Status: accepted
- Date: 2026-12-19

## Context

The display prepared every picture in one worker thread and waited for it in the loop, up
to 60 s. "Previous" after the end of an ad-hoc mode waited about 20 s on a Pi Zero 2 W:
its picture was queued behind the download of the next, uncached remote picture. While
the loop waited, no other button worked.

## Decision

- Next, previous, "show" and the timer never block the loop. A move waits at most 0.5 s
  (`QUICK_S`) for its picture; otherwise the loop goes on (commands, picture info, dimming)
  and shows the picture when it is ready. A newer move replaces one that still loads.
- Previous and "show" prepare their picture in a second worker thread (`urgent`), so that
  they do not wait behind a download of the next picture.
- After `PREPARE_TIMEOUT_S` the move is given up; the current picture stays one more turn.
- The status names the picture that "previous" brings back (`previous_image_id`). The live
  view loads it ahead and shows it at once when the button is pressed, as for "next".

## Consequences

- Buttons react at once, also on slow sources.
- Two pictures can be decoded at the same time; on a Pi Zero this costs memory for one
  more picture for a moment.
- A move that was replaced may stay in the history without having been on the screen.

## Alternatives considered

- **Cancel the running download** – `rclone cat` and HTTP downloads in a thread cannot be
  cancelled cleanly, and the next picture would be needed again soon.
- **More prepare threads for everything** – more memory on a Pi Zero for no gain.
