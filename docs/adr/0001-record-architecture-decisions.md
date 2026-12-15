# 0001 – Record architecture decisions as ADRs

- Status: accepted
- Date: 2026-12-15

## Context

Decisions with real alternatives get lost in commit messages and chats. Later changes,
by people or coding agents, then undo them without knowing the reason.

## Decision

- Decisions with real alternatives or a non-obvious reason are recorded as ADRs in
  `docs/adr/NNNN-kebab-title.md`, using `template.md`, and listed in `README.md`.
- Status values: proposed, accepted, superseded by NNNN, deprecated.
- Accepted ADRs are not rewritten. A changed decision gets a new ADR; the old one is marked
  as superseded.
- `AGENTS.md` and the README describe the current state and link to the ADRs.

## Consequences

Every larger change starts with reading the ADRs of the area. Small, obvious decisions do
not need an ADR.
