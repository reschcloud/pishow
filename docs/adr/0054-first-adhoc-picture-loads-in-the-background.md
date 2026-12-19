# 0054 – The first picture of an ad-hoc mode loads in the background

- Status: accepted, in part superseded by 0058 (the wait)
- Date: 2026-12-19

## Context

ADR 0049 starts a session at once when a mode is chosen. Its first picture can come from a
slow remote source. Loading it in the display loop blocked the loop: the live view did not
answer and the stop button did nothing until the picture was there. A mode with no
eligible picture also replaced the prepared next picture of the normal order.

## Decision

- Extends ADR 0049.
- A mode without an eligible picture records its short session and ends at once; the
  playlist and the prepared next picture stay as they are.
- The first picture of a mode loads in the background. Meanwhile the loop goes on: it
  answers commands, hides the picture info after its time, dims and redraws, but does not
  advance the slideshow.
- It waits for the picture that comes next in the plan. When the plan changes while it
  loads (settings saved, index changed, a source goes offline), it waits for the new next
  picture instead. The picture on the screen is the one the history records.
- After `PREPARE_TIMEOUT_S` (60 s) without the picture it stops waiting; the current
  picture stays for one more turn, as for any slow picture.
- A new mode starts with its own order: the forward history (after "previous") ends there.

## Consequences

- The stop button and the live view work while a remote picture loads.
- The first picture of a mode can come later than the press; the badge shows only with it.

## Alternatives considered

- **Load it in the loop (before)** – blocks the frame for up to 60 s.
- **Show the next picture of the mode that is already cached** – changes the order of the
  mode and needs a second notion of "next".
