# 0051 – Activity log in Settings › Logs

- Status: accepted; the page superseded by a card of Settings › System in 0073
- Date: 2026-12-19

## Context

The recent list only shows pictures. Connection errors of picture sources, updates,
sign-ins, mode changes and system events were only visible in logs on the Pi or in the
source pages, so the operator could not see them together in the web interface.

## Decision

- A new table `events` stores an ISO time, kind, level and JSON data for each event.
  Events are kept for 30 days and pruned when new events are written.
- The server records source sync failures and recoveries, update starts and results,
  sign-ins, failed/locked sign-ins and sign-outs, ad-hoc mode starts and ends, slideshow
  order changes, disk/display warnings, and password/token/backup changes. The display
  records ad-hoc mode events. Events never contain passwords, tokens or API credentials.
- Settings › Logs (admin only) shows the events of the last 30 days, newest first, with
  localized text, level icon and local time.
- A failed log write never breaks the action that caused it.

## Consequences

The database gets a small bounded table. The text is translated when the page is shown,
so changing the interface language also changes existing entries. Technical details of a
failed source sync are shown only on the admin page.

## Alternatives considered

- **Read journald or log files** – needs root access, is not localized and is not
  available in the same way on all installations.
- **Show all events in the recent list** – mixes pictures and diagnostics and has no
  30-day window.
