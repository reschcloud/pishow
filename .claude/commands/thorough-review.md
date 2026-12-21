---
description: Thorough code review of the current state of pishow with specialized subagents per area
argument-hint: "[area ...]  (default: all areas)"
---
Run a code review of the current state of pishow (the whole working tree, not a diff).
Areas: `display`, `server`, `sources`, `system`, `web`, `texts`. "$ARGUMENTS" may name
some of them; empty means all.

1. Call the subagent `review-collector`.
2. Then start IN PARALLEL in one message, for each chosen area:
   - `review-robustness` and `review-quality` for `display`, `server`, `sources`,
     `system` (`review-robustness` runs on its default model, opus);
   - `review-ui` for `web` and `texts`.
   Tell each one only its area name; they read `/tmp/pishow-review/areas.txt` themselves.
   If the collector listed unassigned files, add them to the closest area in the prompt.
3. Read `/tmp/pishow-review/checks.txt`. Every failed check is a finding of severity
   high with source C (checks).
4. Verify yourself: open the code of every high finding and of every medium finding you
   doubt. Drop what does not hold, and say how many you dropped.
5. Write the report in English:
   - merge duplicates, also across areas
   - sort by severity: high, medium, low
   - one line per finding, with the source (C, Q, UI, R), the area and `file:line` as a
     link
   - mark findings that break a rule of `AGENTS.md` or an accepted ADR with its number
   Also save the report to `/tmp/pishow-review/report.md`.
6. At the end, suggest which high findings to fix first and whether a fix needs a new
   ADR, a release-note line or a test on a Pi (`docs/hardware-test.md`).
   Change no code yourself.
