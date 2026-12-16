# 0014 – Settings only over HTTPS with a self-signed certificate

- Status: superseded by 0019
- Date: 2026-12-16

## Context

The settings hold the admin password, the API token and the credentials of the sources.
Over plain HTTP everyone in the same network (or in an open guest WLAN) can read them.
A frame in a home network has no public name, so no certificate authority signs a
certificate for it. The companion view (current picture, previous/next) must stay easy to
open: the QR code on the screen and the address typed by hand use `http://`.

## Decision

- pishow-server listens twice: HTTP (`PISHOW_PORT`, 80) and HTTPS (`PISHOW_HTTPS_PORT`,
  443, or 8443 when 443 is taken at install; 0 switches HTTPS off).
- At start the server creates or renews a self-signed certificate with the `openssl`
  command (EC P-256, valid 10 years, renewed 30 days before the end) in
  `/var/lib/pishow/tls`; its names are the host name, `<host>.local`, `localhost`, the
  current addresses and the setup network's `10.42.0.1`.
- When HTTPS runs, admin rights count only over HTTPS: the session cookie is `Secure`,
  `/settings`, `/login`, `/logout` and `/setup` redirect GET to HTTPS (other methods get
  403), and the API token over HTTP is refused with 403.
- The companion view and the API at the level of `companion.public` stay on HTTP.
- Settings › System shows the SHA-256 fingerprint so that the browser warning can be
  checked once.
- Without `openssl` the server runs HTTP only, as before.

## Consequences

Browsers warn once per device about the certificate. Scripts need `curl -k` (or
`--cacert`). A changed host name gives a certificate with old names until it is renewed;
the browser warns again. Python's `ssl` module needs files, so the key lies on disk
(mode 0600, pishow user).

## Alternatives considered

- **Let's Encrypt** – needs a public name and DNS or a port open to the internet.
- **HTTPS for everything** – the QR code and typed addresses would always meet the
  warning, also for guests who only look at the pictures.
- **Generate the certificate with the `cryptography` package** – a Rust extension; not
  allowed on the Pi (ADR 0006).
- **A local certificate authority to install on every device** – more secure against a
  man in the middle at the first visit, but too much for a photo frame.
