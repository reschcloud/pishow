# 0053 – Live view and the API without a token also over HTTP

- Status: accepted; the level “view” superseded by the switch of 0073
- Date: 2026-12-19

## Context

ADR 0019 moved every page to HTTPS. With the self-signed certificate, every guest who
scans the QR code or types the address of the frame meets a certificate warning first.
Most people only look at the pictures or press previous/next; they never see the
settings. The warning confuses them, and some do not go on. The settings and the API
token still need TLS, because they carry the admin password, source credentials and the
token.

## Decision

- Supersedes ADR 0019 in part; its own-certificate part stays.
- Only the admin pages need HTTPS: `/settings…`, `/login`, `/logout` and `/setup`. Over
  HTTP, GET and HEAD to them answer 308 to HTTPS, other methods answer 403.
- The live view, the picture pages, `/control/…`, `/help`, the static files and
  `/api/v1/…` also answer over HTTP, at the level of `companion.public`.
- Admin rights stay HTTPS only: the session cookie is `Secure`, and the API token over HTTP
  is refused with 403.
- HTTPS answers send `Strict-Transport-Security: max-age=0`, so that browsers forget the
  one-year entry that earlier versions set.
- The QR code on the screen holds `http://<IP address>/` by default. Settings › API shows
  the commands without a token with `http://`.

## Consequences

- Guests open the live view without a warning. Pictures, previous/next and the other
  `companion.public` actions travel unencrypted in the local network; at most they show
  pictures to someone who can already see the screen.
- A device that signed in over HTTPS still sees the live view over HTTP without admin
  buttons; the sign-in link leads to HTTPS.
- Scripts that use the token must keep `https://`.

## Alternatives considered

- **Keep everything on HTTPS (ADR 0019)** – the warning stays for every guest.
- **A setting for HTTP access** – one more switch for a choice that is right for almost
  every household.
