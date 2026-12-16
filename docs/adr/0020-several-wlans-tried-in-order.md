# 0020 – Up to 3 saved WLANs, tried in order before the setup network

- Status: accepted
- Date: 2026-12-16

## Context

ADR 0016 sets one WLAN in the web interface and starts the setup network when no network
answers. A frame that moves between places (home, family, holiday flat) needs to know
several networks and must not start the setup network while one of them is available.

## Decision

- Extends ADR 0016.
- The frame keeps up to 3 WLAN profiles (`wifi.MAX_NETWORKS`, `MAX_NETWORKS` in
  `pishow-wifi`). Their order is the NetworkManager `autoconnect-priority` (first =
  highest). The web interface adds, removes and moves networks up; new ones go last.
- `pishow-wifi auto` tries the saved networks one by one (25 s each) before it starts the
  setup network, and again at each retry while no device uses the setup network.
- New root helper commands `pishow-wifi add` and `pishow-wifi order` get fixed sudoers
  lines; secrets stay on stdin.

## Consequences

- With 3 unreachable networks the setup network starts about 75 s later.
- Operators must re-run `install.sh` (or self-update) for the new sudoers lines.

## Alternatives considered

- **Any number of networks** – more retries delay the setup network, and the list is
  harder to keep in order on a phone.
- **Let NetworkManager choose alone** – it does not tell when all networks failed, which
  the fallback needs.
