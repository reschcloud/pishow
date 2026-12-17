# Performance Potential and Frontend Efficiency Review

- **Date:** 2026-12-17
- **Scope:** Running pishow 0.3.3 web interface (HTTPS) on the frame: live view `/`,
  a picture detail page, `/settings`, `/settings/slideshow`, `/settings/overlay`,
  `/settings/display`, `/settings/system` (24 h and 30 d), `/settings/sources`,
  `/settings/uploads`, `/settings/hidden`, `/settings/api`, `/settings/wifi`, `/help`
  and `/login`. Source files under `src/pishow/server/` and related modules were also
  reviewed. Read-only: navigation and GET/HEAD requests only (plus sign-in once); no
  settings saved, no action triggered, no logout, no source modified.
- **Method:** Chromium via Playwright (1280 × 900, certificate errors ignored) with
  Resource Timing, Paint Timing, `PerformanceObserver` (layout-shift, longtask),
  response headers and network traces; raw HTTPS/1.1 keep-alive sampling with `curl`
  and Python `http.client` for exact response sizes, headers, image endpoints and an
  8 s SSE sample. Local `gzip -6` was used to estimate compression savings, and a local
  in-memory SQLite microbenchmark was used for the candidate-loading cost. No network
  throttling, mobile CPU throttling or WebPageTest was used.
- **Measurement caveat:** The frame is a small single-board computer shared with the
  running slideshow and other concurrent read-only review traffic. Absolute timings
  varied strongly between samples (for example, one page TTFB was 5 s in Playwright and
  53 s in a `curl` sample); sizes, counts, headers and code paths are reliable, absolute
  latency figures are approximate snapshots. No IP address, host name, frame name,
  credentials, picture titles or screenshots are included here. Temporary artifacts
  stayed outside the repository.

## Summary

| ID | Severity | Area | Finding | Estimated impact |
| --- | --- | --- | --- | --- |
| P1 | High | Server / transport | No HTTP compression on any HTML, CSS, JS, JSON or SVG response | Text payloads shrink by ~70–80 % (e.g. System page ~130 KB → ~30 KB; CSS+JS ~55 KB → ~15 KB) |
| P2 | Medium-High | Live view `/` | Cold live view transfers ~0.5–0.6 MB (413 KB images, including two 960 px pictures); every picture change re-fetches ~12 KB HTML and replaces the whole `#live` DOM; first SSE event duplicates the fetch | ~0.5 MB per open, ~12 KB HTML + full DOM re-render every 15–30 s+; redundant fetch on every load |
| P3 | Medium | Backend hot paths | `credentials.toml` is re-read and parsed on every access check (5× per HTML page render, 1× per image request); sync DB/Python work runs on the single event loop | ≥26 credential file parses per live-view image set; avoidable blocking of TLS handshakes and requests on the Pi |
| P4 | Medium | SSE `/api/v1/events` | Each open live view polls the display over IPC and queries SQLite every 0.4 s (2.5/s per client); payload is ignored by the client | Linear CPU/IPC/DB load with each visible tab or device; ~1.3 KB JSON sent per change then discarded |
| P5 | Medium | Settings › System | 74.6 KB uncompressed HTML (48 KB inline chart SVG/table, 286 hit targets + 286 table rows for 5 charts), 1,948 DOM nodes; ~8+ subprocesses and sync cache/DB work per GET; no validators | Cold page ~130 KB; charts grow ~3× at a full 24 h and more at 30 d; slow TTFB on a Pi (5 s observed, outlier 53 s) |
| P6 | Medium | Uploads / Hidden / Source detail | 480 px `/thumb` JPEGs used in ~164 px grid cells (27 KB, 8 KB, 13 KB measured; avg ~16 KB vs 6.6 KB for `/small`); lists cap at 500 without pagination; source log up to 200 KB inlined | At 500 items: est. ~8 MB thumbnails and ~100 KB HTML; up to 200 KB extra HTML for a long sync log |
| P7 | Low | Settings › Slideshow | `_mix_rows` loads all ~13,700 image rows with 7 text columns into Python on every GET/POST just to count per source | Local x86: ~28–31 ms vs ~2 ms for grouped SQL; estimate 0.2–0.4 s on the Pi per view |
| P8 | Low | Picture detail page | 1600 px `/preview` (279 KB measured for 1178×785, shown at 1024×630) instead of responsive `srcset` | Roughly 100–150 KB extra per picture opened on a 1× display (estimate) |
| P9 | Low | HTML caching | Dynamic HTML has no `Cache-Control`, `ETag` or `Last-Modified`; static assets are correctly versioned and cacheable | Full HTML re-download on repeated navigation; 304 revalidation would save more on Settings/Help than on live view |
| P10 | Low | Live view progress bar | `setInterval` updates `style.width` every 250 ms for the whole open view | 4 layout/paint updates/s; minor battery/CPU on mobile, avoidable with transform or CSS animation |

Positive measurements: layout is stable (CLS 0.0002 on `/`, 0 on tested settings pages), no
long tasks >50 ms were observed in the local renderer, the overlay diagram redraw took
~0.27 ms per input event (40 events in 10.8 ms), static URLs are versioned (`?v=0.3.3`) and
carry `ETag`, `Last-Modified` and `Cache-Control: public, max-age=604800`, icon SVGs are
inline and small, no third-party requests occur, and `theme.js` is a tiny synchronous
first-paint script (766 B). Preview image responses carry
`Cache-Control: private, max-age=86400` plus validators.

---

## P1 — No HTTP compression on any text response

**Pages/endpoints:** all HTML pages, `/static/app.css`, `/static/app.js`,
`/static/theme.js`, `/api/v1/*` JSON, SSE payloads.

**Measured evidence:**
- Requests sent `Accept-Encoding: gzip, deflate, br`; every response had no
  `Content-Encoding` (HTML, CSS, JS, JSON, SVG all uncompressed).
- Static sizes: `app.css` 27,883 B; `app.js` 25,990 B; `theme.js` 766 B (54,639 B total).
  Local gzip estimates: 7,097 B, 7,855 B, 474 B (~15,426 B total, −72 %).
- HTML sizes and local gzip estimates:
  - `/` 13,797 B → 3,331 B
  - `/?part=live` 12,025 B
  - `/settings/system` 74,570 B → 14,389 B (−81 %)
  - `/settings/overlay` 14,687 B → 3,553 B
  - `/help` 14,228 B → 5,058 B
  - `/settings/sources` 10,960 B → 3,259 B
  - `/settings/wifi` 7,107 B → 2,458 B
  - `/settings/slideshow` 11,594 B → 3,310 B
  - `/login` 2,645 B; `/settings` 5,625 B; `/settings/api` 4,693 B
- Measured cold transfer for `/settings/system`: ~75.8 KB document + 55.5 KB CSS/JS =
  ~131 KB vs an estimated ~30 KB with gzip. Home cold text payload (HTML + CSS + JS +
  one live-part refresh) is ~81 KB vs an estimated ~19 KB.
- JSON: `/api/v1/images/recent?limit=24` is 15,852 B, `/api/v1/system` 2,555 B,
  `/api/v1/status` 1,131 B — all uncompressed.

**Cause:** `create_app()` in `src/pishow/server/app.py` adds only `Guard` and
`SessionMiddleware`; there is no `GZipMiddleware`, precompressed static files or reverse
proxy doing compression. The bundled server is uvicorn directly.

**Recommendation / opportunity:** Enable gzip for compressible response types
(Starlette `GZipMiddleware` is pure Python and fits the Pi dependency rule), excluding
`text/event-stream` and already-compressed images. Optionally pre-compress the shipped
static CSS/JS at build time and set `Vary: Accept-Encoding`. This is low-risk, small code
change, with the largest text saving on Settings › System and all settings pages.

> **Maintainer note:** gzip only. Brotli needs the `brotli`/`brotlicffi` package, which
> has a C extension and is not allowed on the Pi (ADR 0006). `GZipMiddleware` in the
> pinned Starlette already excludes `text/event-stream`. Settings › System contains the
> API token, so compressed HTML is a BREACH-style target; this is acceptable only because
> the session cookie is `SameSite=strict` (no cookie on cross-site requests). Keep it
> strict if compression is added.

**Caveat:** Image bytes dominate the live view (see P2), so compression mainly improves
page navigation and settings response times, not the photo transfer itself.

---

## P2 — Live view `/` is image-heavy and refreshes via full-subtree HTML swaps

**Pages/endpoints:** `/`, `/?part=live`, `/api/v1/events`,
`/api/v1/images/{id}/medium`, `/api/v1/images/{id}/small`.

**Measured evidence (Playwright, 1280 × 900, 3 s observation then 2 s after scroll):**
- Initial page: 35 requests observed; document 14,049 B; resources 480,624 B at 3 s
  (590,828 B after scroll/wait and one transition). HTML + CSS + JS + live-part fetch is
  ~81 KB uncompressed; images are ~413 KB:
  - 1 current `/medium` (960×640 JPEG, shown 603×339) = **154,155 B**
  - 1 preloaded next `/medium` (from `data-next`) = **113,594 B**
  - 24 recent `/small` 160 px JPEGs = 4.0–8.7 KB each (~145 KB total; shown at 72×72).
- All 24 recent images with `loading="lazy"` were loaded during the observation (browser
  laziness threshold includes the list).
- `/?part=live` was fetched twice within the first few seconds (12,137 B, ~447 ms once);
  one fetch is triggered by the first SSE `status` event immediately after load, because
  the server always sends the first event (`last = None`) and the client refreshes on
  every event regardless of whether the rendered state differs.
- Each `status` event causes `refresh()` to fetch `/?part=live` (~12 KB HTML) and
  `live.replaceChildren(next.content)`: the entire current picture, metadata, controls
  and 24-item recent list are re-rendered/replaced, then `startProgress()` restarts.
  With the default 30 s interval (minimum 15 s) this is ~120 full HTML fetches/hour per
  open view, excluding the new medium image per picture change. The 1.3 KB JSON
  `event.data` sent by SSE is not used by `app.js` (it only calls `refresh()`).
- Renderer metrics: 232 DOM nodes, CLS 0.0002, no long tasks >50 ms; render-blocking
  CSS is 28 KB, `app.js` is deferred.
- On the frame, the observed page load event was 6.25 s with TTFB ~3.48 s while other
  review traffic was present; timings are noisy, but the Pi's HTTP/1.1 + TLS overhead
  (no ALPN/h2; one TLS handshake took 0.5–1.5 s in clean samples) makes many parallel
  image requests expensive.

**Cause:** The live view intentionally loads a screen-sized current image and preloads
the next one to avoid an empty frame; the full HTML partial is the update unit. The
initial SSE event always triggers a refresh; the recent list is part of that partial.

**Recommendation / opportunity:**
- Compare the incoming SSE state with the DOM's `data-state` (or pass the rendered state
  to the SSE URL) and skip the first redundant refresh when nothing changed.
- Split the live update into a small current-picture/progress fragment instead of
  re-rendering the 24-item recent list on every picture change; or render current state
  from the SSE payload and update only the changed elements. This also reduces DOM churn
  (and would help the focus-loss issue noted in the accessibility review).
- Keep the next-picture preload (it is a deliberate UX trade-off), but consider loading
  it slightly before the transition or with lower priority for slow links; the current
  behaviour downloads two 960 px JPEGs immediately.
- Trimming `companion.recent_count` from 24 to e.g. 12 cuts ~70 KB of small images per
  cold live view; `srcset`/smaller recent thumbnails and `fetchpriority`/lazy margins
  could avoid loading all 24 off-screen items.

**Caveat:** The live image bytes are inherent to showing a large picture; image quality
is already JPEG quality 82 and the sizes (~82–154 KB for 960 px) are reasonable. The
largest avoidable CPU/DOM cost is the full-partial refresh, not the image format.

---

## P3 — Credentials are parsed from disk on every access check; sync work on the event loop

**Pages/endpoints:** all pages (`render`, `_need`, `allow`/`access`), all image requests
`/api/v1/images/{id}/{kind}`, `/settings/slideshow`, `/settings/system`.

**Measured evidence / code inspection:**
- `CredentialStore.load()` opens and parses `credentials.toml` with `tomllib` on every
  call; there is no mtime cache (unlike `Core.config()`).
- `access(request)` calls `credentials.load()` every time. In `render()` (`common.py`)
  access is evaluated for `allowed(admin)`, `ctx["access"]`, `ctx["is_admin"]` and
  `allowed(control)`, plus once in `_need` before rendering: **5 credential file reads
  and parses per HTML page render**.
- Every raster image request `image_file()` starts with `require(request, "view")` →
  `allowed()` → `access()` → another credential file read/parse, followed by the
  synchronous `_row_or_404()` SQLite lookup and filesystem `exists`/`stat`. A live view
  with 25 images therefore causes at least **26 credential parses and 25 sync SQLite
  queries** on the event loop per load; a live-part refresh repeats the HTML side.
- The server uses one SQLite connection and renders Jinja templates synchronously in
  async handlers; other sync work on the event loop includes `core.recent()` on home,
  `core.counts()` on sources, `_cache_info()` on System, and `_mix_rows()` on Slideshow
  (P7). On the Pi, stalls were visible as multi-second TTFB and TLS handshake delays
  under concurrent traffic (handshake success varied from ~0.25 s to several seconds).
- Indexed library size observed on the frame: ~13,672 pictures. `/settings/slideshow`
  calls `load_candidates()` over all rows synchronously; local x86 timing of that
  function with 13,672 synthetic rows was ~28–31 ms, versus ~2 ms for a grouped
  `COUNT(*)` query (Pi estimate: several times slower, i.e. hundreds of ms).

**Recommendation / opportunity:**
- Cache parsed credentials by file mtime (same pattern as `Core.config()`), or keep them
  in memory and update on `CredentialStore.update()`; compute the access level once per
  request and reuse it.
- Avoid repeated config/credential reloads in templates (`is_admin`/`access` derived from
  one call).
- Move SQLite queries, file reads and template rendering where practical into the
  existing thread pool, or keep them tiny/cached; do not parse credentials in the image
  hot path.
- For the image endpoint, caching the image row lookup or keeping the row data short-lived
  is optional; the credential parse is the larger avoidable per-image cost.

> **Maintainer note:** do not keep credentials only in memory and refresh them only on
> `CredentialStore.update()`. Other processes change `credentials.toml`: `pishow passwd`
> and the boot-time password reset from `pishow-password.txt` (ADR 0003). A pure
> in-memory cache would keep an old admin password or API token valid until the server
> restarts. Cache by file identity (`st_mtime_ns`, `st_size`, `st_ino`) and re-read when
> any of them changes.

**Caveat:** SQLite lookups and small TOML parses are individually fast on modern
hardware; the concern is their multiplicity on the Pi event loop under 20+ concurrent
image requests and slow TLS/I/O.

---

## P4 — SSE server polls status every 0.4 s per client; payload is discarded

**Endpoint:** `/api/v1/events` (`src/pishow/server/api.py`, `src/pishow/server/static/app.js`).

**Measured evidence:**
- An 8 s raw SSE sample received 1,351 bytes: one `event: status` with 1,316 bytes of
  JSON immediately, then no more events (no transition in that window). Keepalive is
  every 15 s.
- Headers: `Content-Type: text/event-stream`, `Cache-Control: no-store`, chunked,
  uncompressed.
- The server loop sleeps `EVENT_POLL_S = 0.4` and calls `status_data(request)` every
  iteration, which awaits `run_in_threadpool(c.display, "status")` (Unix-socket IPC to
  the display process) and, when an image id is shown, runs `c.image(id)` and
  `image_json()` on the event loop each time. That is **2.5 IPC round-trips and 2.5 DB
  lookups per second per open live view**, even when nothing changes.
- The client ignores `event.data` (`addEventListener("status", function () { refresh(); })`)
  and fetches `/?part=live` instead; the 1.3 KB JSON per status change is pure overhead.
- `app.js` closes SSE when the page is hidden and reconnects when visible (good), so the
  cost applies to visible tabs/devices only, but scales linearly with them.
- `ipc.request` has a 3 s timeout; if the display is busy, SSE polls hold thread-pool
  workers while waiting.

**Cause:** Per-connection polling inside the SSE generator; no shared status poller or
display-pushed event; client relies on a follow-up HTML fetch.

**Recommendation / opportunity:**
- Poll display status once in a shared server task (or let the display notify the server
  on state changes) and fan out changed state to all SSE subscribers. Skip DB/image work
  on unchanged polls; cache the current image row by id.
- Keep 0.4 s freshness while controls are in use, but avoid per-client IPC loops; with
  multiple open browsers this is the main scaling limit.
- Send only a minimal state signal (or make `event.data` the update) if the client is
  going to fetch HTML anyway, and use the payload to skip redundant refreshes (P2).

> **Maintainer note:** a shared poller in the server fits the current design. Letting the
> display push events to the server reverses the IPC direction of ADR 0008 (the server
> asks, the display answers) and needs a new ADR. `/api/v1/events` is documented in
> `docs/api.md`; scripts may read `event.data`, so do not drop or shrink the payload
> without changing the API documentation and the release notes.

**Caveat:** The UI needs low-latency feedback after button presses; a shared poller keeps
that behaviour. If display status is already cheap on the Pi in isolation, the impact is
moderate for one client but grows with visible clients/tabs.

---

## P5 — Settings › System: large inline SVG/table, many subprocess probes per GET

**Page/endpoints:** `/settings/system`, `/settings/system?range=24h|30d`,
`run_in_threadpool` calls in `system_page()`.

**Measured evidence:**
- HTML 74,570 B uncompressed (gzip estimate 14,389 B). The chart block alone is
  **48,252 characters (65 % of the page)**: 5 charts with 286 `<title>` hit targets
  (270 circles + 16 rects) plus **286 hidden table rows**, for only ~90 samples per line
  chart at the time of review.
- 1,948 DOM nodes; 29 inline SVGs; 8 `<details>`; 14 forms. Page load: 3 static resources
  (55.5 KB CSS/JS) + 75.8 KB document; TTFB ~5.0 s and load ~6.5 s in Playwright under
  concurrent traffic; a separate `curl` sample took 53.7 s (outlier under load);
  `?range=30d` returned 36,509 B (fewer points currently) and 56.5 s in the same sample.
- Sync handler work on every GET:
  - `_cache_info()` runs directly on the event loop: multiple SQLite queries
    (`usage`, `usage_by_source`, `limit_bytes` twice), `/proc/mounts` read, `shutil.disk_usage`
    and, at most once per minute, a probe file write.
  - Thread-pool calls are awaited sequentially: `system.info()` (subprocesses `hostname -I`
    and `ip -6 -o addr ...`), `_perf()` (6 SQLite aggregate queries + chart geometry),
    `c.display("status")` (IPC), `system.auto_updates()` (two `apt-config shell`
    subprocesses), `selfupdate.state()` (`systemctl is-active pishow-update.service`),
    and `usb.drives()` (`lsblk` plus `findmnt`/`lsblk` probes of system mounts).
  - That is roughly 8–10 subprocess executions per System page view on the Pi, even
    though most values change slowly or are already sampled by the stats sampler.
- Chart growth is linear in samples: at a full 24 h with 5-minute samples, each line chart
  has ~288 points instead of ~90 (estimate ~900 hit targets + ~900 table rows, page
  roughly 2–2.5× the current chart markup); 30 d with hourly lines can reach 720 points
  per line chart and is estimated to reach several hundred KB of HTML.
- Page range links are plain navigations (`?range=…`); no caching headers/validators on
  the HTML.

**Cause:** Server-rendered SVG with per-point hover targets and a duplicated text table,
plus live system probing in the request path; list/HTML grows with data points.

**Recommendation / opportunity:**
- Rely on gzip (P1) first; independently, reduce chart markup: omit per-point `<title>`
  elements or use one overlay hit layer with JS tooltip; render the table only when the
  `<details>` is opened (or fetch it on demand); decimate line points to a fixed maximum
  (e.g. ~120–150) for display and keep all data in the table/on demand. Use the remaining
  width for a smaller SVG.
- Cache system facts for 30–60 s (or reuse the 5-minute stats sampler) and run independent
  probes with `asyncio.gather`; avoid `apt-config`, `systemctl is-active` and disk probes
  on every page open; provide a refresh action for fresh values.
- Move `_cache_info()` DB/filesystem work into the thread pool and avoid the per-request
  probe write in the render path.
- Add validators (ETag/Last-Modified) for the range variants so switching 24 h/30 d can
  reuse unchanged responses where practical.

> **Maintainer note:** ADR 0028 fixes the charts as script-free SVG with a `<title>` per
> point and a value table per chart. A JS tooltip layer, or a table that is only
> rendered/fetched when `<details>` opens, would leave no-JS users and screen readers
> without the values and needs a new ADR. Point decimation and gzip stay within the ADR;
> the table can keep all values. The cache probe write in `_cache_info()` (once per minute)
> is how a read-only or missing cache drive is detected: move it off the event loop, do
> not remove it.

**Caveat:** Slow TTFB samples cannot be attributed solely to this handler because the
frame was concurrently loaded; the code path clearly issues the listed subprocesses and
queries on every GET, and the 48 KB chart block is measured directly.

---

## P6 — Thumbnail over-fetch in Uploads/Hidden grids; unpaginated lists; inline sync log

**Pages/endpoints:** `/settings/uploads`, `/settings/hidden`,
`/api/v1/images/{id}/thumb`, `/settings/sources/{id}`.

**Measured evidence:**
- Uploads page with 3 pictures loaded 3 `/thumb` JPEGs: 27,229 B, 7,773 B, 12,864 B
  (47,866 B total) for images shown at ~164 × 123 CSS px in the `.pick-grid`
  (`minmax(140px, 1fr)`); natural size of `/thumb` is 480 px (`THUMB_PX = 480`). A
  recent-list `/small` 160 px JPEG measured 6,616 B. Per-page cold transfer: HTML 3,348 B
  + static 55,539 B + images 47,866 B ≈ 104 KB for three thumbnails.
- Another `/thumb` sample measured 43,331 B. Typical measured range is ~8–43 KB for a
  cell that needs at most ~320 px for a 2× display; `/small` is ~4–9 KB.
- Templates iterate up to 500 rows (`hidden()` and `uploads.pictures()` limits) with no
  pagination or virtualization: each row adds checkbox/label/img/text; 500 × ~150 B
  HTML ≈ ~75–100 KB HTML (estimate), and if scrolled through, 500 × ~16 KB avg ≈ ~8 MB
  of thumbnails (estimate; lazy loading limits initial cost). Hidden page was empty on
  the frame at review time (2,169 B), so the 500-item case is code-based.
- The pick-grid images have no `width`/`height` attributes, but CSS `aspect-ratio: 4/3`
  reserves cell height; measured CLS was 0.
- `source_edit()` passes `log=c.sync.log_text(src.id)` into `source.html`: the sync log
  is trimmed only at 200,000 bytes (`LOG_LIMIT = 200_000`) and the full log is inlined
  in `<pre class="log">` inside a closed `<details>` (CSS caps visible height at 320 px,
  but the HTML still carries up to ~200 KB). `log_text()` is a synchronous file read in
  the async handler; `cache.drives()` and `_source_cache()` are also sync there.

**Cause:** One 480 px thumbnail size is reused for grids displayed at 140–164 px; lists
are capped at 500 without paging; logs are bounded by bytes rather than rendered lines.

**Recommendation / opportunity:**
- Use `/small` (160 px) plus `srcset` with a dedicated ~320 px grid thumbnail, or lower
  `THUMB_PX` for grid use; 2× screens still get enough resolution at <=320 px. This
  would cut grid image bytes by ~60–80 %.
- Paginate or load more on scroll when a list exceeds e.g. 100 items; this bounds both
  HTML and concurrent image requests on the Pi.
- Truncate sync logs to the last ~100–200 lines (or ~32 KB) both in storage and render,
  or load the log on demand via a small GET when `<details>` opens. Move log/driver/cache
  reads off the event loop.

> **Maintainer note:** do not lower `THUMB_PX` itself: the 480 px `t` preview is a stored
> preview size shared with the API (`/thumb`) and the cache (`cache.py`, `indexer.py`).
> Use `/small` or `srcset` in the grids instead. Truncate the log only in what the page
> renders; the stored log is the diagnosis for failed syncs. A log loaded on demand needs a
> no-JS path (a plain link to the log works).

**Caveat:** With only a few uploads/hidden pictures today the absolute savings are small;
the scaling issue matters for users with large hidden/upload collections and long remote
sync logs.

---

## P7 — Settings › Slideshow loads all pictures into Python for share counting

**Page/endpoint:** `/settings/slideshow` (`section()` → `_mix_rows()` → `load_candidates()`).

**Measured evidence / code inspection:**
- `_mix_rows()` calls `load_candidates()` to count candidates per source on every GET
  (and POST save). `load_candidates()` selects `id, taken_at, source_id, remote,
  cached_at, favorite, added_at` plus `relpath, title, description, keywords, place,
  camera, lens` for every matching row, then builds a Python `Candidate` object for each
  picture and applies `excluded()` filtering.
- Observed library size: ~13,672 indexed pictures. A local in-memory SQLite test using
  the shipped `load_candidates()` with 13,672 rows took ~28–31 ms on x86; a grouped
  `SELECT source_id, COUNT(*) ... GROUP BY source_id` took ~2 ms. On the Pi this is
  estimated at several hundred ms of CPU per view, on the event loop.
- The page itself is only 11,594 B HTML (gzip estimate 3,310 B), so the DOM/transfer is
  small; the cost is server CPU. One curl sample took 11.2 s and Playwright TTFB was
  2.39 s under concurrent traffic (not isolated).

**Cause:** Reusing the full candidate loader (needed by the display playlist) in a web
view that only needs per-source counts; Python-level exclude filtering is unnecessary
when `exclude_terms` is empty.

**Recommendation / opportunity:**
- Use a grouped SQL count with the same rating/status/hidden predicates when exclude
  terms are absent; when present, filter only the needed text columns or cache counts
  until the index/config changes.
- Run the computation in the thread pool if it remains nontrivial.

> **Maintainer note:** the shares on this page must match what the playlist really shows.
> A separate SQL count duplicates the filters of `load_candidates` (status, hidden,
> `min_rating`, remote/cached, exclude terms) and drifts when one side changes. Build both
> from one shared predicate and add a test that compares the counts with
> `load_candidates`.

**Caveat:** Impact depends on library size; the microbenchmark is x86 and not on the
Pi, so the Pi estimate is approximate.

---

## P8 — Picture detail page loads a 1600 px preview (single image)

**Page/endpoint:** `/image/{id}` → `/api/v1/images/{id}/preview`.

**Measured evidence:**
- One picture detail page (HTML ~5.3 KB, static CSS/JS 55.5 KB in the automation cache
  caveat below) loaded `/preview`: 279,061 B, natural 1178×785, rendered at 1024×630.
  A `/medium` (960 px) of a comparable picture measured 141,100 B; the current frame
  picture's `/medium` was 154,155 B; `/small` 6.6 KB; `/thumb` 8–43 KB.
- The detail template uses one `<img src=".../preview">` with no `srcset`/`sizes`; the
  download link points to `/original` only when clicked.

**Cause:** A single 1600 px preview asset is used for all display densities and widths.

**Recommendation / opportunity:** Add `srcset` with `/medium` (960 px) for 1×/DSC
displays and `/preview` for high-density or large screens, and serve an appropriate
`sizes` value. On the frame the card maxes at ~1060 px; on 1× screens the 960 px medium
would save roughly 100–150 KB per opened picture (estimate, photo-dependent). Consider
WebP only if the Pi-side Pillow can encode it acceptably and cached previews are
generated ahead of time.

> **Maintainer note:** AVIF is not an option: Pillow 9.4 from apt cannot encode it, and
> the plugin packages have C extensions (ADR 0006). Changing the preview format also
> changes stored previews and the API output; treat it as a separate decision.

**Caveat:** The preview is generated on demand (`ensure_preview`) when missing; first
requests after indexing also pay CPU time for Pillow scaling/encoding on the Pi. The
sample image was a detailed photo, so byte sizes vary widely.

---

## P9 — Dynamic HTML lacks caching validators; static caching is good

**Pages/endpoints:** all HTML pages; `/static/*`; image endpoints.

**Measured evidence:**
- HTML responses have no `Cache-Control`, `ETag` or `Last-Modified`; they do carry
  `Vary: Cookie` and the security headers. Every navigation re-downloads full HTML
  (5–75 KB uncompressed).
- Static files have `Cache-Control: public, max-age=604800`, `ETag`, `Last-Modified`
  and versioned URLs `/static/app.css?v=0.3.3` etc. (correct setup for long-lived cache
  invalidation).
- Raster preview endpoints return `Cache-Control: private, max-age=86400` plus
  `ETag`/`Last-Modified`; SSE returns `no-store`; `/api/v1/*` JSON has no cache headers.
- Remote cached `/original` is streamed via `StreamingResponse` with chunked encoding
  and no `Content-Length`, `ETag`, `Last-Modified` or `Accept-Ranges` (observed on a
  remote picture). Clicking the original download cannot be resumed/cached like the
  previews.

**Cause:** Only static files set caching headers; `render()` returns a plain
`TemplateResponse`; the remote-original branch streams from the cache.

**Recommendation / opportunity:** Add `ETag`/`Last-Modified` (or short `Cache-Control:
private, no-cache` with validators) to HTML pages where content is mostly stable
(Settings, Help, API, static forms) so conditional GETs can answer 304; keep the live
view and status pages no-cache or rely on SSE. Add validators/length where possible for
remote originals (or document that they stream from the source).

> **Maintainer note:** the HTML depends on the session (access level), the language
> cookie and the current state (saved banners, sync status). An ETag must cover all of
> them, and responses must stay `private`; a shared or stale page after a save is worse
> than the bytes saved.

**Caveat:** In this Playwright setup with certificate errors ignored, repeated page
loads in one context still reported transfer sizes for CSS/JS despite the cacheable
headers; automation handling of TLS errors may bypass / disable the HTTP cache, so the
observed repeat-load static bytes overstate what a normally trusted exception behaves
like. A real browser accepting the certificate should use `max-age=604800`; the headers
themselves are correct.

---

## P10 — Progress bar updates width 4 times per second (minor)

**Page:** `/` (`app.js` `startProgress`).

**Measured evidence / code:** `progressTimer = setInterval(tick, 250)` is started on load
and after every live refresh; each tick sets `fill.style.width = "...%"` and updates
`aria-valuenow`. CSS also has `transition: width .25s linear`. No long tasks were
observed on the local renderer; this is minor, but width animation triggers layout/paint
rather than compositor-only work.

**Recommendation / opportunity:** Drive the bar with `transform: scaleX()` updated via
`requestAnimationFrame` (or CSS animation with a duration equal to `data-total`), and
avoid updating `aria-valuenow` more than once per second.

**Caveat:** Measurement impact is small on desktop and likely negligible on modern
phones; the main value is battery/CPU frugality and smoother animation on low-end
devices.

---

## Other observations / non-findings

- No render-blocking JS: `theme.js` (766 B) intentionally runs synchronously in `<head>`
  to set the theme before paint; `app.js` (25,990 B) is deferred. CSS is the only
  render-blocking resource (27,883 B uncompressed; ~7 KB gzipped).
- Layout stability is good: fixed frame aspect ratio, recent list width/height attributes
  and grid `aspect-ratio` kept CLS ≤0.0002 in tested pages.
- The System page renderer (local Chromium) showed no long tasks >50 ms despite 1,948
  DOM nodes; the observed slowness is server/network-side on the Pi, not client script
  execution.
- API GETs are small except `/api/v1/images/recent?limit=24` (15.8 KB JSON); neither has
  cache headers or compression. SSE keepalive is compact (`: keepalive` every 15 s).
- Local frame pictures use `/medium` 960 px for a 603×339 display slot (1.6× CSS size),
  a reasonable choice; `/small` 160 px for 72 px recent items is appropriate.
- On the frame, HTTPS is HTTP/1.1 only (no ALPN h2 agreement) and TLS handshakes varied
  from ~0.25 s to several seconds under load. Adding HTTP/2 was not evaluated; it would
  reduce connection/handshake count for the 25+ assets of the live view but is a larger
  server/packaging change than the findings above.
