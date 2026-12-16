# 0004 – Detect new releases and inform the user

- Status: superseded by [0010](0010-self-update-from-the-web-interface.md)
- Date: 2026-12-15

## Context

Self-hosted apps are rarely updated if nobody notices new releases. An automatic update
would be convenient but takes control away from the operator and can break an
installation unattended – on a picture frame nobody would notice until it stays dark.

## Decision

pishow follows STANDARD.md, section 4:

- At most once every 24 hours it asks
  `https://api.github.com/repos/reschcloud/pishow/releases/latest`
  (in the server process, `src/pishow/updatecheck.py`). Timeout 5 s; offline it stays silent.
- It sends nothing except the standard headers and `User-Agent: pishow/<version>`.
- Off switch: `PISHOW_UPDATE_CHECK=false` in `/etc/pishow/pishow.env` and the setting
  "Check daily for new versions" under Settings › System; "Check for updates now" there.
- The installed version is always shown in the footer of the web interface. For signed-in
  admins a newer release adds a dot there and a hint with a link to the release notes and
  the install command. The hint can be dismissed per version (stored in the browser).
- Development builds (version not `X.Y.Z`, e.g. `0.1.0-dev`) do not check. Nothing is
  installed automatically; the frame itself shows nothing about updates.

## Consequences

The release workflow must publish the GitHub release only after the wheel exists.

## Alternatives considered

- **Automatic updates** (unattended-upgrades style) – a broken update would leave the frame
  dark without anyone at the console.
- **No check** – operators miss security fixes.
