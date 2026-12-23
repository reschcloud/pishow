# 0085 – Touchscreen: previous and next, with an answer at once

- Status: accepted
- Date: 2026-12-23

## Context

Frames with a touchscreen (the official DSI display, USB touch monitors) should change the
picture by touch. The next picture may take seconds (loading from the network, scaling on a
small Pi) and a cross-fade takes 3 s: without an answer people tap again and skip pictures.

SDL's kmsdrm driver reads touchscreens itself through evdev, with hotplug; Debian builds
it with libudev, and the display service is already in the group `input`.

## Decision

- Only two actions: a tap on the left half or a swipe to the right is "previous", a tap on
  the right half or a swipe to the left is "next", as seen on the turned picture.
  `display.touch_reverse` swaps them for reading from right to left.
- The events come from SDL (`FINGERDOWN`, `FINGERMOTION`, `FINGERUP`); `display/touch.py`
  holds the gestures without pygame. More than one finger, a vertical movement and a
  finger that stays longer than 1.5 s do nothing.
- A touch is answered at once with an arrow at the edge, before the frame waits for the
  picture. Until the picture has changed no other touch counts, at most for 10 s.
- After a touch the cross-fade takes 0.5 s (amends ADR 0073 for this case). A touch during
  the normal cross-fade ends it.
- Touches do nothing on the setup screen, the test picture for the edges and the screen
  without pictures. Whoever can touch the frame may change the picture:
  `companion.public` is only for the network.

## Consequences

- No new package, permission or process.
- While the screen is off, SDL gets no input: a touch does not wake the frame.
- Not tested on real touchscreens yet (`docs/hardware-test.md`).

## Alternatives considered

- **Read evdev in Python** – works with the screen off too, but slots, lost events and
  hotplug would be our own code. Possible later only for waking up.
- **Collect fast taps and jump several pictures** – every step would need its picture
  loaded, and unintended double taps would skip pictures.
- **Pause, picture info and buttons on the screen** – later, if somebody needs them.
