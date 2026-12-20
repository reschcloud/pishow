# 0070 – A service worker that removes itself

- Status: accepted
- Date: 2026-12-20
- Refines: 0068

## Context

ADR 0068 removes the service worker from `app.js` where the certificate is not trusted.
That never ran on the iPhones that needed it: the worker of 0.20.0 answered every page
with its cached offline page, because its own requests to the frame failed, so no page
of the new version loaded. The new worker of 0.20.1 could not take over either: its
installation loads files through the same failing requests.

## Decision

- The browser fetches `/sw.js` itself, not through the old worker, at every page it
  opens. Where the certificate is not trusted (`common.service_worker` is false), the
  server answers it with `static/sw-off.js`: a worker that loads nothing, takes over at
  once, deletes the caches, unregisters itself and reloads the open pages. It has no
  fetch handler, so all requests go to the frame directly.
- `app.js` also deletes the caches `pishow-*` where it removes registrations.

## Consequences

- A phone with the old worker is free of it after the next page it opens (the browser
  checks the worker there), without action from the user, as long as the browser can
  fetch `/sw.js`. Otherwise deleting the website data remains the way.
- A frame that later gets an uploaded certificate serves the normal worker again.

## Alternatives considered

- **`Clear-Site-Data` header** – it must arrive with a response that the browser gets
  past the worker; Safari supports it only in part.
- **Ask the user to delete the website data** – stays the fallback in the release notes.
