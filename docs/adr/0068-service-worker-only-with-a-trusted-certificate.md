# 0068 – The service worker only with a trusted certificate

- Status: accepted
- Date: 2026-12-20
- Refines: 0066

## Context

ADR 0066 registers the web app's service worker in every secure context. On an iPhone
that accepted the frame's self-signed certificate after a warning, Safari registered the
worker, but the worker's own requests to the frame failed. Every page then showed the
offline page ("… cannot be reached"), also the sign-in, although the frame was there.

## Decision

- The server tells the page whether a worker is allowed (`data-sw` on `<html>`,
  `common.service_worker`): over HTTPS only with an uploaded certificate
  (`tls.is_custom`, ADR 0019); over HTTP always (browsers allow it only on localhost).
- `app.js` registers the worker only then. Otherwise it removes every registration of
  the frame, so that a worker of 0.20.0 does not stay.
- The offline page also loads `app.js`: a phone that is stuck on the cached offline page
  of an old worker loses the worker there, and "Try again" opens the frame.

## Consequences

- With the self-signed certificate there is no offline page; the browser shows its own
  error when the frame cannot be reached. "Add to home screen" still works.
- A phone with the old worker loses it at the first page of the new version that
  loads. If the old worker cannot update itself either (its requests fail), its
  website data must be deleted once in the phone's settings (release notes 0.20.1).

## Alternatives considered

- **Show the offline page only when the browser is offline (`navigator.onLine`)** – the
  failing requests would still break every page with the self-signed certificate.
- **Remove the service worker completely** – Chrome on Android would not install the
  app with an uploaded certificate.
