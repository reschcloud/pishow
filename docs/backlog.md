# Backlog

Open points and ideas. Done items are removed (the release notes record them); decisions
go into an ADR.

## Next

- [ ] Test on real hardware: Pi Zero 2 W, Pi 3, Pi 4, Pi 5 (bookworm and trixie), HDMI TV
      with CEC, a monitor without CEC, a portrait monitor, the official DSI display.
      Checklist: `docs/hardware-test.md`.
- [ ] Screenshot for the README (`docs/screenshots/main.png`).
- [ ] SFTP: verify the host key (store it at the first connection, `known_hosts_file`).
- [ ] Check pishow against the current reschcloud project standard and DESIGN.md
      (<https://github.com/reschcloud/project-template>): AGENTS.md still names standard
      1.0, the template is at 1.6. Go through the CHANGELOG of the standard from 1.1 on,
      apply what is missing, then raise the version in AGENTS.md.
- [ ] Telegram notifications (standard section 12, required since 1.4 for apps that run
      unattended): automatic update done or rolled back, sync errors, source offline, setup
      network started, disk almost full. Admin settings with write-only token, off switch and
      test message; fixed five-line format and status emojis; reference
      `snippets/telegram/` in the template.

## Later

- [ ] Delete single uploaded pictures in the web interface (today: delete the whole
      "Uploads" source, or the files in `/var/lib/pishow/uploads`).
- [ ] Mix sources with weights: today all selected sources form one pool, so a large
      source drowns a small one. Weight per source (e.g. 50/30/20) or round robin.
- [ ] Measure SD card wear: bytes written per day (`/proc/diskstats`, `iotop`) with
      local-only, daily sync, frequent sync, many thumbnails; then reduce writes
      (SQLite WAL/checkpoints, history pruning, journald volatile, `noatime`).
- [ ] USB stick (or SSD) as data storage: `library/`, thumbnails and the database on
      it instead of the SD card (setting or installer option, mount by UUID, frame keeps
      running when the stick is missing). Related: automount below.
- [ ] WireGuard in the web interface (today: README › VPN, by hand with nmcli). Needs a
      root helper that accepts only a whitelist of keys (wg-quick's `PostUp`/`PreUp` run
      commands as root), NetworkManager, a check that the tunnel does not cover the
      frame's own network, and tests on a Pi; write an ADR first.
- [ ] Place names from GPS (offline data set or an opt-in lookup, cached; `{location}`).
- [ ] Clock/date overlay independent of the picture.
- [ ] Ken Burns effect where the CPU allows it.
- [ ] Favorites / hide a picture from the companion view.
- [ ] Automount of USB sticks as a source.
- [ ] Read-only root file system (overlayfs) guide or installer option.
- [ ] MQTT / Home Assistant discovery.
- [ ] Ready-made SD card image (pi-gen).

## Ideas, not decided

- Videos (Live Photos, short clips) – would need mpv next to pygame.
- Several frames managed from one companion view.
