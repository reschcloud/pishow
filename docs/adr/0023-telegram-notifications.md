# 0023 – Telegram messages to the operator, on state changes only

- Status: accepted
- Date: 2026-12-17

## Context

A frame runs for months without anybody looking at its web interface. When a picture
source fails, the SD card fills up (as on a test frame with 0.1.0) or an update rolls
back, nobody notices until the screen shows the same pictures or nothing. The reschcloud
standard (section 12, 1.7) asks every app that runs unattended for Telegram messages in
a fixed six-line format with the name of the installation in line 2.

## Decision

- `notify.py` sends with the standard library (`urllib`), no new dependency. Nothing is
  sent before an admin switched it on (`notify.telegram`) and set the bot token
  (`credentials.toml`, write-only in the web interface) and a chat ID
  (`notify.chat_ids`).
- Format of the standard: `<b>pishow</b>`, the name of the frame (`system.name`, else
  the host name), empty line, emoji and message, empty line, UTC time. Messages are in
  English.
- What is reported, only when the state changes (problem starts: ❌/⚠️; it ends: ✅):
  a picture source fails or works again (after each sync run, `SyncManager.on_finish`;
  the text of rclone is not sent, it may hold addresses), the SD card has less than
  1 GB or 5 % free, the display process does not answer for 3 minutes, and the result
  of a self-update (once per run, noted in `/var/lib/pishow/notify.json`; results older
  than 2 hours are not sent after a restart).
- A watcher thread checks disk, display and update once a minute; a sender thread sends
  from a queue, so sending never blocks a request or a sync.
- "Send test message" with an empty chat ID field asks Telegram for the chats that
  wrote to the bot (`getUpdates`) and fills them in, so nobody has to look up a number.
- The token is part of the request URL: errors show only the HTTP status or the
  exception type with the token replaced by `***`; it is never logged, rendered or
  returned by the API.

## Consequences

- An operator learns about problems without opening the web interface.
- When enabled, the frame contacts `api.telegram.org` and sends its name there; this is
  the only place where the server sends something that identifies the installation,
  and only after the admin set it up.
- State is kept in memory: after a restart, a problem that still exists is reported
  again once.
- The setup network (no internet) cannot be reported while it is active.

## Alternatives considered

- **E-mail (SMTP)** – needs a mail server, account and password; more setup for users.
- **ntfy / Gotify / webhooks** – not the reschcloud standard; may come later.
- **`httpx` as in the template snippet** – one more pip package for a single POST;
  `urllib` does the same and keeps the installation small (ADR 0006).
