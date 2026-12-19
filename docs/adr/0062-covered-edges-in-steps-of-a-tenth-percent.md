# 0062 – Covered edges in steps of 0.1 %

- Status: accepted
- Date: 2026-12-19

## Context

The covered edges of the screen (`display.edge_*_pct`) were whole percents. On a Full HD
screen 1 % is 11 px of the height and 19 px of the width: too coarse to match a frame
that covers a few pixels. Percent values are whole numbers by convention (AGENTS.md).

## Decision

- The four edges are floats with steps of 0.1 % (about 1 px of the height and 2 px of
  the width on Full HD), range 0 to 20.
- They stay percent, not pixels: the covered part is a physical part of the panel, and
  the same percent stays right when the frame uses another screen mode (`fit_mode`).
- The − and + buttons step 0.1; holding one repeats, after 1 s 5 times faster.
- `/control/edges` and the IPC command accept decimals and refuse values outside 0–20.

## Consequences

- Old whole-number settings load unchanged.
- The edges are an exception to the rule of whole-number percents.

## Alternatives considered

- **Pixels** – exact, but wrong after a change of the screen mode or the screen.
- **Steps of 0.5 %** – still 5 to 10 px on Full HD.
