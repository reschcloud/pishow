# 0066 – The web interface is an installable web app (PWA)

- Status: accepted
- Date: 2026-12-20

## Context

People open the live view on their phone many times a day. A browser tab gets lost
among others and shows the address bar; an icon on the home screen that opens the frame
like an app is easier. Browsers install a site as an app when it has a web manifest with
icons in PNG, and (Chrome, Edge) a service worker in a secure context. iOS adds any page
to the home screen and reads its own tags. pishow had only a minimal static manifest
with the SVG favicon and the dark background as `theme_color`, against DESIGN.md
(the manifest's `theme_color` is the accent).

## Decision

- `/manifest.webmanifest` (`server/pwa.py`): `id` and `scope` `/`, `display` standalone,
  name "pishow · <frame name>" and the frame name as short name (several frames on one
  phone stay apart), language of the settings, `theme_color` the accent `#004225`,
  PNG icons 192 and 512 px, a maskable 512 px icon and the SVG favicon.
- The PNG icons and the Apple touch icon are drawn by `tools/app_icons.py` from the
  favicon's geometry with Pillow (no SVG renderer) and shipped in `static/icons`.
- `/sw.js`: a service worker at the root (scope `/`) with the version in its cache name.
  It keeps only the versioned static files and the offline page. Navigations always go
  to the frame; when it cannot be reached, the offline page (`/offline`, no sign-in
  state) shows. Pictures, the API and the event stream are never kept: nothing private
  lands in the browser's storage, and a page never shows an old state.
- `app.js` registers the worker only in a secure context; failures are ignored.
- Manifest, worker and offline page answer without sign-in and over HTTP, like the
  static files; they hold nothing but the frame's name.

## Consequences

- Chrome and Edge install the app only with HTTPS and a certificate they trust (an
  uploaded certificate, ADR 0019) or on localhost; with the self-signed certificate or
  over plain HTTP there is no service worker, and "Add to home screen" makes a plain
  shortcut. iOS adds the app to the home screen in every case.
- The app works only while the frame can be reached; offline it explains why.

## Alternatives considered

- **Cache pages and pictures for offline use** – shows old states and keeps private
  pictures and admin pages in the phone's storage.
- **No service worker, only the manifest** – Chrome on Android would not offer
  installation, and the installed app would show the browser's error page offline.
