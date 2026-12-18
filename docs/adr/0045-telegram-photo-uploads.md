# 0045 – Photos sent to the Telegram bot become uploads

- Status: accepted
- Date: 2026-12-18

## Context

The frame already has a Telegram bot token and chat IDs for notifications. Users want to
send photos from their phone without opening the web interface.

## Decision

- `notify.Uploads` polls `getUpdates` while `notify.telegram` is on and a token and chat IDs
  are set. It processes only messages from configured chat IDs (or matching `@username`)
  with a photo, downloads the largest size through `getFile` and stores it with
  `uploads.store`, then adds/indexes the `uploads` source.
- The Telegram update offset is kept in `<data>/telegram.json` so photos are not imported
  again after a restart. Tokens never appear in logs or errors; rejected chats are
  ignored.

## Consequences

Photos sent to the bot land in Uploaded pictures like web uploads. The uploader runs in
a server thread and stops with the server. Telegram messages are still sent only when
Telegram notifications are switched on.

## Alternatives considered

- **Webhook server** – needs a public HTTPS endpoint or reverse proxy; polling works in
  the home network.
- **Always poll even with notifications off** – would contact Telegram without the user
  enabling Telegram.
