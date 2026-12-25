# AGENTS.md

Instructions for coding agents working on pishow. This file is the single source of
truth; `CLAUDE.md` only points here. Keep it current: when a command, an invariant or a
convention changes, change it here in the same commit.

Follows the reschcloud project standard 1.8
(<https://github.com/reschcloud/project-template/blob/main/STANDARD.md>).

## Overview

pishow turns any Raspberry Pi with an HDMI display into a digital photo frame: it shows
pictures from local folders and from Nextcloud/WebDAV, SFTP and SMB (synchronized into a
local copy), overlays their metadata, and offers a web interface and a REST API to
configure it and to control the slideshow (previous/next, pause, display on/off, shutdown).
It is for households and anyone who wants a frame that keeps running without attention.

Stack: Python ≥ 3.11 · pygame/SDL2 on DRM/KMS (no desktop, no browser) · Pillow ·
Starlette + uvicorn + Jinja2 · SQLite (WAL) · rclone · systemd · POSIX `install.sh`.

## Commands

```sh
# setup (development machine; pygame comes from pip here, from apt on the Pi)
python3 -m venv .venv && .venv/bin/pip install -e '.[dev,display]'

# verify: run all of these before finishing a change
.venv/bin/pytest -q
.venv/bin/ruff check src tests tools
shellcheck -s sh -S warning install.sh scripts/*.sh src/pishow/sbin/pishow-wifi src/pishow/sbin/pishow-usb
reuse lint

# run locally (two terminals; PISHOW_SOCKET keeps the socket path under 107 bytes)
export PISHOW_CONFIG_DIR=$PWD/data/etc PISHOW_DATA_DIR=$PWD/data/var \
       PISHOW_PORT=8080 PISHOW_SOCKET=/tmp/pishow-dev.sock
.venv/bin/pishow passwd --generate         # admin password for http://localhost:8080
.venv/bin/pishow server
PISHOW_WINDOWED=1 .venv/bin/pishow display # window instead of KMS; ←/→/space control it

# on a Pi, from a checkout (installs exactly like a release)
sudo sh install.sh --source .

# icons: after adding one to src/pishow/server/icons.py
curl -sL https://registry.npmjs.org/@mdi/svg/-/svg-7.4.47.tgz | tar xz && python tools/mdi_icons.py package

# app icons (PNG for the web app): after changing static/favicon.svg
.venv/bin/python tools/app_icons.py

# overlay fonts: after adding or replacing one in src/pishow/server/static/fonts/<id>/
.venv/bin/pip install fonttools && .venv/bin/python tools/fonts.py

# release (see "Release")
./scripts/release.sh X.Y.Z

# GitHub settings: Dependabot alerts and security updates, secret scanning and push
# protection must be on (--check to verify)
./scripts/github-settings.sh
```

## Architecture

Two systemd services run as the user `pishow` and share files, not memory (ADR 0008):

- **pishow-display** (`src/pishow/display/`): owns pygame and the screen. `screen.py`
  finds the DRM card with a connected output in `/sys/class/drm` and opens SDL's
  `kmsdrm` driver on it. `app.py` is a single-threaded loop: commands from the IPC thread
  arrive through a queue; a one-thread executor decodes and lays out the next picture
  (`imaging.py`) and renders the overlay text with Pillow (`render.py`) ahead of time,
  in DejaVu Sans or one of the shipped OFL fonts in `server/static/fonts` (ADR 0034);
  font and text size are settings of the screen for the picture info and the info cards;
  each element has its own bold switch (ADR 0087), one edge distance and a content and a
  box opacity (ADR 0075).
  It also does the weekly on/off schedule (`schedule.py`, one line per day, ADR 0072), night
  dimming (`dim_*`, ADR 0044), temporary ad-hoc modes (ADR 0047), suspend while the screen is off on the Pi 5
  (`schedule.sleep_seconds_week`, `pishow-sleep`, ADR 0011), HDMI-CEC/DPMS (`system.py`), hotplug (re-opens the
  screen when `/sys/class/drm/*/status` changes) and writes `history`. A touchscreen
  changes the picture (`touch.py`: tap a half or swipe; arrow at once, dead time until the
  change, ADR 0085).
- **pishow-server** (`src/pishow/server/`): Starlette app on two listeners in one
  process, each one dual-stack IPv6/IPv4 socket (`listen`, ADR 0029): HTTP (`PISHOW_PORT`, live view and API without token; admin pages redirect to HTTPS, ADR 0053) and HTTPS (`PISHOW_HTTPS_PORT`,
  self-signed certificate from `tls.py` via the `openssl` command, or an uploaded one,
  ADR 0019). `GET /api/v1/events` (server-sent events) drives the live view; one shared
  poller (`api.StatusHub`) keeps one waiting `status` request (long polling, ADR 0031) to
  the display for all open streams. Text answers are
  gzip-compressed (`GZipMiddleware`; safe only with the `SameSite=strict` session cookie). `core.py` holds config,
  database, `Indexer` and `SyncManager`; `api.py` is `/api/v1` (see `docs/api.md`),
  `web.py` the HTML pages (live view `/`, settings `/settings/*`), `forms.py`
  generates settings forms from the config dataclasses.
- **Places from GPS** (`geo.py`, ADR 0025): the server fills `geo_place`/`geo_country`
  after each scan from the shipped GeoNames extract `geodata/places.tsv` (built by
  `tools/geonames.py`); `{place}` uses it when the picture names no place.
- **Map in the corner** (`geomap.py`, ADR 0056): the display draws the country of a
  picture with its GPS point from `geodata/shapes.tsv` (Natural Earth, built by
  `tools/countries.py`). Fixed places: text bottom left, map or QR code
  (`overlay.corner`) bottom right, ad-hoc badge top left; only distances are settings.
- **Info cards** (`infocards.py`, `queries.py`, ADR 0059): the top-right corner shows
  the first card of `config.cards` whose schedule is on. Its text is Markdown with Jinja
  templates over `config.queries` (GET requests like REST sensors of Home Assistant,
  secrets in `credentials.toml`). The server's thread `queries.Queries` asks them, renders
  the card in Jinja's sandbox and writes `card.json`; the display draws it
  (`render.card_box`). Pages in `server/cards_web.py`, a menu item of their own; the
  schedules of all cards are one timeline form on `/settings/cards` (ADR 0072).
- **Web app** (`server/pwa.py`, ADR 0066–0068, 0070, 0071; PNG icons only): `/manifest.webmanifest`, the service
  worker `/sw.js` (keeps only versioned static files and `/offline`, never pages,
  pictures or the API; registered only with a trusted certificate, `data-sw`; else
  `/sw.js` is `sw-off.js`, which removes itself, ADR 0070) and PNG icons from `tools/app_icons.py`. No zoom on phones:
  viewport tag, `touch-action`, `overflow-x: clip`, iOS gesture events in `app.js`.
- **Live view copy** (`screenshot.py`, ADR 0061): after each picture the display writes a
  960 px copy of the screen with its overlays (`screen.jpg`, in memory, ADR 0069), without the covered edges; `/api/v1/images/{id}/screen`
  serves it to the live view.
- **Help for queries** (`/help/queries`, `server/templates/help_queries.html`): long help,
  the examples of `cards_web.EXAMPLES` (`/settings/queries/new?example=…` fills them in)
  and a text for an AI model; texts in the locale keys `qhelp_*` and `qx_*`.
- **Notifications** (`notify.py`, ADR 0023): Telegram messages on state changes (source
  fails/works again, card almost full, display down, automatic update starts, update
  result) in two lines (ADR 0083): app name and frame name (`system.name`, else the host
  name), then the message; sender and watcher threads in the server, token in `credentials.toml`.
  `notify.Uploads` polls photos sent to the bot from the configured chats and stores
  them as uploads (ADR 0045).
- **Performance figures** (`stats.py`, ADR 0028): the server samples CPU, memory,
  temperature, card use, cache size and bytes written every 5 minutes into `stats` (the
  SD wear indicator leaves out what the cache grew by, ADR 0077); every load from a
  picture source adds a row to `loads`; 31 days are kept. `server/charts.py` turns them
  into SVG geometry for Settings › System (no script, strict CSP).
- **Link between them**: `ipc.py`, one JSON line per request over the Unix socket
  `/var/lib/pishow/display.sock`. The server never draws; the display never serves HTTP.
- **Data**: `config.toml` (`config.py`, dataclasses, tolerant loading) and
  `credentials.toml` (`credentials.py`, mode 0600) in `/etc/pishow`; SQLite
  (`db.py`: `images`, `history`, `sync_runs`, `stats`, `loads`), thumbnails, synchronized copies and the
  generated `rclone.conf` in `/var/lib/pishow`. Settings › System downloads and restores
  the configuration as a JSON backup, plain without secrets or encrypted with them
  (`backup.py`, ADR 0037); the session key never leaves the frame.
- **First start / uploads**: `uploads.py` stores uploads in `/var/lib/pishow/uploads`
  (source `uploads`); the page `/settings/sources/uploads` uploads, pages through and
  deletes them and holds the settings of that source. At the very first start (no `config.toml` yet) it copies the shipped
  pictures (`src/pishow/samples/`) there and creates the source `uploads` enabled (both
  processes call `uploads.seed` before reading the config). The source `uploads` cannot be deleted;
  `Core.save_config` keeps it in every configuration (`uploads.keep_source`, ADR 0064).
- **Sources** (`sources/`): local folders are indexed in place. Remote folders
  (`cache.CACHED_TYPES`) are only listed (`rclone lsjson`); `cache.py` loads a picture
  with `rclone cat` when it is needed (the display prepares the next one and loads 2 more
  ahead), reads its metadata from the original and keeps a copy scaled to the screen by
  default (ADR 0021; scaling off and JPEG quality are `system.cache_scale` and
  `system.cache_jpeg_quality`, ADR 0041) in a cache with a size limit, oldest loaded first
  out, on the card or
  a USB drive (`system.cache_dir`, ADR 0018; `usb.py` and the root helper `pishow-usb` set
  up a USB drive as cache drive, mounted by label at `/media/pishow-cache`, ADR 0024;
  `usb.Keeper` mounts it again when it is plugged in but not mounted, ADR 0036).
  `sources/gallery.py` adds Immich and PhotoPrism as cached sources over their HTTP API
  (ADR 0046); they are skipped by rclone config. `sources/webcams.py` reads the lists of
  eleven public webcam directories (source type `webcams`, ADR 0081): one row per camera,
  each picture loaded fresh shortly before its turn like a picture address
  (`Source.live`, `cache._fetch_fresh`; its copy only in memory, `cache.live_path`,
  ADR 0082), with the credit of the directory always on screen
  and never cut; the spotlight “Webcams” shows them. The source is the truth: every listing is
  applied fully, a picture the source no longer has leaves the frame (ADR 0022). A Nextcloud share
  link (`nextcloud_share`) becomes a WebDAV remote on `public.php/webdav` with the token
  as user (ADR 0013). `DOWNLOAD_TYPES` (Dropbox links) are fetched by
  `sources/download.py` instead of rclone, inside the same sync job (ADR 0015). A picture
  address (`image_url`, `ON_DEMAND_TYPES`) is never synced: it has one row, and
  `cache.fetch` asks the address (ETag/date) when the display prepares it, 10 s before its
  turn (ADR 0033); `Source.verify_tls` can disable certificate checks for it (ADR 0048). The largest file the frame loads is `system.max_file_mb`. `min_rating` per source filters the slideshow (`load_candidates`). `Source.enabled` is the only
  switch of a source, set by the check boxes under Settings › Slideshow; a source that is
  off is not synced and keeps its rows (ADR 0032). `sync.py` runs one
  job at a time in a thread, then re-indexes; the display notices index changes itself
  (polls a count/max signature every 30 s).
- **Playlist** (`playlist.py`): pure logic, browser-like back/forward history; the
  slideshow always shuffles (ADR 0073), every image once per round; the other orders run
  only as a spotlight. `slideshow.weighted` (mix `"weights"`) picks the source by weight first,
  `every_n` brings a single-picture source's picture after N others; sources with several
  pictures do not have this option (ADR 0040). `peek_ahead` reserves the
  picks that `next` returns (ADR 0017; `peek_next` is its first one). `long_unseen` sorts by the last showing from
  `history` (ADR 0043). `slideshow.duplicates` collapses pictures with equal or similar
  `images.fingerprint` (ADR 0042). `slideshow.fit = "matching"` keeps only pictures in the
  orientation of the screen and square ones (`load_candidates(orientation=…)`, ADR 0065). `Playlist.set_adhoc` temporarily overrides the order and
  filters favorites or `rating >= 4`; the display expires it after the chosen minutes
  (ADR 0047; called “Spotlight” in the interface, ADR 0073). Favorites and new pictures
  (`added_at` within 30 days) come `config.BOOST` = 4 times as often when their switch is on,
  from a bag of their own (ADR 0027, 0073). "Hide" puts the
  path of a picture into the word filter `slideshow.exclude` (ADR 0035); picture
  addresses (`image_url`) are exempt from hiding and the word filter (ADR 0038). Live
  pictures (`Source.live`: webcams, picture addresses) come in no spotlight but "Webcams",
  are never boosted and take no heart and no "Hide" (ADR 0086). "Around this time of year"
  takes only pictures at least 350 days old (ADR 0089).
- **Install** (`install.sh`): apt packages (checked with `dpkg-query`; apt runs only for
  missing ones, `--no-upgrade`, so an update never waits for OS package upgrades), venv
  with `--system-site-packages` in
  `/opt/pishow/releases/<version>-<stamp>`, symlink `/opt/pishow/current`, units, sudoers
  rule for poweroff/reboot, for `/usr/local/sbin/pishow-auto-updates on|off`
  (unattended-upgrades, ADR 0009) and for starting `pishow-update.service` (self-update:
  `/usr/local/sbin/pishow-self-update` runs the latest `install.sh --unattended`, which
  rolls back if the new version does not answer; `selfupdate.py` starts it by hand or in
  the time window, ADR 0010), for `pishow-wifi scan|connect|add|order|forget|fallback on|off` (up to 3 networks,
  ADR 0020)
  (`wifi.py`, plus `pishow-wifi.timer` running `pishow-wifi auto`, ADR 0016), udev rule for fb blanking, and the boot-time password
  reset from `pishow-password.txt` on the boot partition (ADR 0003, 0006).
  The service environment is root-owned `/etc/pishow.env` (ADR 0039), separate from
  application files.

## Invariants and pitfalls

- Nothing on the Pi may need a compiler: Pillow, pygame and Jinja2 come from apt; every
  pip dependency must be pure Python (pinned in `deploy/requirements.txt`). Do not add
  pydantic, FastAPI, numpy or anything with a Rust/C extension (ADR 0006).
- Code must run on Python 3.11 (Debian bookworm) and with Pillow 9.4 / pygame 2.1 (apt
  versions): no `ExifTags.IFD`, no `ImageFont.load_default(size=…)` without fallback.
- Memory (ADR 0088, 0090): decode whole pictures only with the functions of `imaging.py`.
  They let one thread of both processes decode at a time (`_alone`), shrink a large picture
  before anything copies it (`_shrunk`; HEIC and PNG have no `draft`, a phone JPEG can be
  "MPO": use `JPEG_FORMATS`; a progressive JPEG is
  held in full size despite it, `_held`) and raise `LowMemory`
  when it does not fit now: the picture is skipped, never marked broken. Web requests that
  load or scale pictures wait at `Core.load_work` and `Core.preview_work`.
- Do not use `pygame.font`; some builds lack SDL_ttf. Text is drawn with Pillow.
- Only the display process imports pygame, and only inside functions that run after
  `Screen.open`, so that the server and the tests work without it.
- A bad config value must never stop the frame: `config.load` falls back to defaults;
  only the API/forms use `strict=True`.
- A missing source folder (unmounted disk) keeps its rows; files that vanish *during*
  display are skipped, not marked broken. Only decode errors mark an image `broken`.
- Sources are read only: rclone gets only `sync`/`copy` from the remote to the Pi,
  `lsf`, `lsjson` and `cat`; never a command that writes to the remote. Immich and
  PhotoPrism API access uses only list/download requests (ADR 0046). Webcam directories:
  only directories whose operators publish on purpose, only list and picture requests,
  and their credit always on screen (ADR 0081).
- Listings of remote folders are applied fully, also when they remove most pictures
  (ADR 0022); only a source that does not answer or answers with an error keeps its rows.
  A load fails as offline only when it sends no data for 45 s; a transfer that is
  still running after `cache.TRANSFER_LIMIT_S` skips only that picture (ADR 0058). The
  source counts as offline only after two such failures in a row; one success ends it
  (`SourceHealth`, ADR 0060).
  Deleting a source always deletes its copy or cached pictures. The cache counts a drive
  folder only if it is on another file system than the data folder (an unmounted stick
  must not fill the card).
- Spare the SD card (ADR 0069): files that live only seconds (originals being scaled,
  the live view copy) go to `cache.scratch_dir` (`/dev/shm`), without `fsync`; nothing
  that repeats every picture or every few minutes may rewrite many rows or whole files
  on the card. An unchanged scan writes nothing.
- `indexer.META_REV`: raise it when `read_metadata` learns a new field; rows with an older
  revision are read again at the next scan (cached remote pictures: at the next loading)
  without dropping their previews.
- SFTP: every rclone call for an `sftp` source needs `hostkeys.ensure` before it; the host
  keys are stored at the first connection in `known_hosts/` and only an admin can drop
  them (ADR 0084).
- Mirror syncs of copies (Dropbox links) pass `--max-delete` (half the
  local files, at least 20) so that a wrong path cannot wipe them.
- Schedules (`display.schedule`, `Card.schedule`) use the week text of `schedule.py`
  (ADR 0072). The timeline in `app.js` (`weekParse`, `weekFormat`) must read and write
  exactly what `schedule.parse_week` and `schedule.format_week` do.
- The display time has a fixed minimum of 15 s (`config.MIN_INTERVAL_S`, ADR 0021); do not
  make it a setting. Fixed too (ADR 0073): the shuffle, the cross-fade of
  `config.FADE_S` = 3 s (0.5 s after a touch, ADR 0085), the boost of 4× and 10 pictures in the live view list (ADR 0091); and the
  start screen for `config.STARTUP_INFO_S` = 15 s (ADR 0075).
- Factory reset (ADR 0074): the server only writes the mark `factory.MARK` and restarts;
  `factory.apply_pending` must run in both processes before anything opens the database or
  reads the configuration (server: also before `tls.ensure`). The reset needs a settings
  backup of the same session within `factory.BACKUP_VALID_S`.
- SDL's kmsdrm driver needs Mesa EGL/GBM, `libGL.so.1` (its default renderer) and the
  vc4/v3d DRI driver; Pi OS Lite has none of them, so `install.sh` installs them and
  `screen.gl_problems` reports what is missing. Without them the screen stays black or on
  the console. The whole screen is one GPU texture: modes above 2048 px (vc4 alone,
  Pi 1–3/Zero) or 4096 px (v3d, Pi 4/5) are replaced by a smaller one (`fit_mode`).
- Read shipped package files (templates, static, locales, geodata, samples) only through
  `paths.PACKAGE_DIR`, which resolves `/opt/pishow/current` once at start: the installer
  switches that link before it restarts the services.
- The display socket path must stay below 107 bytes (`PISHOW_SOCKET` overrides it).
- Root actions go only through fixed commands in the sudoers rule (`systemctl
  poweroff|reboot`, `pishow-auto-updates on|off`, `systemctl start --no-block
  pishow-update.service`, `pishow-sleep SECONDS`, `pishow-wifi …`, `pishow-usb format DISK|eject|mount`);
  a helper that takes an argument
  validates it itself (only digits, a fixed range). Never let the pishow user write files
  that root reads as configuration (apt, systemd, sudoers).
- HTTPS for the admin pages when the server has it (ADR 0019, 0053): `Guard` answers
  HTTP GET/HEAD to `/settings…`, `/login`, `/logout`, `/setup` (`app.SECURE_PATHS`) with
  308 to HTTPS and other methods with 403. The live view, picture pages, help, static
  files and the API without a token also answer over HTTP at the `companion.level`; admin rights never count over HTTP (cookie `https_only`, token over HTTP → 403).
  A new admin page goes under `/settings`. HTTPS sends `Strict-Transport-Security:
  max-age=0`. The on-screen QR code points to HTTP with the IP address
  (`overlay.qr_text` overrides it).
- WLAN (ADR 0016): every change goes through the root helper `src/pishow/sbin/pishow-wifi`
  (copied to `/usr/local/sbin`, fixed sudoers lines, secrets on stdin). It writes only in
  the root-owned `/var/lib/pishow-wifi`; pishow reads `/var/lib/pishow-wifi/public` and
  never writes there. The display shows the setup screen while `public/ap` is active.
- POST/PUT from browsers must be same-origin (`Guard` in `server/app.py`); scripts use
  `Authorization: Bearer <token>` (= admin). Live-view access without sign-in follows
  the switch `companion.public` (`Companion.level`: `control` or `off`, ADR 0073);
  shutdown and settings always need admin.
- Admin cookies are bound to a credential revision. Setting, resetting or restoring the
  admin password revokes other sessions. Sign-in and setup accept only bounded URL-encoded
  forms; run password checks outside the event loop.
- Build a settings edit against a fresh `Core.config()` snapshot and pass it as `base`
  to `save_config`; a stale snapshot is refused rather than overwriting another edit.
- Password managers react only to the sign-in fields (`/login`, `/setup`, the password
  change): every other form gets `{{ no_pm }}`, every other input `{{ no_pm_input }}`
  (`server/common.py`; checked by `tests/test_server.py`). This includes Keeper's CSS class
  `keeper-ignore`; JavaScript-created inputs need the same attributes. `type="password"`
  only there: managers ignore those attributes for password fields, so other secrets
  (source and WLAN passwords, tokens) are text fields with `class="secret keeper-ignore"`
  and `{{ secret_input }}`.
- Templates of info cards and queries run only in Jinja's `SandboxedEnvironment`, in the
  server, never in the display loop; values of a query go into a card escaped
  (`infocards.escape_md`). Queries are GET only; never log or show an address with its
  secret filled in (ADR 0059).
- Strict CSP: no inline scripts or `style` attributes in templates; JS goes into
  `static/app.js`, which only enhances pages that also work without it.
- Forms that change something and reload the page answer a successful POST with a redirect
  (303, the result as `?msg=…`), so that reloading the page does not repeat the action.
- Settings pages stay short: the help of a field or card is an "i" (`m.info` in
  `_macros.html`: tooltip, link to the topic of `/help`), not a paragraph. A save button
  has `data-save` (app.js turns it on only with a change; `data-save="unsaved"` for a
  form filled in but not saved yet, such as an example) and keeps its row at the bottom of
  the window while there are changes (`.save-dock`, sticky inside its form); a success message has
  `data-flash` (app.js shows it as a toast and keeps the scroll position). Actions that
  change the device state (restart, shut down, self-update) count down 10 s with a cancel
  (`data-countdown`); actions that destroy data are `danger` and ask, naming the object.
  Button emphasis, words and one icon per action follow ADR 0057.
- The language is one setting (`system.language`) for the web interface and the screen;
  the color scheme stays in each browser (`localStorage`).
- The help page (`/help`) is the `help` list in both locales: the same topic ids and links
  in the same order (checked by `tests/test_misc.py`). A new setting gets a line there.
- Percent values are whole numbers (`*_pct` fields), except text sizes and the covered
  edges (steps of 0.1, ADR 0062); the unit comes from the field name suffix
  (`forms.UNITS`) and is not part of the label.
- Every UI text exists in `locales/de.json` and `locales/en.json`
  (`tests/test_misc.py` checks the keys). Labels of config fields follow
  `f_<section>_<field>`, help `h_<section>_<field>`, options `o_<field>_<value>`; texts
  of forms built by hand use the prefix of their page (`wifi_`, `cert_`, `week_`).
  Running text writes time units out ("10 seconds", "10 Sekunden").

## Tests

`pytest` covers config loading, metadata (EXIF/XMP), imaging, indexer, playlist, overlay
formatting, schedule, rclone command building, the server (auth levels, CSRF guard,
forms, API, images) with Starlette's TestClient, and the display loop with SDL's `dummy`
video driver (skipped if pygame is missing). Not covered automatically: real KMS output,
HDMI-CEC, DPMS, rclone against real servers, `install.sh` (test it on a Pi with
`sudo sh install.sh --source .` – Pi Zero 2 W, 3, 4 and 5 before a release, following
[`docs/hardware-test.md`](docs/hardware-test.md)).

## Release

- Write `docs/release-notes/vX.Y.Z.md` first (user's point of view, section
  `## Upgrade notes`, "None." if there are none; it ends with the mandatory `## Update`
  section from the template), then run `./scripts/release.sh X.Y.Z`.
  It sets `VERSION` in `src/pishow/version.py` and `FALLBACK_VERSION` in `install.sh`.
- The tag starts `.github/workflows/release.yml`; it builds the wheel and attaches it with
  `install.sh` and `deploy/requirements.txt`, and publishes the GitHub release after them,
  because the update check and `install.sh` trust `releases/latest`.
- Asset names: `install.sh` and `requirements.txt` fixed, the wheel
  `pishow-X.Y.Z-py3-none-any.whl` (install.sh builds that name from the version).
- Changes to the units, the env file or the sudoers/udev rules that need action from
  operators go into the upgrade notes.
- Older installations update themselves by running the newest `install.sh
  --unattended` (ADR 0010): keep that option working (no questions, exit 3 after a
  rollback, nonzero on failure). Updates start at `MIN_UPDATE_FROM` in `install.sh`
  (0.23.0, ADR 0080); `config.load` reads only the keys of the current release. A renamed
  setting needs a new ADR that raises `MIN_UPDATE_FROM`, or a conversion in `config.load`.

## Architecture decisions

ADRs live in [`docs/adr/`](docs/adr/README.md), template `docs/adr/template.md`.

- Write an ADR when there were real alternatives or the reason is not obvious from the
  code. Add it to the index in the same commit.
- Accepted ADRs are not rewritten. A changed decision gets a new ADR; the old one gets
  `Status: superseded by NNNN`.
- Read the ADRs that touch an area before changing it.

## Conventions

- Language: code, comments, commit messages, this file and ADRs in English; UI in German
  and English (keep both dictionaries in sync); README and release notes in English.
- UI texts follow ASD-STE100 (English) and the tekom rules for rule-based writing
  (German): instructions imperative / infinitive, no "please"/"bitte", active voice,
  one instruction per sentence, at most 20 words per instruction and 25 per description,
  numbers as digits with unit, one term per thing. Fixed terms (EN – DE): frame –
  Bilderrahmen; screen – Bildschirm; picture – Bild; picture source – Bildquelle; live
  view – Live-Ansicht; picture info – Bildinfo; sync – Abgleich; cache – Cache;
  setup network – Einrichtungsnetz; sign in – anmelden; shut down – ausschalten; switch
  on/off (screen) – ein-/ausschalten.
<!-- REUSE-IgnoreStart -->
- Every new source file starts with
  `SPDX-FileCopyrightText: 2026 Michael Resch` and
  `SPDX-License-Identifier: EUPL-1.2`. Documentation (`*.md`), templates and files without
  comment syntax are covered by `REUSE.toml`.
<!-- REUSE-IgnoreEnd -->
- The repository is public: no absolute or personal paths, user, host or server names in
  tracked files. Local notes go into `CLAUDE.local.md` (ignored by Git).
- New shipped third-party code (vendored library, font, data set, icon) goes into
  `THIRD_PARTY_NOTICES.md` with version, license and location of the license text.
- UI follows the shared design principles (ADR 0005) with the accent British racing green
  (ADR 0012); new colors need a token for both themes.
- The browser loads nothing from third parties; the server fetches only what it needs and
  sends nothing that identifies the installation (exceptions: Telegram messages and the
  queries of the info cards, only after the admin set them up, ADR 0023, 0059). The bot token is never logged, rendered or
  returned; error texts show only the HTTP status or the exception type.
- Never commit `.env` or other secrets (API keys, tokens, passwords, private keys,
  certificates), files from `data/` or `backups/`, or real personal data or photos. Use
  generated test images.
- Do not change behavior described in an accepted ADR without writing a new ADR.
