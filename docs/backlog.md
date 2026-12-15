# Backlog

Open points and ideas. Done items are removed (the release notes record them); decisions
go into an ADR.

## Next

- [ ] Test on real hardware: Pi Zero 2 W, Pi 3, Pi 4, Pi 5 (bookworm and trixie), HDMI TV
      with CEC, a monitor without CEC, a portrait monitor, the official DSI display.
- [ ] Screenshot for the README (`docs/screenshots/main.png`).
- [ ] SFTP: verify the host key (store it at the first connection, `known_hosts_file`).
- [ ] Release workflow: test the first tag end to end.

## Later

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
