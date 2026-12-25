# 0091 – The live view lists the last 10 pictures

- Status: accepted
- Date: 2026-12-25

## Context

ADR 0073 fixed the list "last shown" of the live view at 24 pictures. In use that is a long
page, and each entry asks the frame for a preview.

## Decision

`config.RECENT_COUNT` is 10. It stays a fixed value, not a setting. Amends ADR 0073.

## Consequences

Older pictures are no longer in the list; "Previous" still goes back further.

## Alternatives considered

- **A setting again** – ADR 0073 removed it, because hardly anybody changes it.
