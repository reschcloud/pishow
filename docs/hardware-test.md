# Hardware test

Run before a release on real Pis (AGENTS.md › Tests): Pi Zero 2 W, 3, 4 and 5, on
Raspberry Pi OS Lite bookworm and trixie, 64-bit (one 32-bit run on a Pi 3 or Zero 2 W).
Note model, OS, display and the result of each step; `pishow doctor` and
`journalctl -u pishow-display -u pishow-server -b` go with every failure.

## Record the result

README › [Tested devices](../README.md#tested-devices) lists every model on which this
test passed. After a passed run, add the model there or update its row: the model as
`cat /proc/device-tree/model` shows it, Raspberry Pi OS release and bit width, the pishow
version and the result. A model that failed is not listed; its failure goes into an issue.

## Install

- [ ] Fresh SD card as in README › Quickstart; the install command runs through, shows
      address and password; no warnings except the expected ones.
- [ ] The frame shows the start info (address) and then the three included pictures from “Uploaded pictures”.
- [ ] `http://<hostname>.local/` opens; sign in with the shown password.
- [ ] `pishow doctor` lists the connected output, KMS, `gl: yes`, CEC (TV), rclone, HEIC
  (64-bit: yes), and no `warning:` line.
- [ ] The screen shows a picture (not black, not the console) within a minute of the start.
- [ ] `sudo pishow passwd` sets a new password; `sudo pishow token` shows the token.
- [ ] Install on an image with desktop: the installer offers to switch to the console.

## Pictures

- [ ] Local folder `/srv/pictures` with JPEG, PNG, HEIC (iPhone), a portrait photo, a
      panorama and a broken file: all shown correctly rotated, the broken one skipped.
- [ ] USB disk mounted as in README › Local pictures; pull it out: frame keeps running;
      reboot without it: boots, pictures come back when it is plugged in again.
- [ ] Nextcloud (WebDAV), SFTP and SMB source: "Test connection", sync, pictures appear;
      change something on the server, next sync picks it up.
- [ ] Cache: the source page shows "N of M pictures"; cached files are scaled to the
      screen (`identify` or file size); "Empty the cache of this picture source" works.
      Same pictures in two sources appear only once; the "Long unseen" spotlight starts with
      pictures never or long not shown.
- [ ] Immich and PhotoPrism: source with URL, API key/token and album lists pictures;
      test connection, sync and a shown picture work. Telegram: sending a photo to the
      bot from a configured chat adds it to Uploaded pictures.
- [ ] Display schedule: different windows on two weekdays, a second window on the same day, a
      window until 24:00 followed by one from 00:00 (no switch at midnight), and night dimming
      at the set times. Info cards: the timeline on Settings › Info cards, a card higher in
      the list covers one below it.
      Turn scaling off: new cache files keep the original size. Change JPEG quality: new
      scaled files change their size.
      Delete half of a remote folder: the next sync removes these pictures from the frame.
- [ ] USB cache drive: plug in a stick, Settings › System › Storage › USB drive for the cache shows
      maker, model and size; erase it (checkbox needed); it is mounted at
      `/media/pishow-cache` and the cache moves there. Pull it out: the frame keeps
      running on the card; plug it in again: mounted again. Reboot with it: mounted.
      "Remove safely" unmounts it. The SD card and a stick mounted elsewhere are never
      offered for erasing.
- [ ] Overlay: date, title and "years ago" from a photo with EXIF/XMP data.

## Display

- [ ] Previous / pause / next / display off from the phone and with a keyboard.
- [ ] Touchscreen (DSI display 1 and 2, a USB touch monitor; bookworm and trixie): tap left
      and right, swipe both ways, in all 4 rotations; the arrow shows at once; fast taps
      change only one picture; works again after unplugging USB and after display off/on.
- [ ] Schedule on/off: TV with CEC switches to standby and back; a monitor without CEC
      goes into power saving.
- [ ] Rotation 90° on a portrait monitor.
- [ ] Display plugged in after boot, and unplugged/replugged while running: picture comes
      back with the new resolution.
- [ ] Pi 5 with the suspend beta (README › Sleep): `pishow doctor` shows `sleep: yes`;
      with sleep on and an off time a few minutes ahead, the Pi suspends 10 minutes after
      the last click (power LED off) and wakes at the on time with picture, network and
      web interface; the power button wakes it for 10 minutes; with the display switched
      on by hand it stays awake. On a Pi 4 the setting is not offered.
- [ ] Pi Zero 2 W: transitions smooth enough, memory does not run out over an evening.
- [ ] IPv6: Settings › System lists the IPv6 address; `https://[address]/` opens the
      web interface. With `PISHOW_BIND=0.0.0.0` in `/etc/pishow.env`, verify IPv4-only access.
- [ ] Update from a release with `/etc/pishow/pishow.env`: the listening address, ports,
      update check and language are preserved in root-owned `/etc/pishow.env`.
- [ ] Settings › System: the bars show SD card, memory, cache, CPU and temperature; after
      an hour the charts "Performance" have values; 30 days switches the range.
- [ ] Live view on the phone over WLAN: opens fast, the list loads small pictures; with
      the screen off it shows no picture.
- [ ] Update from the web interface: no error 500 while the services restart (from the
      update after 0.3.1 on; the old server still runs while the update installs).
- [ ] Favorite and hide from the phone (live view): the hidden picture leaves the screen
      at once and comes back from Settings › Slideshow › Hidden pictures.

## System

- [ ] Reboot and shutdown from the web interface.
- [ ] Settings › System › Automatic security updates: switch on and off (state follows;
      `/etc/apt/apt.conf.d/20auto-upgrades` changes).
- [ ] Self-update: install the previous release (`sudo sh install.sh --version X.Y.Z`),
      then "Update now" in the web interface; the page follows the update and shows "ok"
      and the log; the footer shows the new version.
- [ ] Automatic update: switch it on with a window around the current time (and an
      older release installed as above); it starts within 5 minutes.
- [ ] `sudo sh install.sh --rollback` returns to the previous version.
- [ ] Forgotten password: `pishow-password.txt` on the boot partition from another
      computer; the new password works after boot; an empty file leads to `/setup`.
- [ ] Power cut while the slideshow runs: the frame comes back by itself.
- [ ] Name of the frame (Settings › System › Appearance): shown beside "pishow" and in the browser tab.
- [ ] Settings › System › "Writes to the SD card": "Measuring" for the first 6 hours, then
      "Normal" or "High" with the value per day; note it after one day (local folder only;
      remote folder with cache) in `docs/backlog.md`.
- [ ] Factory reset: "Reset" stays disabled until a settings backup is downloaded; after
      it, the countdown and the question, then the Pi restarts with the sample pictures,
      no saved WLAN (cable or setup network) and `/setup` asks for a new password.
- [ ] Telegram: token from @BotFather, write to the bot, "Send test message" with an empty
      chat ID finds the chat and the message has the frame name in line 2. Switch off the
      WLAN of a WebDAV server: one ❌ after the next sync, one ✅ when it is back. After a
      self-update: one ✅ "Updated to pishow X.Y.Z".
- [ ] SD card with less than 300 MB free: "Update now" says so (no error 500).
- [ ] Time limits of root helpers: `sudo -n sleep 100 & sleep 1; kill $!; wait` as the
      user pishow ends at once (the timeouts of `system.py`, `wifi.py` and `usb.py` rely
      on it). If it hangs, note it in `docs/backlog.md`.
- [ ] Setup network with 3 saved networks that are all out of reach: the setup network
      stays up, `journalctl -u pishow-wifi` shows no "timeout" kill of the unit, and the
      retry every 10 minutes takes it down only for the time of the attempts.
- [ ] USB cache drive: press "Mount" twice quickly while the stick is plugged in but not
      mounted: one fsck runs, the second request answers "busy".
- [ ] Uninstall: program and services gone; with "keep", `/etc/pishow` and
      `/var/lib/pishow` are still there.
