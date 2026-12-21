# 0064 – The uploads source cannot be deleted

- Status: accepted; re-adding the source at the start superseded by 0080
- Date: 2026-12-20

## Context

The picture source `uploads` holds the pictures uploaded in the web interface or by the
API, the sample pictures of the first start and the photos sent to the Telegram bot
(ADR 0045). It could be deleted like any other source. Its pictures stayed in
`/var/lib/pishow/uploads`, and the next upload added the source again, switched on. A
deleted uploads source therefore did not remove anything, but it hid where uploads go
and made Telegram photos appear "from nowhere" later.

## Decision

- The page of the uploads source has no delete card; `POST
  /settings/sources/uploads/delete` answers 409.
- `Core.save_config` keeps the source in every configuration it writes
  (`uploads.keep_source`): a configuration without it (API `PUT /api/v1/config`, a
  restored backup) gets the old one back with its settings.
- At the start of the server, a configuration without the source (deleted by an older
  version) gets it again, as at the first start (switched on).
- To leave the uploaded pictures out of the slideshow, switch the source off under
  Settings › Slideshow (ADR 0032); single pictures are deleted on its page.

## Consequences

- Uploads, samples and Telegram photos always have a visible home.
- Installations that deleted the source see it again after the update, with the
  pictures still in its folder; the upgrade notes say how to switch it off.

## Alternatives considered

- **Keep it deletable and add it again on the next upload** – the old behavior; the
  source appeared and disappeared without the user doing it.
- **Add it back switched off** – new uploads and Telegram photos would then never show.
