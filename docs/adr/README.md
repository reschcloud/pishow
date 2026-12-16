# Architecture decision records

Decisions behind pishow with their reasons. Format and rules: see
[template.md](template.md) and AGENTS.md ("Architecture decisions"). Accepted ADRs are not
rewritten; a changed decision gets a new ADR that supersedes the old one.

| ADR | Decision | Status |
|---|---|---|
| [0001](0001-record-architecture-decisions.md) | Record architecture decisions as ADRs | accepted |
| [0002](0002-license-eupl-1-2.md) | License under EUPL-1.2 | accepted |
| [0003](0003-install-and-update.md) | Install and update with install.sh on Raspberry Pi OS | accepted |
| [0004](0004-update-check.md) | Detect new releases and inform the user | superseded by 0010 |
| [0005](0005-design-principles.md) | Follow the shared design principles | accepted |
| [0006](0006-native-kms-display-no-docker.md) | Draw directly on DRM/KMS with pygame; native install with apt + pure-Python pip | accepted |
| [0007](0007-remote-sources-with-rclone.md) | Synchronize remote sources with rclone into a local copy | superseded by 0018 (folder sources) |
| [0008](0008-two-processes-unix-socket.md) | Separate display and server processes, linked by a Unix socket | accepted |
| [0009](0009-os-security-updates-unattended-upgrades.md) | Automatic OS security updates with unattended-upgrades, switched in the web interface | accepted |
| [0010](0010-self-update-from-the-web-interface.md) | pishow updates itself from the web interface and, if switched on, in a time window | accepted |
| [0011](0011-suspend-the-pi-by-the-display-schedule.md) | Suspend the Pi while the display schedule has it off (Raspberry Pi 5 family) | accepted |
| [0012](0012-accent-british-racing-green.md) | Accent color British racing green, layout as in the other reschcloud apps | accepted |
| [0013](0013-nextcloud-share-link-source.md) | Nextcloud folders through a read-only share link | accepted |
| [0014](0014-https-with-a-self-signed-certificate.md) | Settings only over HTTPS with a self-signed certificate | superseded by 0019 |
| [0015](0015-public-links-of-cloud-services.md) | Cloud services only through public links that need no account | accepted |
| [0016](0016-wlan-setup-network.md) | WLAN set in the web interface, with a setup network as fallback | accepted, extended by 0020 |
| [0017](0017-picture-addresses-and-source-mix.md) | Picture addresses as a source, and how the slideshow mixes sources | accepted |
| [0018](0018-picture-cache-for-remote-folders.md) | Remote folders are listed, and pictures are loaded into a limited cache (SD card or USB drive) | accepted |
| [0019](0019-https-on-all-pages-and-own-certificate.md) | HTTPS on all pages, with an optional own certificate | accepted |
| [0020](0020-several-wlans-tried-in-order.md) | Up to 3 saved WLANs, tried in order before the setup network | accepted |
