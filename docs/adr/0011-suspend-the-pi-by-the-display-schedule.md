# 0011 – Suspend the Pi while the display schedule has it off (Raspberry Pi 5 family)

- Status: accepted; extended schedule windows and dimming by 0044
- Date: 2026-12-16

## Context

The display schedule switches the screen off at night, but the Pi keeps running: about
2.3 W for a Pi 5 at idle. Raspberry Pi OS now offers suspend to RAM as a beta for the
BCM2712 boards (Pi 5, Pi 500/500+, CM5): about 0.15 W, suspend in about 2 s, resume in
under 1 s, wake by the RTC alarm on the PMIC or the power button. Network and USB are off
while it sleeps; nothing can wake it over the network. Older Pis cannot suspend, and a
shutdown with RTC wake means a full boot every morning.

## Decision

- Setting `display.sleep` (off by default), shown only where the kernel offers `mem` in
  `/sys/power/state`, an RTC wake alarm exists and the helper is installed. pishow does
  not switch on the beta itself; the user does that in `raspi-config`.
- The display process decides (it owns the schedule): it suspends when the schedule has
  the display off, no manual switch is active, and the grace time is over; it wakes at the
  next on time. With automatic updates on, it stays awake during the update window and
  wakes for its start. Gaps under 5 minutes are not slept.
- Grace time of 10 minutes after the start of the display process, after every command
  (a click in the web interface or the API) and after a resume that was not planned (the
  power button). A resume is noticed as a jump between `CLOCK_BOOTTIME` and
  `CLOCK_MONOTONIC`. Open pages do not count as activity, so a forgotten browser tab
  cannot keep the Pi awake; switching the display on by hand keeps it awake until the next
  switching time.
- Root part: `/usr/local/sbin/pishow-sleep SECONDS`, a fixed script from install.sh that
  accepts one number from 300 to 604800, sets the RTC wake alarm relative to the RTC's own
  time and runs `systemctl suspend`. The sudoers rule allows it with one argument
  (`pishow-sleep *`); the script rejects everything else.

## Consequences

- While it sleeps, the web interface, the API, synchronization and the update check are
  unreachable or paused; synchronization catches up after the wake.
- The setting depends on a beta of Raspberry Pi OS and can only be tested on a Pi 5 with
  the beta enabled (docs/hardware-test.md).
- A second root helper with an argument; the validation in the script is the boundary.

## Alternatives considered

- **Shutdown with RTC wake (`POWER_OFF_ON_HALT`)** – a full boot every morning, EEPROM
  change by the installer, saves only slightly more.
- **Counting open pages as activity** – a forgotten tab would keep the Pi awake forever.
- **Waking by network** – not possible on the Pi 5 while suspended.
