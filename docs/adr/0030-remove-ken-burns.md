# 0030 – Remove the Ken Burns effect and the larger cache copies

- Status: accepted
- Date: 2026-12-17

## Context

ADR 0026 added a slow pan over a picture prepared 15 % larger than the screen. The
setting, the motion path, the separate rendering path for moving pictures and the
larger cached copies add complexity and memory use. The effect is not wanted.

## Decision

- Remove `slideshow.motion`, the Ken Burns rendering path and the 15 % larger cache
  size. Pictures are prepared and cached at the logical screen size again.
- Existing configuration files that still set `slideshow.motion` load normally; the
  unknown key is ignored.
- Keep the cache scaling and minimum display time of ADR 0021 unchanged.

## Consequences

- The display has one rendering path for every picture: decode, lay out, compose the
  overlay and QR code, then blit.
- The display loop wakes at most every 100 ms instead of 25 times per second while a
  picture moves.
- Cached remote pictures return to screen size, about 30 % smaller in bytes than with
  motion on. Pictures cached while motion was on stay larger until loaded again.
- The Settings › Slideshow page no longer shows the Ken Burns setting.

## Alternatives considered

- Keep the setting and only remove the 15 % cache size: not wanted; the effect itself
  is removed.
- Move the pan to a GPU shader: more platform-specific code for a feature that is not
  wanted.
