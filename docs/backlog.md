# Backlog

Open points and ideas. Done items are removed (the release notes record them); decisions
go into an ADR.

## Next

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
- [ ] Touchscreen support (official DSI display, USB touch monitors). Planned 2026-12-23,
      not started. SDL's kmsdrm driver reads evdev itself (hotplug included, Debian builds
      have it, the unit is already in the group `input`), so no new package.
      Stage 1: swipe = previous/next, tap = picture info on/off, long press = pause, one
      switch `display.touch`; pure gesture and rotation logic in `display/touch.py`, events
      also handled during the cross-fade (else up to 3 s late). Stage 2: a touch wakes the
      screen for about 10 minutes; needs a small evdev reader, because the screen (and SDL's
      input) is closed while it is off; never from suspend on the Pi 5. Stage 3: a bar with
      buttons. Verify on a Pi: events on bookworm and trixie, all rotations, touch while
      the DSI backlight is off. Write an ADR first.
- [ ] `overlay.duration_s` > 0 also hides the credit of webcam pictures, which must always
      show (ADR 0081): check and fix.
- [ ] Seasonal or date-based slideshow rules: for example show pictures from a Christmas
      folder in December or a holiday folder in July.

## Ideas, not decided

- Videos (Live Photos, short clips) – would need mpv next to pygame.
- Several frames managed from one companion view.
- Website screenshots: display screenshots of websites on the frame. Parked for now; the
  website-screenshot concept is not implemented.
