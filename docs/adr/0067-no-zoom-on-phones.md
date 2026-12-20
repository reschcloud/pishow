# 0067 – No zoom on phones

- Status: accepted
- Date: 2026-12-20

## Context

On a phone the web interface could be zoomed and moved sideways: by a pinch, a double
tap, iOS zooming into a field, or one element wider than the screen (the word list in
0.18.1). A page that slides sideways looks broken, and zoom is rarely wanted in an
interface built for the phone's width; the installed web app (ADR 0066) should behave
like an app. The operator wants zoom off completely, as in the filmlog app.

## Decision

- Viewport tag `width=device-width, initial-scale=1, maximum-scale=1,
  user-scalable=no` on every page.
- `html { touch-action: manipulation }`: no double-tap zoom; `text-size-adjust: 100%`.
- `html, body { overflow-x: clip }`: nothing can move the page sideways; wide content
  (code, logs) scrolls inside its own box.
- iOS Safari ignores `user-scalable=no`: `app.js` cancels its `gesturestart` and
  `gesturechange` events, which stops the pinch.
- Fields keep 16 px text on touch screens (DESIGN.md), so iOS does not zoom into them.

## Consequences

- People who need larger text use the system's text size or the browser's text zoom
  setting; the layout follows `font-size` in rem/em. This is weaker than pinch zoom for
  people with low vision (WCAG 1.4.4); it was chosen for an interface that is used on
  the phone at its own width.
- Pictures are not zoomed in the page; "Original" on the picture page opens the file.

## Alternatives considered

- **Only prevent accidental zoom (double tap, field focus, overflow)** – what filmlog
  does in CSS; a pinch would still zoom on iOS.
