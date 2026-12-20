# 0074 – Factory reset at the next start, only after a settings backup

- Status: accepted
- Date: 2026-12-20

## Context

A frame that is given away or set up anew needs all its data gone: settings, passwords,
picture sources, uploads, copies, cache, logs and the Wi-Fi networks. Deleting these
while the server and the display run is unsafe: both keep the SQLite database open, write
history and figures, and the display may create files again. A reset by mistake loses
work that only a backup can bring back.

## Decision

- Settings › System › Restart and reset has “Reset” (`danger`, a 10 s countdown, then a
  question that names the frame). It works only after a settings backup was downloaded in
  the same session within the last hour (`session["backup_at"]`,
  `factory.BACKUP_VALID_S`); without it the button is disabled and the server refuses.
- The server writes the mark `/var/lib/pishow/factory-reset`, stops the sync, answers,
  then forgets the saved Wi-Fi networks and switches the setup network on through the
  root helper `pishow-wifi` (ADR 0016, 0020), and restarts the Pi (`systemctl reboot`).
- At the next start both processes call `factory.apply_pending` before they open the
  database or read the configuration (the server also before it creates the
  certificate). Under an exclusive lock (`.factory-reset.lock`) the first one deletes
  `config.toml`, `credentials.toml`, the cache folder on a USB drive (`pishow-cache` only)
  and everything in the data folder, then removes the mark; the second one finds no mark.
  The start continues as after the installation: the shipped pictures in uploads, a new
  certificate and session key, no admin password, so the web interface asks for one at
  `/setup`.
- The root-owned files (`/etc/pishow.env`, units, sudoers) and the operating system stay.

## Consequences

Nothing is deleted while a process uses it, and a failed restart only delays the reset to
the next start. Until the first visit to `/setup`, anyone in the network can set the admin
password, as after the installation. Without saved networks the frame starts its setup
network when it has no cable.

## Alternatives considered

- **Delete at once in the server** – open database handles and the running display would
  write new files into a half-deleted folder.
- **Keep the admin password and the Wi-Fi networks** – the frame would stay reachable and
  protected, but a reset for a new owner must remove them.
- **A systemd unit before the services** – needs installer and sudoers changes for what
  the services can do themselves with a lock.
