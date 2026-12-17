# 0026 – The Ken Burns effect is a slow pan over a slightly larger picture

- Status: superseded by 0030
- Date: 2026-12-17

## Context

A slow movement over the picture makes a frame look alive. A real zoom scales the picture
again for every frame; on a Pi Zero 2 W or Pi 3 that costs too much CPU in pygame and
makes the movement jerky. Remote pictures are cached scaled to the screen (ADR 0021), so
there is no room to move without a larger copy.

## Decision

- `slideshow.motion` (off by default) switches the effect on.
- The picture is prepared once, 15 % larger than the screen (`MOTION_ZOOM`), and only the
  visible part moves: from one side to the other over the display time plus the
  transition, with a smooth start and end, at 25 frames per second. Each frame is one blit,
  no scaling.
- Only pictures that fill the screen move: layout "Fill the screen", or "Automatic" for
  pictures with the orientation of the screen. Pictures with a blurred background or black
  borders stand still.
- The overlay text and the QR code stay in place; they are drawn on each frame.
- When motion is on, the cache keeps remote pictures 15 % larger than the screen, so that
  the movement does not need the original.

## Consequences

- The movement costs one blit per frame and works on all supported Pis; a Pi Zero 2 W
  must still be checked on hardware.
- Cached pictures are about 30 % larger in bytes while motion is on; pictures cached
  before stay at screen size until they are loaded again.
- The display loop wakes 25 times per second while a picture moves, instead of a few
  times per second.

## Alternatives considered

- Zoom in or out (real Ken Burns): needs a scale per frame, too slow without the GPU path.
- Move all pictures, also those with borders: the borders would move too, which looks wrong.
- A separate, larger cache only for motion: double storage for the same picture.
