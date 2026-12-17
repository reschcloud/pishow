# Accessibility, Mobile Interaction and UX Robustness Review

- Date: 2026-12-17
- Scope: pishow 0.3.3 web interface, pages `/`, `/settings`, `/settings/slideshow`,
  `/settings/overlay`, `/settings/display`, `/settings/sources`, an existing remote picture
  source detail form, `/settings/wifi`, `/settings/system`, `/settings/uploads`,
  `/settings/hidden`, `/help`, `/login`, and a picture detail page. Desktop 1280 × 900 and
  mobile 390 × 844 (plus 360 px wide German UI), dark and light themes, English and German,
  with and without JavaScript.
- Method: read-only inspection of the live frame (signed in; no settings saved, no changes
  submitted, no sync/test/restart/update/logout or destructive action triggered), with
  Chromium/Playwright for DOM and accessibility markup, computed colours and contrast,
  target sizes, keyboard focus order/visibility, anchor positions and natural live-view
  refresh. Templates, CSS and JavaScript were also reviewed directly. Repeatable checks
  (mobile layout, no-JS, keyboard controls, live refresh) were reproduced against an
  isolated local instance of the same version and re-checked on the live frame where
  possible. No credentials, frame name, picture titles or screenshots are included here.

## Summary

| ID | Severity | Area | Finding | Status |
|---|---|---|---|---|
| H-1 | High | Live view / keyboard | Automatic live-view refresh removes the whole `#live` subtree and drops keyboard focus to `<body>` | Confirmed |
| M-1 | Medium | Robustness / safety | Destructive confirmations depend entirely on JavaScript; without JS they submit immediately | Confirmed |
| M-2 | Medium | Forms / screen readers | Field errors and success/error banners are not associated with fields or announced; no `aria-invalid`/`aria-describedby` anywhere | Confirmed |
| M-3 | Medium | Keyboard | Language radio group auto-submits on change, so arrow-key selection reloads the page and loses focus | Confirmed |
| M-4 | Medium | Keyboard / API token | API token reveal is a clickable `<code>` element, unreachable by keyboard and blurred forever without JS | Confirmed |
| M-5 | Medium | Colour contrast | Several badge, banner, placeholder and danger-button combinations fail or marginally fail WCAG AA in dark and light themes | Confirmed |
| M-6 | Medium | Touch targets | Disclosure summaries (19.6–21.8 px high), file inputs (24 px), brand/version links and some links/buttons are below 24/44 px targets | Confirmed |
| M-7 | Medium | Mobile layout | Long `white-space: nowrap` badges expand the mobile layout viewport (417 px on the live System page at 390 px; 432–722 px in local error states) | Confirmed |
| L-1 | Low | Headings | Home/live view has no `<h1>`; picture detail page has no heading at all | Confirmed |
| L-2 | Low | No-JS / theme | Without JavaScript the page is always dark even when the OS prefers light, and the theme control is hidden without explanation | Confirmed |
| L-3 | Low | Live view / ARIA | Progress bar labelled "Time until the next picture" counts elapsed time upward (15/15 when 0 s remain) | Confirmed |
| L-4 | Low | Live view / ARIA | Screen power button combines changing action label with `aria-pressed`; switching countdown is not announced | Confirmed |
| L-5 | Low | Slideshow mix | Per-source weight/every-N controls do not name their source; range values lack `aria-valuetext`; group label is a plain `<span>` | Confirmed |
| L-6 | Low | Navigation | Sticky header covers anchor targets (`#update`, `#cache`, `#perf`, help topics) because scroll padding/margins do not match header height | Confirmed |
| L-7 | Low | Screen readers | Repeated generic names (`Save` ×5, `Remove`, `Try earlier`), unlabelled meters and unlabelled name form | Confirmed |
| L-8 | Low | Bulk actions | `Show again` and `Delete selected pictures` stay enabled with nothing selected and give no feedback | Confirmed |
| N-1 | Nit | Links | Links opening a new tab are not indicated; picture preview link is announced as a filename and opens the original | Confirmed |
| N-2 | Nit | Feedback | Toast is hidden before text is inserted and auto-dismisses errors after 5 s; fixed toast can overlap bottom sticky controls on mobile | Suggestion / probable |

## Detailed findings

### H-1 — Live view steals keyboard focus on every automatic refresh

- **Page/element:** `/` — `#live` region containing `.now` (picture link, controls, marks)
  and `.recent` list; `build` in `src/pishow/server/static/app.js` (`refresh()`), and
  `button.disabled = true` in the submit handler.
- **Observation/evidence:** `home.html` wraps `_live.html` (including both the current
  picture block and the Recently shown list) in `#live`. On each `status` event, `app.js`
  fetches `/?part=live` and calls `live.replaceChildren(next.content)` (line 124). On the
  live frame, focusing a recent-picture link and waiting for the frame's own next picture
  change moved focus from the link to `document.body` and removed the old node. The same
  happens with focus on the picture link, favourite/hide button, or live controls. Pressing
  a data-fetch control also sets `button.disabled = true`, which drops focus from the
  focused button before the refresh.
- **Impact:** Keyboard and switch users cannot reliably reach or keep focus on the live
  controls, the picture link, favourite/hide buttons or the recent list: focus is reset
  every 15–30 s (the slideshow interval) and after every control press. Screen-reader
  users exploring the live section can also have their virtual cursor reset.
- **Recommendation:** Preserve focus across refreshes (remember a stable identifier such
  as `href`/form action/button name before replacement and restore it afterwards), or
  replace only the actually changed parts (picture/title/metadata) instead of the whole
  region; pause replacement while focus is inside `#live`. Do not disable the focused
  control without managing focus. Announce picture changes through a dedicated polite live
  region instead of a DOM swap. **Confirmed.**

> **Maintainer note:** `button.disabled = true` blocks a second press while a command
> runs (two "next" presses, two power toggles); the screen button is also locked on
> purpose while the screen switches. Keep that protection: use `aria-disabled` plus an
> ignore flag, or restore focus after the update, instead of removing the lock. Do not
> stop the refresh while focus is in `#live` for longer than the interaction: the live
> view must not show an old picture as the current one.

### M-1 — Destructive actions lose their confirmation without JavaScript

- **Page/element:** `/settings/system` (Restart, Shut down, Empty the cache, Create a new
  token, Reset certificate, formatting a USB drive), source detail (Remove, Empty the
  cache), `/settings/uploads` (Delete selected pictures), picture page (Delete for
  uploads), `/settings/wifi` (Remove saved network, Save and connect now), self-update.
- **Observation/evidence:** All confirmations are implemented only in `app.js` through a
  `submit` listener reading `data-confirm`/`data-confirm-button` and calling
  `window.confirm`. With JavaScript disabled, a `data-confirm` context had three such
  attributes in the DOM but received no confirmation dialog; the POST forms submit
  directly. The page claims progressive enhancement ("every page works without
  JavaScript; this adds ... confirmations"), and the UI has no server-side confirmation
  step or confirmation token. In the same no-JS context the API token stays blurred and
  cannot be revealed, and theme selection is hidden.
- **Impact:** If JavaScript is disabled, fails to load, or is blocked, clicking Remove,
  Shut down, Delete selected pictures, etc. executes immediately with no warning. The
  shutdown/reboot and source-deletion action messages are in the confirmation text only;
  the pages themselves have little visible warning near the buttons.
- **Recommendation:** Put a server-side confirmation step (or a signed/one-time confirm
  field checked by the POST handler) behind destructive actions, independent of JS, and
  keep the inline warning near the danger button. The no-JS path should still require an
  explicit second step for irreversible actions. **Confirmed.**

> **Maintainer note:** only for the HTML forms. The `/api/v1` commands (shutdown,
> restart, display off …) are used by scripts with `Authorization: Bearer`; a confirmation
> step there would break them (see `docs/api.md`). A server-side step must
> also keep the same-origin check of `Guard`.

### M-2 — Form errors and status banners are visual only

- **Page/element:** Settings forms (`section.html`, `_macros.html`), source detail and new
  source form (`source.html`), login (`login.html`), setup, system message banners, uploads
  reject banner.
- **Observation/evidence:** `aria-invalid` count and `aria-describedby` count were 0 on the
  audited pages. `_macros.html` renders `<p class="error">` without an `id`, does not set
  `aria-invalid` on the input/inline error relationship, and server-side help paragraphs
  are not linked. `error_summary()` only prints the generic sentence "Check the marked
  fields." in a plain `<p class="banner err">`; it is not `role="alert"`, is not focused,
  and does not list or link to fields. Success/error/status banners (`saved`,
  `test_failed`, login failure, Wi-Fi result, upload rejection) are plain `<p>`/`<div>`
  elements without `role="status"` or `role="alert"`, and after a normal POST reload focus
  returns to the document/body. Login failure returns a 401 page with the error banner.
- **Impact:** Screen-reader users may not hear that a save failed or why, cannot jump from
  the summary to the invalid field, and do not get the field's error or help text when
  moving between controls. Sighted keyboard users also lose their place after an error
  reload.
- **Recommendation:** On validation errors, render a focusable error summary (with links
  to each field) and move focus to it; set `aria-invalid="true"` and
  `aria-describedby` pointing to error and help text on every invalid field. Give field
  errors stable IDs, add `role="alert"` or focus handling for server-rendered result
  banners, and announce success banners via `role="status"`. **Confirmed.**

### M-3 — Language selector submits immediately during keyboard navigation

- **Page/element:** `/settings` — Appearance › Language segmented radio group
  (`form[action="/language"]`, `data-autosubmit` on each radio; `app.js` change handler
  calls `el.form.submit()`).
- **Observation/evidence:** With focus on the checked "Automatic" radio, pressing
  `ArrowRight` changed the selection to "Deutsch", immediately submitted the form, caused
  one navigation, and left `document.activeElement` on `BODY`; focus was no longer inside
  the group. Reaching "English" with arrow keys therefore requires another trip through
  the page after each intermediate option.
- **Impact:** Keyboard and screen-reader users cannot move between the three language
  options without reloading; each arrow press resets focus and position. This is also
  inconsistent with the theme control, which applies instantly without reloading.
- **Recommendation:** Use an explicit Apply/Save button (the existing `<noscript>` button
  could be shown always) or submit only on Enter/click and a deliberate activation, not on
  every `change` of a radio group. Alternatively make language a select that submits only
  after an explicit action. **Confirmed.**

### M-4 — API token cannot be revealed by keyboard (and never without JS)

- **Page/element:** `/settings/system` — "For experts" › API token:
  `<code class="token" data-secret>` with CSS `filter: blur(5px); cursor: pointer` and a
  click listener in `app.js` adding `.shown`.
- **Observation/evidence:** The element is a `<code>` with `tabIndex` -1, no `role`, no
  `aria-label`, and `focused` stayed false after calling `focus()`. Its 43-character text is
  in the DOM and accessible tree even while visually blurred. With JavaScript disabled the
  blur is still `blur(5px)` and the element has `tabIndex` -1, so there is no way to reveal
  it at all.
- **Impact:** Keyboard-only sighted users cannot reveal or copy the API token; screen
  readers read the token even though it is visually hidden (contrary to the intended
  secrecy model). No-JS users cannot use the token at all.
- **Recommendation:** Use a real `<button>` with a visible label (for example "Show token")
  and `aria-expanded`/`aria-controls`, plus a Hide action; keep the token text hidden from
  assistive technology while masked if that is the intent. Provide a non-JS fallback
  (token visible in a `<details>` or served in a copyable field). **Confirmed.**

> **Maintainer note:** if the token is hidden from assistive technology while masked,
> the "Show token" button must reveal it to them too; otherwise screen-reader users lose
> access to the token entirely. Any `<details>` fallback must stay closed by default.

### M-5 — Contrast failures in dark and light themes

- **Page/element:** tokens in `app.css`, badges and banners across pages, placeholders in
  source/system forms, danger buttons, overlay placeholder chips.
- **Observation/evidence:** Measured computed colours (contrast ratio, requirement 4.5:1
  for 15 px normal text; all font sizes 13.95–15 px, weight 400–600):
  - Dark: `.badge.accent` (Syncing) is **3.99:1** on a card surface and **4.46:1** on the
    page background (`--accent` on `--accent-soft`). `.banner.info a` (link in the chosen
    slideshow-sources banner on `/settings/sources`) measured **4.46:1** on the page
    background; inside a card it is about **3.99:1**.
  - Light: `.banner.err` is **3.86:1** on the page background and **4.44:1** on a card
    surface; `.badge.err` measured **4.44:1** live (sync "interrupted"/"timeout" badges).
    `.banner.ok` is **4.14:1** on the page background and `.banner.warn` **4.13:1** on the
    page background (both 4.72:1 on cards).
  - Placeholder hints: native placeholder colour `rgb(117, 117, 117)` gives **3.24:1** in
    dark and **4.04:1** in light on input backgrounds (`--surface-2`). This affects the
    important "unchanged" password hint on source/system forms and the example frame name.
  - `.danger` buttons (Remove, Shut down, Delete selected pictures, Erase and set up):
    white on `#e82127` is **4.49:1** in both themes (just below 4.5:1).
  - Borderline: `.chip code` on overlay placeholder chips in dark is **4.50:1**
    (4.498:1 computed).
- **Impact:** Low-vision users may not read status badges, success/error feedback, stored
  password hints or destructive action labels reliably, especially in light theme error
  banners and dark theme syncing badges.
- **Recommendation:** Adjust the status/banner text or soft-background tokens so every
  state reaches at least 4.5:1 on both `--bg` and `--surface` (for example darken light
  `--err-text`/`--ok-text`/`--warn-text` or lower the soft background alpha; in dark use a
  lighter text or darker soft background for `badge.accent`/`banner.info a`). Set an
  explicit placeholder colour token with 4.5:1 contrast. Darken the danger red slightly
  or use a bolder/larger text style. **Confirmed.**

### M-6 — Touch targets below 24 px / 44 px

- **Page/element:** System and source detail disclosure summaries, upload and certificate
  file inputs, top-bar brand link, footer version link, system time-range links, Wi-Fi scan
  button, edge number inputs.
- **Observation/evidence:** Measured at desktop and 390 px mobile:
  - `summary` controls: chart "Values as a table" **19.6 px high** (five charts on
    `/settings/system`), "Update log", "Set up a bot", source "Create the share link ..."
    and "Log of the last sync" **21.8 px high** (width 102–326 px; full-width rows but only
    a thin clickable strip).
  - File inputs `#files` (sources upload), `#cert` and `#key` (system certificate) are
    **24 px high** on mobile (23 px on desktop) because file inputs are not styled by the
    44 px input rules.
  - `a.brand` and footer `a.version` are **21.8 px high**; system range links "24 hours" /
    "30 days" are **36 px high**; Wi-Fi scan icon button measured **40.8 × 44 px** (flex
    shrink below 44).
  - Edge number inputs shrink to **24 × 44 px** on mobile (the +/- buttons are 44 px and
    help).
  - Positive: live-view controls are 48 × 48 px, nav items and main buttons are 44 px.
- **Impact:** On phones, small disclosure rows and file inputs are hard to tap accurately;
  the brand/version links and range links are below recommended touch size. Disclosure
  summaries are the only way to open chart data tables and sync logs.
- **Recommendation:** Give all `<summary>` elements a minimum 44 px height and padding
  (including `.chart-table summary`, `.howto summary`, `details > summary`). Style file
  inputs with a 44 px control wrapper/button. Add vertical padding to brand/version links
  and set `flex: none`/`min-width: 44px` on `.icon-only` inside `.with-button`. Keep the
  live controls at 48 px. **Confirmed.**

### M-7 — Long status badges cause horizontal overflow on mobile

- **Page/element:** `/settings/system` cache field warning badge; `/` display-down error
  badge; general `.badge { white-space: nowrap; }` in `app.css`; `.now` grid `1fr` on mobile.
- **Observation/evidence:** On the live frame at 390 px viewport, `/settings/system` had
  `window.innerWidth = 417` and `document.documentElement.scrollWidth = 417` while the
  visual viewport stayed 390 px. The widest element was the warning badge "Drive not
  connected. The frame uses the SD card." (379 px wide, nowrap) inside the Cache field;
  the containing card expanded to 384 px. In the local copy, the built-in display-down
  badge "The slideshow does not respond. Restart the frame." (395 px nowrap) expanded the
  home layout viewport to 432 px (455 px in German); a long update warning on System
  expanded it to 722 px. Cause: `white-space: nowrap` on `.badge` combined with grid/flex
  tracks whose minimum size is `auto` (mobile `.now { grid-template-columns: 1fr; }`,
  cards/fields), and no `min-width: 0`/wrapping limit.
- **Impact:** On a phone the page becomes horizontally scrollable or is scaled/zoomed out
  in error and warning states, cutting off content and making controls harder to use. It
  affects exactly the states where the user needs clear status information.
- **Recommendation:** Let badges wrap (`white-space: normal; max-width: 100%`) or allow
  wrapping only for long badges, use `minmax(0, 1fr)` for single-column mobile grids, and
  add `min-width: 0` to `.now-side`, `.field`, `.meta dd` and cards. Test with the
  display-down text, cache-drive warning and a 32-character Wi-Fi SSID at 320–390 px.
  **Confirmed.**

### L-1 — Missing `<h1>` on home and picture detail pages

- **Page/element:** `/` (`_live.html`) and `/image/<id>` (`image.html`).
- **Observation/evidence:** `/` headings start at `H2` (picture title and "Recently
  shown"); there is no `H1`. The picture detail page has no headings at all: `main` begins
  with `<section class="card detail">`, an image link, a metadata `<dl>` and action
  buttons.
- **Impact:** Screen-reader users navigating by headings cannot identify the page or jump
  to its main heading; the outline starts at the wrong level on home.
- **Recommendation:** Add an `H1` (visually styled like the current text or visually
  hidden) such as "Live view" on home with the picture title as `H2`, and make the picture
  title an `H1` on the detail page. **Confirmed.**

### L-2 — No-JS: forced dark theme and hidden theme setting

- **Page/element:** `base.html` (`<html data-theme="dark">`), `theme.js`, `/settings`
  Appearance › Theme fieldset with `hidden`.
- **Observation/evidence:** With JavaScript disabled and the OS/media query set to light,
  `data-theme` stayed `dark`, body background was `rgb(17, 18, 20)`, and
  `[data-theme-select]` was hidden (`themeSelectVisible = false`), with no `<noscript>`
  explanation. In the same mode `data-show-when` fields stay visible (by design), the
  display edge +/- buttons stay `hidden` (number fields remain usable), language shows its
  `<noscript>` Save button (good), and `time[data-local]` shows raw UTC strings.
- **Impact:** Users with JS disabled get a dark interface regardless of preference and
  cannot switch themes; raw UTC timestamps are harder to read.
- **Recommendation:** Default to `prefers-color-scheme` in CSS (for example make light
  the media-query default or avoid hard-coding `data-theme="dark"`), and add a `<noscript>`
  note that the theme choice needs JavaScript. Format or label UTC times when JS is off.
  **Confirmed.**

### L-3 — Progress bar value has the opposite meaning of its label

- **Page/element:** `/` — `.progress[role="progressbar"]`, `aria-label="Time until the
  next picture"`, `aria-valuemin="0"`, `aria-valuemax="15"`, `data-left`, `data-total`;
  `app.js` `startProgress()` sets `aria-valuenow` to `round(total - left)`.
- **Observation/evidence:** On the live frame, with 1 s left the bar reported
  `aria-valuenow=14, aria-valuemax=15`; at 0 s left it reported `aria-valuenow=15/15`.
  The value counts elapsed seconds upward while the accessible name says "Time until the
  next picture" (which implies a decreasing remaining time). The bar also replaces
  `aria-valuenow` every second.
- **Impact:** Screen-reader users hear a nonsensical "time until next picture 15 of 15"
  when the next picture is immediate, or "14" when 1 second remains.
- **Recommendation:** Either make the value the remaining time (decreasing to 0 with
  `aria-valuetext="N seconds left"`) and keep the label, or change the label to "Progress
  until next picture" if the value is elapsed time. Update `aria-valuetext` only when the
  integer second changes. **Confirmed.**

### L-4 — Screen power button has contradictory pressed state and label

- **Page/element:** `/` — `.controls button.power[aria-pressed]` with `aria-label` / `title`
  from `power_label` ("Switch the screen off" when on, "Switch the screen on" when off);
  locked state label is the long sentence "The screen is switching. The button is available
  again after 8 seconds or less." and countdown `<span class="count">`.
- **Observation/evidence:** When the screen is on the button reports label "Switch the
  screen off" with `aria-pressed="true"` (screen reader: "Switch the screen off, toggle
  button, pressed"), which is contradictory for a toggle button. When locked, the button is
  disabled and the countdown span updates once per second without `aria-live` or
  `aria-valuetext`, while the aria-label is a long sentence rather than the remaining time.
- **Impact:** Screen-reader users receive conflicting state/action information and no
  announcement of the countdown or when the button becomes available again.
- **Recommendation:** Choose one pattern: keep a constant label ("Screen") with
  `aria-pressed` reflecting on/off, or remove `aria-pressed` and use the action label that
  changes ("Switch the screen off/on"). Expose the countdown via an `aria-live` status or
  update `aria-label` with the remaining seconds, and restore focus when re-enabled.
  **Confirmed.**

### L-5 — Source mix controls lack source context and meaningful slider values

- **Page/element:** `/settings/slideshow` — `_source_mix.html`: per-row checkbox, range
  `weight_<id>`, number `every_n_<id>`, share outputs, group label.
- **Observation/evidence:** The range's wrapping label text is "Weight normal" (no source
  name); the number label is "Newest picture every N pictures" (same for every row); the
  range has `aria-valuetext=null` (numeric value 0–4 instead of the word from
  `data-labels`), no `aria-labelledby`, and the `<output>` elements have no `for`/`id` and
  no `aria-live`. The group caption "Picture sources in the slideshow" is a
  `<span class="label">`, not a `fieldset`/`legend` or `role="group"` with
  `aria-labelledby`.
- **Impact:** A screen-reader user tabbing through several sources hears repeated "Weight"
  and "Newest picture every N pictures" controls without knowing which source they belong
  to, and hears raw 0–4 slider values rather than the weight words; updated share
  percentages are silent.
- **Recommendation:** Name each control with its source (for example
  `aria-labelledby="source-<id> weight-label-<id>"` or a visually hidden source name in the
  label), set `aria-valuetext` from the current option label, associate outputs with
  `for`/`id`, announce share changes politely, and wrap the list in a labelled fieldset or
  group. **Confirmed.**

### L-6 — Sticky header obscures anchor targets

- **Page/element:** `/settings/system` (`#update`, `#notify`, `#cache`, `#perf`, `#usb`),
  `/help` topics and table of contents; `app.css` `.help-topic { scroll-margin-top: 16px; }`
  with no global `scroll-padding-top`.
- **Observation/evidence:** The sticky header is 60 px high on desktop and 116 px on
  mobile; there is no matching scroll padding. Navigating to `/settings/system#update`,
  `#notify`, `#cache` or `#perf` placed the target `H2` at `top = 18 px` (covered by the
  60 px header). Navigating to a help topic via the TOC placed its heading at `top = 34 px`
  (covered by 60 px desktop / 116 px mobile header). Several forms also post to
  `action="#update"` / `#cache` / `#notify` / `#usb`, so after submit the reloaded section
  heading is hidden under the header.
- **Impact:** Users following help TOC links or post-save anchors land mid-content with
  the heading hidden; keyboard users tabbing to focusable elements near the top can also
  have them obscured by the sticky bar.
- **Recommendation:** Add `scroll-padding-top` on `html` matching the sticky header height
  (with a mobile media query for the two-row header), and/or set `scroll-margin-top` on
  all anchor targets (`section[id]`, `form[id]`, `.help-topic`) to header height + small
  gap. **Confirmed.**

### L-7 — Repeated generic accessible names and unlabelled meters

- **Page/element:** `/settings/system` (five "Save" buttons, name form, meters), Wi-Fi
  saved networks (`Try earlier` icon button, `Remove` button per network), source detail
  (`Save`/`Remove`).
- **Observation/evidence:** System page exposes "Save" for the name, update-settings,
  cache, notifications and access forms with no section name in the button's accessible
  name (`aria-label=null`); the Status name form has no heading/fieldset of its own. Wi-Fi
  saved networks repeat "Try earlier" (icon-only) and "Remove" without the network name.
  `<meter>` elements on System/source detail have no `aria-label`, `aria-labelledby` or
  title (only adjacent text). Placeholder/help text also lacks `aria-describedby`.
- **Impact:** Users navigating by buttons or form controls hear several identical "Save" or
  "Remove" entries and cannot tell which section/network/item they affect; meters are
  announced as unlabelled values.
- **Recommendation:** Give repeated buttons contextual names (for example
  `aria-label="Save cache settings"`, `aria-label="Remove network <name>"`,
  `aria-label="Move network <name> earlier"`) and label meters via `aria-label` or
  `aria-labelledby` plus visible units. Add a heading/fieldset around the frame-name form.
  **Confirmed.**

### L-8 — Bulk actions enabled with nothing selected

- **Page/element:** `/settings/hidden` ("Show again") and `/settings/uploads` ("Delete
  selected pictures").
- **Observation/evidence:** Both submit buttons are rendered enabled regardless of the
  number of checked pictures; there is no count, no "select all", and no client or server
  validation message. On uploads with nothing selected the form still asks the delete
  confirmation, then deletes 0 and re-renders without feedback; Hidden likewise does
  nothing silently.
- **Impact:** Users can trigger a destructive-looking confirmation with no selection and
  get no explanation; confusion and unnecessary round trips.
- **Recommendation:** Disable the action until at least one picture is selected (with a
  visible "N selected" count), and return a clear validation message from the server when
  an empty selection is posted (for the no-JS path). **Confirmed.**

### N-1 — Links opening a new tab are not indicated

- **Page/element:** `/image/<id>` (preview image link to the original, "Show on map",
  download/original), `/settings/system` (release notes/update links), `/help` (README),
  `/settings/api` (`docs/api.md`).
- **Observation/evidence:** These links use `target="_blank"` with
  `rel="noopener"`/`rel="noopener noreferrer"` but have no text/icon or accessible name
  indicating a new tab. The picture preview link's accessible name comes from the image
  alt text (picture title/filename) and opens the original in a new tab.
- **Impact:** Screen-reader and keyboard users may be surprised by a new tab; the preview
  link name does not state its action.
- **Recommendation:** Add a visually hidden "(opens in new tab)" phrase (or an external
  icon with `aria-label`), and label the preview link with an action such as "Open original
  image (new tab)". **Confirmed.**

### N-2 — Toast live region hidden before update and short error timeout

- **Page/element:** `base.html` `<div class="toast" data-toast role="status"
  aria-live="polite" hidden>`; `app.js` `toast()` sets `textContent` and then removes
  `hidden`; failure/no-answer messages disappear after 5000 ms.
- **Observation/evidence:** The live region is `display:none` (`hidden`) when its text is
  assigned in the same tick, which some screen readers do not announce reliably; the
  5-second auto-dismiss gives little time for error messages such as "The frame does not
  answer. Try again later." and "That did not work. Try again." The fixed toast (`bottom:
  20px`, z-index 50) geometrically overlaps the mobile sticky live controls (`bottom:
  .5rem`, z-index auto) while visible.
- **Impact:** Potential missed or too-brief screen-reader announcements; on a phone the
  toast can cover the very controls the user is trying to press.
- **Recommendation:** Keep the live region in the DOM (not `hidden`) and clear/insert its
  text; keep errors until dismissed or make them sticky; place the toast above the mobile
  controls (or give it `pointer-events: none` and sufficient bottom offset). **Suggestion
  / probable, based on markup, CSS and known live-region behaviour.**

## Verified strengths

- Skip link is the first focusable element, becomes visible on focus and moves focus to
  `<main tabindex="-1">`.
- Visible focus styling is consistent: 2 px accent outline with offset on links, buttons,
  inputs, selects, summaries, switches (via the track) and segmented radios (via the
  label); reduced-motion rules exist for transitions and spinners.
- Landmarks (`header`, labelled primary `nav`, `main`, `footer`) and document `lang` are
  present; headings are coherent on settings/help pages apart from L-1.
- No unlabelled buttons/links/inputs or missing image `alt` attributes were found in the
  audited pages; icons are `aria-hidden` unless labelled, and icon-only controls have
  `aria-label` + `title`.
- Main live-view controls meet the 48 × 48 px touch target and have accessible names;
  status is always shown as a dot plus a word; destructive actions have confirmations and
  danger styling when JavaScript is available; German and English layouts fit 360 px
  without overflow apart from M-7.
