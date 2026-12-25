# REST API

Base: `https://<pi>/api/v1`, or `http://<pi>/api/v1` for the levels view and control
(ADR 0053; only the admin pages move to HTTPS). All answers are JSON unless noted. Settings › System › API shows the token and lists the most used commands ready to copy.

## Authentication

| Level | How | Allows |
|---|---|---|
| admin | header `Authorization: Bearer <token>` (Settings › System › API, or `sudo pishow token`), or a signed-in browser session | everything |
| control | without sign-in, if Settings › System › "Live view without sign-in" is on (default) | view + slideshow and display control |
| view | without sign-in, if that setting is "View pictures" | reading status and images |

The levels view and control (without a token) also work over HTTP. The token and the
browser session work only over HTTPS; a token sent over HTTP is refused with 403. The Pi's certificate is
self-signed, so use `curl -k` or pass the certificate with `--cacert` (fingerprint under
Settings › System), or upload your own certificate there. When HTTPS is switched off
(`PISHOW_HTTPS_PORT=0`, or no `openssl`), everything works over HTTP.

```sh
curl -k -X POST -H "Authorization: Bearer $TOKEN" https://pishow.local/api/v1/slideshow/next
curl -k -X POST https://pishow.local/api/v1/slideshow/next  # without token: needs the level control
```

A wrong token answers `401`. Browser requests that change something must come from the
same origin (`Origin: null` counts as another origin); requests with a token are not
checked for that. The control routes (`/slideshow/*`, `/display/*`, `/images/{id}`)
take bodies of at most 16 KB with a `Content-Length`; others get `413`.

## Status and live updates

| Method | Path | Level | Answer |
|---|---|---|---|
| GET | `/status` | view | `version`, `name` (of this frame: setting or host name), `display` (see below), `image` (the picture on screen, like `/images/{id}`), `sync.running` (source id or null), `index` |
| GET | `/events` | view | Server-sent events: `event: status` with the same body as `/status`, within about 0.5 s whenever picture, pause, display power, sync state or reachability of a source change (`retry: 2000`); the event `id` is a short name of that state |
| GET | `/cards/active` | view | the info card on the screen (ADR 0059): `id`, `name` (null: none), `text` (Markdown with the values filled in), `html` (the same, escaped HTML) |
| GET | `/healthz` (no prefix) | – | `{"ok": true}` when the server runs |

`display`: `ok` (false: the display process does not answer), `image_id`, `shown_at`
(UTC), `paused`, `display_on`, `manual` (null: follows the schedule; true/false: switched
by hand), `seconds_left`, `interval_s`, `image_count`, `can_go_back`, `next_image_id`,
`previous_image_id` (where "previous" goes; null at the start of the history),
`power_pending` (a switch waits for the end of the dead time), `power_ready_in` (seconds
until the screen can switch again), `power_settle_s` (the whole dead time, 8), `offline_sources` (ids of sources that
failed twice in a row and get no new loads for 5 minutes), `offline_details` (`id`,
`error`, `since` of each of them, ADR 0060), `adhoc` (temporary live-mode id or null), `adhoc_left`
(seconds until it ends), `adhoc_minutes` (its whole length), `adhoc_seq` (counts the
spotlights started, so that a client notices a new one of the same mode), `web_url` (the
address that the QR code holds by default), `screen` (`width`, `height`, `driver`, `output`, `open`).

## Control

| Method | Path | Level | Effect |
|---|---|---|---|
| POST | `/slideshow/next` | control | next picture |
| POST | `/slideshow/previous` | control | previous picture (history of this session) |
| POST | `/slideshow/pause` · `/slideshow/resume` · `/slideshow/toggle` | control | pause / resume |
| POST | `/slideshow/show` with `{"id": 123}` | control | show this picture now |
| POST | `/display/on` · `/display/off` | control | switch the display (HDMI-CEC and DPMS); lasts until the next scheduled switching time |
| POST | `/display/auto` | control | follow the schedule again |

Answers `{"ok": true}`, or `503` when the display process is not running.

## Pictures

| Method | Path | Level | Answer |
|---|---|---|---|
| GET | `/images/recent?limit=N` | view | `{"images": [...]}`: the last N different pictures shown, newest first, each with `shown_at` and `adhoc` (selected by a spotlight) |
| GET | `/images/{id}` | view | `id`, `source_id`, `relpath`, `taken_at`, `width`, `height`, `camera`, `artist`, `lens`, `exposure_time`, `f_number`, `iso`, `focal_length`, `gps_lat`, `gps_lon`, `title`, `description`, `keywords` (list), `rating`, `place`, `favorite`, `hidden`, `urls` |
| PATCH | `/images/{id}` | control | `{"favorite": true}` and/or `{"hidden": true}` (or `false`): favorites come more often in shuffle; `hidden` adds the picture's path to the word filter `slideshow.exclude` (or removes it), and such pictures are never shown; pictures of webcam directories and picture addresses (`webcams`, `image_url`) take neither and answer `409` (`not_markable`); answers the picture |
| DELETE | `/images/{id}` | admin | delete an uploaded picture (file, previews, index); `409` for pictures of other sources |
| GET | `/images/{id}/thumb` | view | JPEG, at most 480 px |
| GET | `/images/{id}/preview` | view | JPEG, at most 1600 px |
| GET | `/images/{id}/medium` | view | JPEG, at most 960 px (live view) |
| GET | `/images/{id}/small` | view | JPEG, at most 160 px (lists) |
| GET | `/images/{id}/screen` | view | JPEG, at most 960 px: the screen with picture info, map or QR code, badge and info card while it shows this picture; else as `medium` (ADR 0061) |
| GET | `/images/{id}/original` | view | the original file |

## Administration

| Method | Path | Level | Effect |
|---|---|---|---|
| GET | `/config` | admin | the whole configuration (without passwords) |
| PUT | `/config` | admin | replace keys of the given sections, e.g. `{"slideshow": {"interval_s": 60}}`; lists (`sources`, `cards`, `queries`) are replaced as a whole; `422` with `field` and `error` for invalid values. Secrets of queries are set only in the web interface |
| GET | `/sources` | admin | sources with picture counts and the last sync; `enabled`: the slideshow shows the source and the frame syncs it (Settings › Slideshow) |
| GET | `/sources/{id}/sync` | admin | `syncing` (runs or is about to start), `last_sync` (as in `/sources`) and `log` (last lines of the last or running sync) |
| POST | `/sources/{id}/sync` | admin | synchronize (remote) or re-read (local) now |
| POST | `/index/rescan` | admin | re-read all sources |
| POST | `/images` | admin | upload pictures: `multipart/form-data`, field `files` (repeatable, up to 200); answers `saved` (stored names) and `rejected` (`name`, `error`: `type`, `too_big`, `disk_full`, `not_image`); `422` if nothing was kept. They go into the source `uploads`; if the source does not exist, it is created and switched on |
| GET | `/system` | admin | model, addresses, CPU temperature, storage, memory, clock state, `auto_updates` (`available`, `enabled`, `last_run`), `self_update` (as below) |
| POST | `/system/auto-updates/on` · `/system/auto-updates/off` | admin | switch the automatic security updates of the OS (unattended-upgrades); answers the new state, `503` if not installed with install.sh |
| GET | `/system/update` | admin | pishow's own update: `version`, `latest` (newer release or `null`), `available` (installed with install.sh), `running`, `last_result` (`ok`, `rolled back`, `failed`), `last_run`, `log` (last lines), `last_attempt` |
| POST | `/system/update` | admin | install the newer release now (ADR 0010); `202` started, `409` none known or already running, `503` not installed with install.sh, `507` less than 300 MB free on the SD card. The server restarts during the update: poll `GET /system/update` until `running` is false |
| POST | `/system/reboot` · `/system/poweroff` | admin | restart / shut down the Pi |

## Examples

```sh
curl -k -X POST https://pishow.local/api/v1/slideshow/next
curl -k -H "Authorization: Bearer $TOKEN" -X POST https://pishow.local/api/v1/system/poweroff
curl -k -H "Authorization: Bearer $TOKEN" -X PUT -d '{"overlay": {"enabled": false}}' \
     https://pishow.local/api/v1/config
```

Home Assistant (`configuration.yaml`):

```yaml
rest_command:
  frame_next:
    url: https://pishow.local/api/v1/slideshow/next
    method: post
    verify_ssl: false
  frame_off:
    url: https://pishow.local/api/v1/display/off
    method: post
    verify_ssl: false
```
