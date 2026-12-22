# Backlog

Open points and ideas. Done items are removed (the release notes record them); decisions
go into an ADR.

## Next

- [ ] **Next release:** mark the source types SMB, Immich and PhotoPrism as "Beta" in the
      web interface (type choice and source pages), in both locales.

- [ ] **Important: SD card wear – measure after 0.20.2.** A frame in use showed Ø 951 MB
      written per hour (22.3 GB in 24 h). 0.20.2 keeps originals and the live view copy
      in memory and stops the scan from rewriting the table (ADR 0069). Check on the Pi
      that the chart drops below 100 MB a day; if not, find the rest with `iotop -ao` and
      "Of it swapped out" under Settings › System (swap, journald with
      `Storage=volatile`, SQLite WAL checkpoints, `stats`/`history`). Compare local-only,
      a remote folder with 6000 pictures and a full cache.
- [ ] Test on real hardware: Pi Zero 2 W, Pi 3, Pi 4, Pi 5 (bookworm and trixie), HDMI TV
      with CEC, a monitor without CEC, a portrait monitor, the official DSI display.
      Checklist: `docs/hardware-test.md`.
- [ ] SFTP: verify the host key (store it at the first connection, `known_hosts_file`).
- [ ] WLAN password not in the process list: `pishow-wifi` passes it to `nmcli` as an
      argument, visible in `/proc/<pid>/cmdline` for a few seconds. Write a keyfile with
      mode 0600 and `nmcli connection load` it instead, or use `passwd-file`; test the
      setup network and joining a network on a Pi before release.

## Later

- [ ] USB stick (or SSD) as data storage: `library/`, thumbnails and the database on
      it instead of the SD card (setting or installer option, mount by UUID, frame keeps
      running when the stick is missing). Related: automount below.
- [ ] WireGuard in the web interface (today: README › VPN, by hand with nmcli). Needs a
      root helper that accepts only a whitelist of keys (wg-quick's `PostUp`/`PreUp` run
      commands as root), NetworkManager, a check that the tunnel does not cover the
      frame's own network, and tests on a Pi; write an ADR first.
- [ ] German names of large cities for places from GPS (GeoNames `alternateNamesV2`).
- [ ] Clock/date overlay independent of the picture.
- [ ] Automount of USB sticks as a source.
- [ ] Read-only root file system (overlayfs) guide or installer option.
- [ ] MQTT / Home Assistant discovery.
- [ ] Ready-made SD card image (pi-gen).
- [ ] Temporarily hide a picture from the live view or picture page: for 1 day or 1 week,
      instead of adding its path to the word filter for good.
- [ ] Favorites or guest mode in the live view: temporarily play only favorites, then
      return to the normal slideshow.
- [ ] GeoSphere Austria as a data source (open data hub `dataset.api.hub.geosphere.at`,
      CC BY 4.0): weather values and forecasts for info cards (an example query in
      `cards_web.EXAMPLES`) and, if it publishes camera pictures, a webcam directory
      (ADR 0081 rules: published on purpose, credit always on screen).
- [ ] Touchscreen support (official DSI display, USB touch monitors): swipe for
      previous/next, tap for pause or the picture info; read touch events in the display
      loop through SDL (`FINGERDOWN`/`FINGERUP`) on KMS, test on a Pi.
- [ ] Seasonal or date-based slideshow rules: for example show pictures from a Christmas
      folder in December or a holiday folder in July.

## Ideas, not decided

- Videos (Live Photos, short clips) – would need mpv next to pygame.
- Several frames managed from one companion view.
- Website screenshots: display screenshots of websites on the frame. Parked for now; the
  website-screenshot concept is not implemented.
