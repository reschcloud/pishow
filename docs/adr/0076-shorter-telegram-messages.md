# 0076 – Telegram messages in three lines

- Status: superseded by 0083
- Date: 2026-12-21

## Context

ADR 0023 adopted the six-line format of the reschcloud standard (section 12): app name,
name of the installation, empty line, message, empty line, UTC time. On a phone the two
empty lines and the time make every message twice as tall as its content, and Telegram
already shows when each message arrived, in the local time of the reader.

## Decision

Messages have three lines: the app name in bold, the name of the frame, the status emoji
with the message (`notify.format_message`). No empty lines, no time stamp. Everything
else of ADR 0023 stays.

## Consequences

- Short messages; the time is the one Telegram shows.
- pishow departs from section 12 of the standard on this point; other reschcloud apps
  keep six lines until the standard changes.

## Alternatives considered

- **Keep the time, drop only the empty lines** – the time is still a copy of what
  Telegram shows, in UTC instead of local time.
