# UI review: layout and visual consistency

- Date: 2026-12-17
- Scope: layout, grids/cards, spacing, wrapping, controls, visual hierarchy, tables/charts, empty states, and contrast/readability of the web interface.
- Method: read-only walkthrough of the running frame with Playwright (Chromium, self-signed certificate accepted) in an authenticated admin session; templates, CSS and chart code in `src/pishow/server/` read for corroboration. No settings were saved, no actions submitted, no source code changed.
- Viewports and themes/languages:
  - 1440 × 900, light, English and dark, English
  - 1280 × 900, light, German
  - 390 × 844, light, English and dark, German
- Pages inspected: `/`, `/settings`, `/settings/slideshow`, `/settings/overlay`, `/settings/display`, `/settings/sources`, `/settings/sources/new`, a source edit page, `/settings/system`, `/settings/wifi`, `/settings/uploads`, `/settings/hidden`, `/help`, `/settings/api`, `/image/<id>`, `/login` (signed out), plus an in-page state change of the slideshow mix controls without saving.
- Screenshots were kept outside the repository in a temporary directory and are not part of this change.
- Note: the frame's runtime state changed during the session (a cache drive was disconnected and a notification setting changed externally). The cache-drive state revealed a real overflow bug; the findings below describe the state that was actually rendered.

## What works

- No horizontal scrolling at 390, 1280 or 1440 px in any normal page state, except for the cache warning state in finding L1.
- The sticky header, navigation, footer, skip link and mobile header wrap/stack cleanly in both languages and themes.
- Forms and cards align to the 1100 px main column; segmented theme/language controls, switches, tables, the help table of contents and the live view/history behave consistently in light and dark themes.
- Long help pages, the API page, the login card and the upload thumbnail grid fit their containers; text does not overlap or clip except where noted below.
- Colors and surfaces are consistent across pages; all body/help text meets normal contrast thresholds. Only the specific tokens in finding L8 fall marginally below AA.

## Summary

| ID | Severity | Area | Finding |
|----|----------|------|---------|
| L1 | High | `/settings/system` (Cache), mobile | Long warning badge does not wrap; it stretches its grid to 416 px on a 390 px viewport, clips the select and causes horizontal scrolling |
| L2 | Medium | `/settings/system`, `/settings/sources`, `/settings/sources/<id>`, `/settings/wifi` | Cards alternate between 1060 px and 720 px within the same page |
| L3 | Medium | `/settings/sources`, mobile | Source rows squeeze title/description into a narrow column because the status badge stays on the right |
| L4 | Medium | `/settings/system` (Performance), all widths | Chart axis labels scale down with the SVG and render at roughly 9 px on desktop and 6 px on mobile |
| L5 | Medium | `/settings/system` (Status), mobile | Usage rows keep three columns and wrap values into 3–4 short lines |
| L6 | Low | `/settings/uploads` | Thumbnail file names are always truncated to the same prefix and have no tooltip |
| L7 | Low | `/settings/overlay` | Diagram caption labels split mid-phrase on desktop preview column and mobile |
| L8 | Low | Theme tokens (badges, danger button) | Some accent/error text and danger buttons are at or just below 4.5:1 contrast |
| L9 | Low | `/settings/display` | Schedule fields stay visible/active while the schedule switch is off, unlike other dependent fields |
| L10 | Low | `/settings/api`, mobile | Command blocks wrap in the middle of words/paths |
| L11 | Low | `/image/<id>` | No page heading, and the preview has no reserved space, so the card jumps when the picture loads |
| L12 | Nit | Several pages | Small control/styling/empty-state inconsistencies (stepper grouping, native file input, bare empty states, lone "On" switch label, small checkbox target) |

## Detailed findings

### L1 — Mobile horizontal overflow from an unwrapped warning badge (High)

- Page/area: `/settings/system`, Cache card (`#cache`), specifically the cache-drive problem message rendered as `m.badge('warn', …)` inside a `.field` grid; CSS `.badge { white-space: nowrap; }`.
- Observation (observed): With the cache drive disconnected, the page at 390 × 844 had `documentElement.scrollWidth = 416` against `clientWidth = 390`. The long sentence in the badge ("Drive not connected. The frame uses the SD card." in English; the German "not writable" message is longer) was forced onto one line. Because the badge is a grid item inside `.field`, its max-content width (~379 px) stretched the grid track, which also stretched the label and the `<select>` to ~384 px from x = 32 to x = 416. In the screenshot the select arrow and the last characters of the warning are cut off at the right edge and the card has horizontal scrolling.
- Why it matters: A sentence-length status message is not a short pill label; `nowrap` makes the page wider than the phone screen and clips both the warning and an interactive control. The same `.badge` is used for other potentially long messages (`cache_drive_not_writable`, sync errors) in the same layout.
- Recommendation: Let sentence-length badges wrap. Either only keep short badges `nowrap` and use a wrapping status class (or `.banner.warn`) for the cache-drive problem, or set `white-space: normal` on long badges and add `min-width: 0` to `.field` children. Verify the other `cache_drive_*` messages at 390 px.

### L2 — Cards alternate between two widths on the same page (Medium)

- Page/area: `.card` (1060 px wide) vs `.card.form` (`.form { max-width: 720px; }`): `/settings/system` (Status/Performance/Power/Updates/USB/Access are 1060 px; Cache and Notifications are 720 px), `/settings/sources` (Upload pictures is 720 px; source list and Add a picture source are 1060 px), `/settings/sources/<id>` (form is 720 px; scan/sync/cache/delete cards are 1060 px), `/settings/wifi` (Status/Saved networks are 1060 px; Add a network/Setup network are 720 px). Single-form pages (`/settings/slideshow`, `/settings/display`, `/settings/sources/new`) also leave the right half of the 1100 px column empty.
- Observation (observed): Measured card widths on desktop were 1060 px and 720 px in the same vertical stack, all left-aligned. On System the Cache and Notifications blocks visibly step inward relative to the cards above and below; on Sources and Wi-Fi the same irregular edge appears. On the source edit page the form card is 720 px while the sections directly below it are 1060 px.
- Why it matters: The changing right edge makes related settings on one page look like different components or an unfinished layout, and the alternating left-aligned blocks have no visual reason for the difference.
- Recommendation: Keep one card width per page. Likely easiest: do not apply `max-width: 720px` to the card itself; keep cards at the shared width and constrain the form content inside (e.g. `.card.form > :not(.preview)` or a dedicated inner wrapper), or make all cards on a page match the 720 px form width. Check `/settings/slideshow`, `/settings/display` and `/settings/sources/new` at the same time so subpages stay consistent with the settings index.

### L3 — Mobile source rows squeeze the text column (Medium)

- Page/area: `/settings/sources`, `ul.menu.card li a` with `.end` badge; CSS `.menu li a` flex row, `.menu .end { margin-left: auto; }`, `.badge { white-space: nowrap; }`, and `a > span` has no `min-width: 0`.
- Observation (observed): At 390 px, in both English and German, the status badge (e.g. "Not in the slideshow" / "Synced") takes roughly 150 px at the right and stays on the title line. The title and the muted description are left with about 100–120 px, so the description wraps into very short lines ("USB stick or / folder on the / frame · 3 / pictures"; the German card grows to 289 px height vs 224 px in English). The icon sits at the far left, vertically centred against the tall wrapped block.
- Why it matters: The most useful line (source type and picture count) becomes hard to scan; the row looks like a layout accident on the most common phone width.
- Recommendation: At narrow widths, wrap the badge onto its own line below the text (`flex-wrap: wrap` on the link, badge not `margin-left:auto` or full-width on a second row), and give the text column `min-width: 0; flex: 1`. Keep the badge inline only when there is room.

### L4 — Chart axis labels are very small, especially on mobile (Medium)

- Page/area: `/settings/system` Performance card (`#perf`), `.chart-svg .axis { font-size: 11px; }` with `charts.py` viewBox `W, H = 600, 150` and `.chart-svg { width: 100%; height: auto; }`.
- Observation (observed): The SVG is scaled down to the column width while the 11 px font stays in user units. With two columns on desktop the chart is about 502 px wide, so axis labels render around 9 px; with one column at 390 px the chart is about 326 px wide, so labels render around 6 px. Tick labels such as time and y-axis values were visibly tiny in the mobile screenshot; the card's "Values as a table" disclosure mitigates the data loss but not the chart readability.
- Why it matters: Users cannot comfortably read chart scales on a phone, which is a common place to check the frame's CPU/temperature history.
- Recommendation: Size axis text for the rendered size: increase the SVG text size in viewBox units (e.g. from 11 to about 18–20, or supply a different tick/font scale for the narrow layout), or render labels as HTML next to the SVG. Keep the existing table fallback.

### L5 — Usage rows do not adapt to mobile (Medium)

- Page/area: `/settings/system` Status card, `.usage li { grid-template-columns: minmax(5rem, 9rem) minmax(4rem, 14rem) 1fr; }`.
- Observation (observed): At 390 px, the label, bar and value stay in three columns. Values such as the free/total storage text wrap into three or four fragments ("49.3 / GB / free / of / 58.0 / GB") in a narrow right column, making the numbers hard to associate with the label and bar. The status meta grid above also makes long labels wrap, but those rows remain readable.
- Why it matters: The usage overview is a primary at-a-glance block on System; the value fragmentation makes it look broken on phones.
- Recommendation: Below 760 px, change each `.usage li` to two rows: label and value on the first row, a full-width bar on the second (e.g. `grid-template-columns: 1fr auto; grid-template-areas: "label value" "bar bar"`).

### L6 — Uploaded-picture file names are indistinguishable (Low)

- Page/area: `/settings/uploads`, `.pick-grid span { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }`.
- Observation (observed): All tested widths showed the same truncated text for long screenshot-style names; measured span `scrollWidth = 260` vs `clientWidth = 164` on desktop and 158 at 390 px. The name element has no `title` attribute and the image has empty `alt`.
- Why it matters: When deleting pictures, the user cannot tell which thumbnail has which name, and the preview is the only differentiator. This is common for camera/screenshot names sharing a prefix.
- Recommendation: Allow two lines (or wrap after a sensible length) and add a `title` with the full name; optionally show the extension.

### L7 — Overlay diagram caption breaks labels mid-phrase (Low)

- Page/area: `/settings/overlay`, `.diagram figcaption`: flex row without `flex-wrap`; each key and its text are separate flex items, and the caption shares the 420 px preview column on desktop.
- Observation (observed): At 1440 and 1280 px the caption line rendered `side / distance`, `top or bottom / distance`, and `· text with sample / data` on two lines each; at 390 px the same split appears across the width. The keys are short hairline rectangles; the German labels ("Abstand seitlich", "Abstand oben oder unten") split the same way.
- Why it matters: The legend is the only explanation of the two dimension lines on the diagram; splitting words from their key and breaking "top or bottom" reads poorly and looks unpolished.
- Recommendation: Wrap each key+label in a single element and allow the caption to wrap as a unit (`flex-wrap: wrap`), keeping each label on one line where possible, or stack the three legend entries on narrow widths.

### L8 — Contrast nits in badges and danger buttons (Low)

- Page/area: color tokens in `src/pishow/server/static/app.css`: `.badge.accent` in dark theme; `.badge.err` in light theme; `button.danger` with white text on `--err`.
- Observation (calculated from the rendered tokens using WCAG relative luminance): dark-theme accent badge text (`#4a9d6c` on the accent-soft layer over `#1b1c1f`) is about 4.0:1 for 15 px text; the light-theme error badge (`#c62828` on the err-soft layer over white) is about 4.46:1; white text on the danger button background `#e82127` is about 4.49:1 in both themes. All other tested text/surface and text/background pairs were above 5:1 (most above 6:1).
- Why it matters: Accent badges mark states such as syncing/switching; the other two are delete/shutdown actions and error states. The failures are marginal but real for normal-size text.
- Recommendation: Darken/lighten the foreground token slightly (or reduce the soft background opacity) for dark accent badges, darken the light error text or the danger red so the ratios clear 4.5:1, or use a lighter foreground on the danger button. Recheck with an automated contrast test.

### L9 — Schedule fields visible while the schedule is off (Low)

- Page/area: `/settings/display`, "Switch the screen by a schedule" switch plus "Switch on at", "Switch off at" and the schedule help text; `section.html` only wires `data-show-when` for the slideshow order fields.
- Observation (observed): In all layouts the schedule switch was off, yet both time inputs and their help text were shown as active controls, unlike other dependent fields (cache-drive options, Telegram token, slideshow weight/mix options) that hide when their parent switch is off.
- Why it matters: The form looks inconsistent between sections and suggests the times are active when the feature is disabled; it also adds avoidable length to the already long Screen form on mobile.
- Recommendation: Use the existing `data-show-when` mechanism for the schedule time fields (and keep the server-side fallback), or visibly disable them while the switch is off. Check "Show the address after switch-on" as well if it only applies when the schedule is on.

### L10 — API command blocks wrap inside words on mobile (Low)

- Page/area: `/settings/api`, `.api code { white-space: pre-wrap; }` combined with `code { overflow-wrap: anywhere; }`.
- Observation (observed): At 390 px, command lines break in the middle of path segments and words (e.g. `/display/` split before `off`, `/images/recent` split mid-segment). Commands remain copyable, but the visual result is hard to read and makes the examples look broken.
- Why it matters: The page is meant for copying and reading commands; arbitrary mid-word wrapping hides the structure of URLs and commands.
- Recommendation: Keep commands on one line with horizontal scrolling inside the code block (`overflow-x: auto; white-space: pre;`) or break only at safe characters such as spaces and slashes.

### L11 — Image detail page has no heading and shifts when the preview loads (Low)

- Page/area: `/image/<id>`, `image.html`: card starts with `<a class="detail-img"><img src="…/preview">` and has no `<h1>`; the img has no width/height or placeholder.
- Observation (observed): On the slow frame the first capture (about 1.2 s after navigation) showed the card starting directly with the metadata table and no picture; the preview loaded at about 4.3 s and pushed the metadata and action buttons down by roughly 630 px. The DOM contains no heading in `<main>`; the picture title appears only in the browser tab and as a "File" metadata row. When loaded, the preview itself renders correctly with a letterboxed contain fit.
- Why it matters: The page jumps while opening on slow hardware and lacks a visible/accessible page heading, making orientation harder for both sighted and screen-reader users.
- Recommendation: Reserve the image area with an aspect-ratio/min-height placeholder (and set width/height when known), and render the picture title as `<h1>` above or inside the card.

### L12 — Minor consistency suggestions (Nit)

These are small polish items, not defects:

- `/settings/display` "Covered screen edges": the stepper groups as `− [value] % [+]`, so the unit sits between the number and the plus button; on mobile the number input is very narrow. Group `%` with the input or place `+` directly after it.
- `/settings/sources` upload: the native file input ("Choose Files / No file chosen") is visually different from the rounded custom controls and follows the browser language; a styled label/button or hiding the native control would match the rest of the UI.
- `/settings/hidden` and the empty `/settings/uploads` state: the empty message is plain muted text outside any card, while other pages place feedback in cards/banners. A small empty-state card or a consistent muted block would look more deliberate.
- `/settings/sources/new` and source edit: the enable/disable toggle is labelled only "On" (EN) / "Eingeschaltet" (DE) with no noun, unlike descriptive switches elsewhere; "Enabled" or "Picture source on" would be clearer.
- `/settings/slideshow` source list: `.mix .check { min-height: auto; }` makes the source checkbox row target smaller than the 44 px touch targets used by other controls on mobile; consider keeping the full row clickable with 44 px height.
