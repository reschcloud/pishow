# 0013 – Nextcloud folders through a read-only share link

- Status: accepted
- Date: 2026-12-16

## Context

pishow only reads from its sources, but a Nextcloud source with an account (app
password) can write: whoever takes the credentials from the Pi can change or delete the
pictures. Nextcloud app passwords cannot be limited to reading. Users want to connect
their Nextcloud so that writing is impossible, with as little to fill in as possible.

## Decision

- A source type `nextcloud_share` takes a public share link
  (`https://<server>[/<path>]/[index.php/]s/<token>`) and an optional link password.
- pishow turns it into an rclone WebDAV remote: URL `<server>/public.php/webdav/`,
  vendor `other`, user = token, password = link password. Nextcloud then allows only what
  the link allows; with the permission "Read only" nothing can be written.
- The form explains how to create a read-only link; the WebDAV form points to this type.
- The link and its password are stored like other credentials (`config.toml`,
  `credentials.toml` mode 0600).

## Consequences

The share link is a secret: whoever has it sees the pictures. Deleting the link in
Nextcloud stops the access. If Nextcloud removes `public.php/webdav`, the type needs the
newer `public.php/dav/files/<token>/` address.

## Alternatives considered

- **Only document the share link for the WebDAV form** – four fields to fill in by hand
  from one link; easy to get wrong.
- **A separate Nextcloud user with a read-only share** – works and stays possible with the
  WebDAV type, but needs an admin and a second account.
