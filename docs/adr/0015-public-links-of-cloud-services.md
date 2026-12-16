# 0015 – Cloud services only through public links that need no account

- Status: accepted
- Date: 2026-12-16

## Context

Users want pictures from Google Photos/Drive, iCloud, OneDrive, Amazon Photos, Dropbox.
pishow reads only (ADR 0007, 0013) and should need no account or API key from the user.
The services differ:

- Nextcloud/ownCloud: a public link is a read-only WebDAV share (ADR 0013).
- Dropbox: a public folder link with `dl=1` answers a ZIP of the folder, a file link the
  file itself; documented and stable.
- Google Drive: a folder link can only be listed through the Drive API with an API key
  (rclone's `drive` remote needs OAuth or that key).
- Google Photos: the library API no longer gives access to existing albums for new apps;
  shared albums only through scraping the web page.
- iCloud shared albums, OneDrive and Amazon Photos: only undocumented web interfaces,
  which change without notice.

## Decision

- Supported: Nextcloud/ownCloud share links (ADR 0013) and Dropbox links (`dropbox_link`).
- A Dropbox link is fetched by `python -m pishow.sources.download` instead of rclone,
  inside the same sync job (log, cancel, time limit, size limits, `--max-delete` for the
  mirror mode). Folder links come as ZIP; only pictures are taken out, never paths with
  `..` or hidden parts; unchanged files (size and date in the ZIP) are not written again.
- Other services are not built in as long as they need an account, an API key or an
  undocumented interface. Their pictures can come through a folder that a desktop client
  synchronizes to a Nextcloud, SMB share or the like.

## Consequences

A Dropbox folder is downloaded completely at every sync (no listing without an account),
so the default interval is 6 hours. Dropbox limits ZIP downloads of large folders; the
form says so. Whoever knows the link sees the pictures.

## Alternatives considered

- **rclone remotes with OAuth for Google Drive, OneDrive, Dropbox** – write access unless
  each service offers a read-only scope, a token that expires and a browser flow on a
  device without a browser.
- **Scrapers for Google Photos and iCloud shared albums** – break when the page changes;
  the frame would stop showing pictures without a clear reason.
