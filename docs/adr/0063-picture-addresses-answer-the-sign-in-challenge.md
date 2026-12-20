# 0063 – Picture addresses answer the server's sign-in challenge (Digest or Basic)

- Status: accepted
- Date: 2026-12-20

## Context

A picture address (`image_url`, ADR 0017, 0033) with a user sent HTTP Basic with every
request, unasked. Axis network cameras (and many other cameras) accept only HTTP Digest
for their snapshot address (`/axis-cgi/jpg/image.cgi`, `WWW-Authenticate: Digest …
algorithm=MD5, qop="auth"`); they answer Basic with 401, so the frame could not show
them. Sending Basic unasked also puts the password in clear text on every request over
plain HTTP, which Digest is there to avoid.

## Decision

- With a user, the first request goes without a password. The frame answers the
  server's 401 challenge: Digest (urllib's `HTTPDigestAuthHandler`) first, else Basic.
- When Basic worked, the next requests of that address send it at once, so a Basic
  camera costs no extra round trip. Digest needs the server's fresh nonce, so it always
  costs one extra request.
- A wrong password gets one try only (urllib tries six times): cameras lock users out
  after failed sign-ins. A Digest challenge with `stale=true` is answered again.
- Credentials are registered for the origin of the address only; a redirect to another
  origin gets none (as before, ADR 0033).

## Consequences

- Axis and other Digest cameras work; certificate checks can still be switched off per
  source for self-signed cameras (ADR 0048).
- Digest addresses make two requests per load. A server that answers 401 without a
  `WWW-Authenticate` header no longer works with a password; such servers violate HTTP.

## Alternatives considered

- **Keep Basic unasked and add Digest on a 401** – sends the password in clear text to
  Digest-only cameras on every load.
- **A setting for the sign-in method** – one more field for something the server already
  says in its challenge.
