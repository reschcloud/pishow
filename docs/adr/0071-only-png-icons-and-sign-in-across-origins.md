# 0071 – Only PNG icons, and the sign-in across origins

- Status: accepted
- Date: 2026-12-20
- Refines: 0066

## Context

On an iPhone, the web app added from the live view had a blank home screen icon. The
manifest of ADR 0066 lists the SVG favicon beside the PNG icons; iOS cannot draw SVG.

The same app leaves itself when someone signs in: it lives on the HTTP address, and the
sign-in redirects to the HTTPS port (ADR 0053). For iOS that is another origin. It opens
the page in a browser view with cookies of its own, and the app does not get the session.
Keeping the app on one origin would need HTTPS with a certificate the phone trusts:
either an uploaded certificate, or the frame's own certificate as a small authority that
people install and trust on the phone. The second is a larger change with its own risks.

## Decision

- The manifest lists only PNG icons. `apple-touch-icon` names its size (180 × 180).
- No change to the sign-in. The help says that the sign-in stays in the app only when
  the page was added from its HTTPS address with a trusted certificate; else the
  settings open in the browser.

## Consequences

- Browsers that could use the SVG take the 512 px PNG; no visible difference.
- With the frame's own certificate, the installed app stays a live view and remote
  control; the settings are a browser page. A certificate authority to install on phones
  stays open as a later option.
