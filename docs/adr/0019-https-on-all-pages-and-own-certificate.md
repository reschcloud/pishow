# 0019 – HTTPS on all pages, with an optional own certificate

- Status: accepted, superseded in part by 0053 (which pages need HTTPS, QR code)
- Date: 2026-12-16

## Context

ADR 0014 keeps the live view (formerly companion view) and its API level on HTTP so that
the QR code opens without a certificate warning. Users asked for HTTPS on all pages. The
self-signed certificate makes browsers warn one time per device; users with their own
certificate authority or a public name want no warning at all.

## Decision

- Supersedes ADR 0014.
- When the server has HTTPS, every HTTP GET/HEAD answers 308 to the same path on HTTPS;
  other HTTP methods answer 403. Only `/healthz` stays on HTTP. HTTPS answers carry
  `Strict-Transport-Security`.
- The QR code and the addresses on the screen use HTTPS.
- Settings › System accepts an own certificate (PEM, with chain) and private key without
  a password. The server checks that both load together and that the certificate is not
  expired, stores them in `/var/lib/pishow/tls` (key mode 0600) with the marker
  `tls/custom`, and reloads the HTTPS listener without a restart. A reset deletes them;
  the self-signed certificate is made again.
- Without `openssl` the server runs HTTP only, as before.

## Consequences

- Scripts must use `https://` (and `curl -k` with the self-signed certificate).
- The first visit on a device shows a certificate warning unless an own certificate is
  installed.

## Alternatives considered

- **Keep the live view on HTTP (ADR 0014)** – rejected by the users; mixed schemes
  confuse.
- **ACME / Let's Encrypt on the frame** – needs a public name and an open port or DNS API
  credentials on the frame.
