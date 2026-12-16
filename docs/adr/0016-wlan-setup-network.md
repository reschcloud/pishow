# 0016 – WLAN set in the web interface, with a setup network as fallback

- Status: accepted
- Date: 2026-12-16

## Context

A frame that is moved to another place, or whose router changed, has no network: its web
interface cannot be reached, so the WLAN cannot be set there. Raspberry Pi OS (bookworm
and newer) manages networks with NetworkManager. Changing networks needs root; the
pishow user must not get general network rights.

## Decision

- A root helper `/usr/local/sbin/pishow-wifi` (copied by `install.sh` from the package)
  does every change through `nmcli`: `scan`, `connect`, `forget`, `fallback on|off` and
  `auto`. The sudoers rule allows exactly these command lines; network name and password
  come on stdin and the helper checks them (length, no control characters, only WLAN
  profiles may be removed, not the setup network).
- `pishow-wifi.timer` runs `pishow-wifi auto` every 30 s. After 90 s without any
  connection it starts the setup network `pishow-<4 hex digits of the MAC>` (WPA2, a random
  password of 12 characters kept in `/var/lib/pishow-wifi`, address 10.42.0.1,
  NetworkManager's shared mode with DHCP). Without clients it tries the known networks
  again every 10 minutes.
- The helper writes only in the root-owned `/var/lib/pishow-wifi`; files for pishow
  (setup network, last result, fallback switch, networks seen before the setup network
  started) are published in `/var/lib/pishow-wifi/public`, which pishow reads.
- While the setup network runs, the display shows a setup screen instead of the
  slideshow: a WLAN QR code (`WIFI:T:WPA;S:…;P:…;;`), name and password, and a QR code
  with `http://10.42.0.1/`.
- Settings › WLAN shows the state, the networks around, connects (also hidden networks),
  removes saved networks and switches the fallback.
- Without NetworkManager the page says so and nothing else changes.

## Consequences

The setup network password is on the screen: whoever sees the screen can join it and
reach the companion view; the settings still need the admin password. Connecting
switches the network at once, so the phone loses the connection to the page; the result
is shown at the next visit. While a client uses the setup network no retry is made.

## Alternatives considered

- **wpa_supplicant/hostapd directly** – Raspberry Pi OS has moved to NetworkManager;
  two network managers fight each other.
- **comitup or a similar package** – not in Debian, its own web portal beside pishow's.
- **WLAN only from a file on the boot partition** – needs a card reader and a computer;
  stays possible with Raspberry Pi Imager's settings.
- **Let the pishow user run nmcli through polkit** – gives far more rights than needed.
