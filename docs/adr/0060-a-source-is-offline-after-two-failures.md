# 0060 – A source counts as offline only after two failed loads in a row

- Status: accepted
- Date: 2026-12-19

## Context

Since ADR 0058 a source counts as offline when a load sends no data for 45 s. One such
load was enough: the source was then marked offline for 5 minutes, and the live view
said "1 picture source cannot be reached" without a name. Loads ahead of time (the
warmer thread) also counted. On a frame with an unstable network a single short outage
took a working source out of the slideshow, and the operator could not see which
source it was or why.

## Decision

- The display keeps the state of each source in `SourceHealth`. A source counts as
  offline only after the second failed load in a row within 10 minutes; then only its
  cached pictures come for 5 minutes. The first failure skips only that picture.
- Every successful load from the network (shown or ahead of time) ends the offline
  state of its source at once and resets the count.
- Every such failure is logged as a warning with the source, the picture and the error.
- The status carries `offline_details` (`id`, `error`, `since`). The live view names each
  source that cannot be reached, with the time of the first failure and the error.

## Consequences

- A single outage no longer empties the slideshow of a remote source; a source that is
  really gone still drops out after the second try.
- The live view shows which source fails and why, so the operator can act.

## Alternatives considered

- **Shorter offline time after one failure** – still wrong for one lost connection, and
  still no reason shown.
- **Ask the source (a listing) before marking it offline** – one more slow request on the
  thread that prepares the next picture.
