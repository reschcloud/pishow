# Architecture decision records

Decisions behind pishow with their reasons. Format and rules: see
[template.md](template.md) and AGENTS.md ("Architecture decisions"). Accepted ADRs are not
rewritten; a changed decision gets a new ADR that supersedes the old one.

| ADR | Decision | Status |
|---|---|---|
| [0001](0001-record-architecture-decisions.md) | Record architecture decisions as ADRs | accepted |
| [0002](0002-license-eupl-1-2.md) | License under EUPL-1.2 | accepted |
| [0003](0003-install-and-update.md) | Install and update with install.sh on Raspberry Pi OS | accepted, updates from every older release superseded by 0080 |
| [0004](0004-update-check.md) | Detect new releases and inform the user | superseded by 0010 |
| [0005](0005-design-principles.md) | Follow the shared design principles | accepted |
| [0006](0006-native-kms-display-no-docker.md) | Draw directly on DRM/KMS with pygame; native install with apt + pure-Python pip | accepted |
| [0007](0007-remote-sources-with-rclone.md) | Synchronize remote sources with rclone into a local copy | superseded by 0018 (folder sources) |
| [0008](0008-two-processes-unix-socket.md) | Separate display and server processes, linked by a Unix socket | accepted |
| [0009](0009-os-security-updates-unattended-upgrades.md) | Automatic OS security updates with unattended-upgrades, switched in the web interface | accepted |
| [0010](0010-self-update-from-the-web-interface.md) | pishow updates itself from the web interface and, if switched on, in a time window | accepted, updates from every older release superseded by 0080 |
| [0011](0011-suspend-the-pi-by-the-display-schedule.md) | Suspend the Pi while the display schedule has it off (Raspberry Pi 5 family) | accepted |
| [0012](0012-accent-british-racing-green.md) | Accent color British racing green, layout as in the other reschcloud apps | accepted |
| [0013](0013-nextcloud-share-link-source.md) | Nextcloud folders through a read-only share link | accepted |
| [0014](0014-https-with-a-self-signed-certificate.md) | Settings only over HTTPS with a self-signed certificate | superseded by 0019 |
| [0015](0015-public-links-of-cloud-services.md) | Cloud services only through public links that need no account | accepted |
| [0016](0016-wlan-setup-network.md) | WLAN set in the web interface, with a setup network as fallback | accepted, extended by 0020 |
| [0017](0017-picture-addresses-and-source-mix.md) | Picture addresses as a source, and how the slideshow mixes sources | accepted, weights extended by 0027, picture addresses superseded by 0033, mix choice superseded by 0073 |
| [0018](0018-picture-cache-for-remote-folders.md) | Remote folders are listed, and pictures are loaded into a limited cache (SD card or USB drive) | accepted, deletion check superseded by 0022 |
| [0019](0019-https-on-all-pages-and-own-certificate.md) | HTTPS on all pages, with an optional own certificate | accepted, in part superseded by 0053 |
| [0020](0020-several-wlans-tried-in-order.md) | Up to 3 saved WLANs, tried in order before the setup network | accepted |
| [0021](0021-cache-scaled-to-the-screen.md) | Cached pictures are scaled to the screen, and each picture shows at least 15 s | accepted, conversion of shorter display times superseded by 0080 |
| [0022](0022-the-picture-source-is-the-truth.md) | The picture source is the truth: what it removes, the frame removes | accepted |
| [0023](0023-telegram-notifications.md) | Telegram messages to the operator, on state changes only | accepted |
| [0024](0024-usb-cache-drive.md) | A USB drive becomes the cache drive in the web interface: erased, ext4, mounted by label | accepted, `mount` command added (0036) |
| [0025](0025-places-from-gps-offline.md) | Place names from GPS positions are looked up offline in a shipped GeoNames extract | accepted |
| [0026](0026-ken-burns-as-slow-pan.md) | The Ken Burns effect is a slow pan over a slightly larger picture | superseded by 0030 |
| [0027](0027-favorites-hidden-and-boosts.md) | Favorites, hidden pictures, and new pictures more often | accepted, hidden pictures superseded by 0035, boost levels superseded by 0073 |
| [0028](0028-performance-figures.md) | Performance figures of 30 days in the database, charts drawn on the server | accepted, value table superseded by 0079 |
| [0029](0029-ipv6.md) | IPv6: one dual-stack socket per port, stable addresses shown | accepted |
| [0030](0030-remove-ken-burns.md) | Remove the Ken Burns effect and the larger cache copies | accepted |
| [0031](0031-live-status-by-long-polling.md) | Live status by long polling the display; one shared poller in the server | accepted |
| [0032](0032-one-switch-per-source.md) | One switch per picture source: the check box in the slideshow settings | accepted |
| [0033](0033-picture-addresses-on-demand.md) | Picture addresses are loaded just before they are shown; one file limit for all sources | accepted, conversion of older configurations superseded by 0080 |
| [0034](0034-shipped-overlay-fonts.md) | Ship five OFL fonts for the picture info | accepted |
| [0035](0035-hide-a-picture-with-the-word-filter.md) | Hide a picture by putting its path into the word filter | accepted, extended by 0038, conversion of hidden pictures at the start superseded by 0080 |
| [0036](0036-usb-cache-drive-mounted-again-by-the-server.md) | The server mounts the USB cache drive again and repairs it | accepted |
| [0037](0037-settings-backup.md) | Settings backup as a plain or encrypted file in Settings › System | accepted |
| [0038](0038-picture-addresses-are-not-hidden.md) | Picture addresses are exempt from hiding and the word filter | accepted |
| [0039](0039-root-owned-service-environment.md) | Keep the service environment in root-owned `/etc/pishow.env` | accepted, amends 0003, take-over of the old env file superseded by 0080 |
| [0040](0040-fetch-interval-for-single-picture-sources.md) | Fetch interval only for picture sources with one picture | accepted |
| [0041](0041-cache-scaling-and-jpeg-quality.md) | Cache scaling and JPEG quality are settings | accepted |
| [0042](0042-duplicate-pictures.md) | Similar pictures are shown only once | accepted |
| [0043](0043-long-unseen-order.md) | Slideshow order “Long unseen” | accepted, as an order superseded by 0073 |
| [0044](0044-extended-schedule-and-dimming.md) | Weekday/weekend schedule, several windows per day and night dimming | accepted, schedule format superseded by 0072 |
| [0045](0045-telegram-photo-uploads.md) | Photos sent to the Telegram bot become uploads | accepted |
| [0046](0046-immich-and-photoprism-sources.md) | Immich and PhotoPrism picture sources | accepted |
| [0047](0047-adhoc-modes-in-live-view.md) | Temporary ad-hoc modes in the live view | accepted, extended by 0049 and 0050, renamed by 0073 |
| [0048](0048-optional-tls-check-for-picture-addresses.md) | Optional TLS certificate check for picture addresses | accepted |
| [0049](0049-adhoc-sessions-in-history-and-early-end.md) | Ad-hoc sessions in the history, on screen and ending early | accepted, extended by 0054 |
| [0050](0050-around-this-time-of-year.md) | “Around this time of year” widens from days to weeks | accepted, as an order superseded by 0073 |
| [0051](0051-activity-log-in-settings.md) | Activity log in Settings › Logs | accepted, page superseded by 0073 |
| [0052](0052-word-filter-on-its-own-page.md) | Word filter on its own searchable page | accepted |
| [0053](0053-live-view-and-open-api-over-http.md) | Live view and the API without a token also over HTTP | accepted, level “view” superseded by 0073 |
| [0054](0054-first-adhoc-picture-loads-in-the-background.md) | The first picture of an ad-hoc mode loads in the background | accepted, in part superseded by 0058 |
| [0055](0055-moves-do-not-block-the-display-loop.md) | Moves in the slideshow do not block the display loop | accepted |
| [0056](0056-country-map-and-fixed-overlay-places.md) | Map of the country in the corner, fixed places for text, map and badge | accepted, conversion of the old QR settings superseded by 0080 |
| [0057](0057-buttons-and-actions.md) | One look per kind of action | accepted |
| [0058](0058-slow-downloads-are-not-an-offline-source.md) | A slow download is not a source that does not answer | accepted, partly superseded by 0060 |
| [0059](0059-info-cards-with-queries.md) | Info cards with values from queries, like REST sensors of Home Assistant | accepted, card schedules superseded by 0072 |
| [0060](0060-a-source-is-offline-after-two-failures.md) | A source counts as offline only after two failed loads in a row | accepted |
| [0061](0061-live-view-shows-a-copy-of-the-screen.md) | The live view shows a small copy of the screen | accepted |
| [0062](0062-covered-edges-in-steps-of-a-tenth-percent.md) | Covered edges in steps of 0.1 % | accepted |
| [0063](0063-picture-addresses-answer-the-sign-in-challenge.md) | Picture addresses answer the server's sign-in challenge (Digest or Basic) | accepted |
| [0064](0064-the-uploads-source-cannot-be-deleted.md) | The uploads source cannot be deleted | accepted, re-adding the source at the start superseded by 0080 |
| [0065](0065-fit-only-matching-formats.md) | Fit "only matching formats": the slideshow leaves out the other orientation | accepted |
| [0066](0066-installable-web-app.md) | The web interface is an installable web app (PWA) | accepted |
| [0067](0067-no-zoom-on-phones.md) | No zoom on phones | accepted |
| [0068](0068-service-worker-only-with-a-trusted-certificate.md) | The service worker only with a trusted certificate | accepted |
| [0069](0069-short-lived-files-in-memory.md) | Short-lived files in memory, not on the SD card | accepted |
| [0070](0070-a-service-worker-that-removes-itself.md) | A service worker that removes itself | accepted |
| [0071](0071-only-png-icons-and-sign-in-across-origins.md) | Only PNG icons, and the sign-in across origins | accepted |
| [0072](0072-weekly-schedule-on-a-timeline.md) | A weekly schedule with a line per day, edited on a timeline | accepted, conversion of the old schedule fields superseded by 0080 |
| [0073](0073-fewer-settings-for-a-frame-that-runs-all-day.md) | Fewer settings for a frame that runs all day | accepted, conversion of older files and the redirects superseded by 0080 |
| [0074](0074-factory-reset-at-the-next-start.md) | Factory reset at the next start, only after a settings backup | accepted |
| [0075](0075-one-text-style-and-one-edge-distance.md) | One text style for the screen, one edge distance and two opacities per element | accepted, take-over of older files superseded by 0080 |
| [0076](0076-shorter-telegram-messages.md) | Telegram messages in three lines | superseded by 0083 |
| [0077](0077-sd-card-writes-without-the-cache-filling.md) | The SD card wear without the cache filling | accepted |
| [0078](0078-states-as-icons-and-a-calmer-live-view.md) | States as icon and word, and a calmer live view | accepted |
| [0079](0079-charts-without-a-value-table.md) | Charts without a value table | accepted |
| [0080](0080-updates-only-from-0-23.md) | Updates only from 0.23.0; settings of older releases are no longer converted | accepted |
| [0081](0081-webcam-directories.md) | Webcam directories as a picture source | accepted |
| [0082](0082-copies-of-live-pictures-in-memory.md) | Copies of webcam pictures and picture addresses in memory | accepted |
| [0083](0083-telegram-messages-in-two-lines.md) | Telegram messages in two lines | accepted |
| [0084](0084-sftp-host-keys-trusted-at-first-connection.md) | SFTP host keys: trusted at the first connection, checked afterwards | accepted |
| [0085](0085-touchscreen-previous-and-next.md) | Touchscreen: previous and next, with an answer at once | accepted |
| [0086](0086-live-pictures-only-in-the-webcam-spotlight.md) | Webcams and picture addresses: only in the spotlight "Webcams", without marks | accepted |
| [0087](0087-bold-text-per-element.md) | Bold text is a setting of each element | accepted |
| [0088](0088-one-picture-at-a-time.md) | The server prepares one picture at a time | accepted |
| [0089](0089-this-time-of-year-only-earlier-years.md) | "Around this time of year" shows only earlier years | accepted |
| [0090](0090-large-pictures-shrink-before-any-copy.md) | Large pictures shrink before any copy, one at a time on the whole frame | accepted |
| [0091](0091-ten-pictures-in-the-live-view-list.md) | The live view lists the last 10 pictures | accepted |
