# 0086 – Webcams and picture addresses: only in the spotlight "Webcams", without marks

- Status: accepted
- Date: 2026-12-23

## Context

Pictures of webcam directories (ADR 0081) and picture addresses (ADR 0033) are loaded fresh
each time, and their date is the time of that loading. So "Around this time of year" showed
only webcams, "Newest" began with them, and "Show new pictures more often" preferred every
camera of a new directory. The heart and "Hide" were on their pictures too, although the
picture they were meant for is gone at the next loading.

## Decision

- Live pictures (`Source.live`, `Candidate.live`) are in no spotlight except "Webcams"
  (`playlist.in_spotlight`): they have no date, no last showing that means something, no
  rating and no favorites.
- They never count as favorite or new in the shuffle, also with a heart from before.
- The live view and the picture page show no heart and no "Hide" for them; the API and the
  form answer 409 (`not_markable`). Extends ADR 0038 to webcam directories.
- The word filter still applies to webcam directories (by the name of a camera), not to
  picture addresses (ADR 0038).

## Consequences

- With webcams as the only source, the other spotlights have no pictures and do not start.
- A webcam hidden earlier stays in the word filter; Settings › Slideshow › Hide pictures
  removes it.

## Alternatives considered

- **Store no date for live pictures** – they would still come at the end of "Newest" and
  "Around this time of year", and the date of the picture is useful in its info.
