# 0008 – Separate display and server processes, linked by a Unix socket

- Status: accepted
- Date: 2026-12-15

## Context

The slideshow must keep running when the web interface or a sync job has a problem, and
the web interface must stay reachable when the display hangs, crashes or has no screen.

## Decision

- Two systemd services under the user `pishow`: `pishow-display` and `pishow-server`,
  each with `Restart=always`; the display also has a systemd watchdog.
- They share the SQLite database (WAL mode) and `config.toml`. The server writes the
  configuration and the index; the display writes the history.
- Commands go from the server to the display over a Unix socket (one JSON line each:
  `status`, `next`, `previous`, `pause`, `resume`, `toggle_pause`, `show`, `display`,
  `reload`). The display answers `status` from a snapshot and queues everything else.
- The display notices new pictures by polling a signature of the index every 30 s.

## Consequences

- Two processes use a little more memory than one.
- When the display is not running, control commands answer 503; the web interface says
  "Display not running".

## Alternatives considered

- **One process** (pygame loop plus web server threads) – a crash or a blocking decode
  takes everything down; pygame and asyncio fight over the main thread.
- **HTTP between the processes** – a second port and authentication for nothing.
