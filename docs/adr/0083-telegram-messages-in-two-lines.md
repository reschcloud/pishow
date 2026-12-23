# 0083 – Telegram messages in two lines

- Status: accepted
- Date: 2026-12-23

## Context

ADR 0076 cut the messages to three lines, against section 12 of the reschcloud standard
(six lines then). The name of the frame still took a line of its own, and pishow differed
from the other apps.

## Decision

Messages have two lines: the app name in bold, a middle dot and the name of the frame (not
bold); then the status emoji with the message (`notify.format_message`). No empty lines, no
time stamp. Standard 1.8 has the same format. Supersedes ADR 0076.

## Consequences

- The notification preview of a phone shows app, frame and message at once.
- pishow follows section 12 of the standard again. Standard 1.8 also took over the states
  as icon and word of ADR 0078, so that is no longer a departure either.

## Alternatives considered

- **Name in bold too** – the app and the frame would run together.
