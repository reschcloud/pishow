# UI reviews

Read-only reviews of the running pishow web interface (version 0.3.3 at the time of the
review), done on 2026-12-17 by several reviewers in parallel. Each review used a real
frame with an admin session, desktop and mobile viewports, light and dark themes, and
German and English. No settings were saved and no destructive action was triggered.

The findings are recorded in four reports:

- [Layout and visual consistency](layout-and-visual.md) — overflow, card widths, grids,
  charts, spacing, readability and visual polish.
- [Wording and consistency](wording-and-consistency.md) — labels, help texts, German and
  English terminology, accuracy and rule-based writing.
- [Performance](performance.md) — HTTP compression, live-view payload and refresh cost,
  backend hot paths, SSE polling, image sizes and caching.
- [Accessibility and interaction](accessibility-and-interaction.md) — keyboard focus,
  forms and errors, screen readers, contrast, touch targets, no-JavaScript behavior and
  mobile interaction.

## Cross-cutting priorities

1. **Mobile horizontal overflow and dense rows** — long non-wrapping badges stretch the
   viewport on System and the live view; source rows and usage rows do not adapt to narrow
   screens.
2. **Live view refresh** — every picture change replaces the whole live subtree, which
   loses keyboard focus, re-fetches the entire partial including the recent list, and
   triggers a redundant refresh on the first SSE event.
3. **Wording gaps with real consequences** — the Dropbox deletion option has no help and
   contradicts the help page; the German upload help names a picture source that does not
   exist under that name; help texts still describe the cache as SD-card only.
4. **Performance and robustness** — no HTTP compression; credentials are parsed on every
   access check; destructive actions rely on JavaScript for confirmation; form errors and
   banners are not announced to assistive technology.
5. **Visual consistency** — cards alternate between two widths on the same page, chart
   labels are very small, and several status/danger color tokens miss WCAG AA.

Each report lists its findings with IDs, severity, evidence, and a concrete
recommendation. Findings are observations from the reviewed version, not decisions;
pick and prioritize them separately.

## Maintainer notes

The recommendations were checked against the invariants in `AGENTS.md` and the ADRs.
Where a recommendation would break one of them, a **Maintainer note** follows it in the
report. Read these notes before you implement a finding. In short:

- No Brotli and no AVIF: both need C extensions (ADR 0006). gzip is fine; keep the session
  cookie `SameSite=strict` (P1, P8).
- Credentials may be cached only by file identity, never only in memory: `pishow passwd`
  and the boot-time password reset change the file from outside the server (P3).
- Charts stay script-free SVG with `<title>` per point, without a value table (ADR 0028,
  0079);
  the cache probe write stays (P5). Do not lower `THUMB_PX` globally (P6). Slideshow
  shares must use the same filters as `load_candidates` (P7).
- The SSE payload is part of the documented API; a display-to-server push needs a new ADR
  (ADR 0008, P4). Implemented instead: long polling of the display (ADR 0031).
- Keep the double-press protection and the screen-button lock in the live view (H-1).
  Server-side confirmations only for HTML forms, never for `/api/v1` (M-1).
- Wording: do not call the picture-info duration “Display time” (that is the slideshow
  interval), keep the favorite heart in every order, keep the `LANG` hint available
  somewhere, and keep the server check behind `usb_err_not_confirmed` (F11, F17, F20, F08).

## Implemented (after the review, not yet released)

- Performance: gzip for text answers (P1); credentials parsed again only when the file
  changes, access level computed once per page (P3); one shared status poller for all
  live views, the database lookup only on a change, no reload for the first event (P2, P4);
  System page probes run side by side (P5); progress bar uses `transform` (P10).
- Layout: sentence badges wrap (L1, M-7); source rows and usage rows adapt to phones (L3,
  L5); larger chart labels (L4); file names on two lines with a tooltip (L6); legend wraps
  per entry (L7); schedule fields hide while the schedule is off (L9); commands scroll
  instead of breaking (L10); picture page has a heading and reserved space (L11, L-1).
- Accessibility: focus stays in the live view across refreshes, pressed buttons use
  `aria-disabled` (H-1); field errors and help linked with `aria-describedby`,
  `aria-invalid`, banners with `role="alert"`/`"status"` (M-2); language changes by arrow
  key no longer reload the page (M-3); API token shows on keyboard focus, also without
  JavaScript (M-4); contrast tokens `--accent-text`, `--danger` and darker light status
  text, placeholder colour (M-5, L8); 44 px disclosure rows, styled file fields (M-6);
  theme follows the system without JavaScript (L-2); progress value is the time left
  (L-3); screen button without the contradicting `aria-pressed` (L-4); slideshow mix
  controls name their source (L-5); scroll padding below the sticky bar (L-6); contextual
  names for Wi-Fi buttons and meters (L-7); empty selections are reported (L-8); toast
  stays in the page and above the phone controls (N-2).
- Wording: F01–F06, F08 (except the `LANG` hint), F09–F16, F17 (wording only), F18, F19,
  plural and noun fixes (F13).

Not done on purpose: server-side confirmations without JavaScript (M-1, needs its own
design), smaller grid thumbnails (P6: `/small` is too small for 2× screens), SQL counts for
the slideshow shares (P7, see the note), HTML validators (P9), new-tab hints (N-1).
