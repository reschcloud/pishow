# 0002 – License under EUPL-1.2

- Status: accepted
- Date: 2026-12-15

## Context

All reschcloud apps use one license so that code can move between them. The license
should be copyleft (changes to the app stay open, also for network use), legally valid in
all EU languages and compatible with common open source licenses.

## Decision

- pishow is licensed under the EUPL-1.2.
- `LICENSE` and `LICENSES/EUPL-1.2.txt` contain the full text. Source files carry SPDX
  headers; `REUSE.toml` covers files without one; CI runs `reuse lint`.
- Shipped third-party code is listed in `THIRD_PARTY_NOTICES.md`; its license texts are
  part of every release artifact.

## Consequences

New dependencies must be compatible with the EUPL-1.2 (permissive licenses, LGPL, MPL and
the licenses in the EUPL appendix are). GPL-only code cannot be vendored.

## Alternatives considered

- **AGPL-3.0** – similar copyleft, but one license text in English only, and the apps would
  differ from the rest of the organization.
- **MIT** – no copyleft.
