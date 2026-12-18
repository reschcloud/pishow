# Backlog

Open points and ideas. Done items are removed (the release notes record them); decisions
go into an ADR.

## Next

- [ ] Test on real hardware: Pi Zero 2 W, Pi 3, Pi 4, Pi 5 (bookworm and trixie), HDMI TV
      with CEC, a monitor without CEC, a portrait monitor, the official DSI display.
      Checklist: `docs/hardware-test.md`.
- [ ] Screenshot for the README (`docs/screenshots/main.png`).
- [ ] SFTP: verify the host key (store it at the first connection, `known_hosts_file`).
- [ ] Performance charts in Settings › System: show the average on every chart (load time,
      written, CPU, RAM) like on CPU, using the diameter symbol (for example “Ø 7 %”)
      instead of the word “Durchschnitt”.
- [ ] Axis cameras as picture address with login: the camera answers HTTP 401; check
      which authentication method the camera expects.

## Later

- [ ] SD card wear on real hardware: Settings › System shows the bytes written since
      boot and per day. Note the values for local-only, a remote folder with 6000
      pictures (hourly listing) and a full cache; if more than about 100 MB a day, look at
      SQLite checkpoints, the history table and journald (`Storage=volatile`).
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
- [ ] Seasonal or date-based slideshow rules: for example show pictures from a Christmas
      folder in December or a holiday folder in July.

## Ideas, not decided

- Videos (Live Photos, short clips) – would need mpv next to pygame.
- Several frames managed from one companion view.
- Website screenshots: display screenshots of websites on the frame. Parked for now; the
  website-screenshot concept is not implemented.
