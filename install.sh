#!/bin/sh
# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
#
# Install, update, roll back or remove pishow on a Raspberry Pi (Raspberry Pi OS Lite).
#
#   curl -fsSL https://github.com/reschcloud/pishow/releases/latest/download/install.sh | sudo sh
#
#   sudo sh install.sh                    install or update to the latest release
#   sudo sh install.sh --version X.Y.Z    install a given release
#   sudo sh install.sh --source DIR       install from a checkout (development, tests)
#   sudo sh install.sh --rollback         back to the previously installed version
#   sudo sh install.sh --uninstall        remove pishow; asks before deleting pictures/settings
#   options: --yes (no questions), --no-start, --port N,
#            --unattended (for updates started by pishow itself: answers every question
#            with no and returns to the previous version if the new one does not start)
#
# Layout: /opt/pishow/releases/<version>/ (one venv each), /opt/pishow/current → active,
# /etc/pishow (settings, secrets), /var/lib/pishow (index, thumbnails, synced pictures).
set -eu

REPO=reschcloud/pishow
FALLBACK_VERSION="0.25.2"
PREFIX=/opt/pishow
CONF=/etc/pishow
SERVICE_ENV=/etc/pishow.env
DATA=/var/lib/pishow
USB_UNIT='media-pishow\x2dcache.mount'
USER_NAME=pishow
KEEP_RELEASES=3
UPDATE_LOG=/var/log/pishow-update.log

YES=""; NO_START=""; SOURCE=""; VERSION=""; ACTION=install; PORT=""; UNATTENDED=""

say() { printf '%s\n' "$*"; }
# colors only on a terminal that knows them (not in logs of the self-update)
if [ -t 1 ] && [ "${TERM:-dumb}" != dumb ] && [ -z "${NO_COLOR:-}" ]; then
  HI=$(printf '\033[1;30;43m'); BOLD=$(printf '\033[1;33m'); OFF=$(printf '\033[0m')
else
  HI=""; BOLD=""; OFF=""
fi
important() {  # important "title" line…: a framed block that stands out
  title=$1; shift
  printf '\n%s%s%s\n' "$BOLD" "################################################################" "$OFF"
  printf '%s#%s  %s%s%s\n' "$BOLD" "$OFF" "$HI" " $title " "$OFF"
  for line in "$@"; do printf '%s#%s  %s\n' "$BOLD" "$OFF" "$line"; done
  printf '%s%s%s\n\n' "$BOLD" "################################################################" "$OFF"
}
step() { printf '\n==> %s\n' "$*"; }
warn() { printf 'WARNING: %s\n' "$*" >&2; }
die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

ask() {  # ask "question" → 0 for yes
  [ -n "$UNATTENDED" ] && return 1
  [ -n "$YES" ] && return 0
  if [ -r /dev/tty ]; then
    printf '%s [y/N] ' "$1" >/dev/tty
    read -r answer </dev/tty || answer=""
  else
    return 1
  fi
  case "$answer" in [yYjJ]*) return 0 ;; *) return 1 ;; esac
}

while [ $# -gt 0 ]; do
  case "$1" in
    --yes|-y) YES=1 ;;
    --no-start) NO_START=1 ;;
    --unattended) UNATTENDED=1 ;;
    --source) SOURCE="$2"; shift ;;
    --version) VERSION="${2#v}"; shift ;;
    --port) PORT="$2"; shift ;;
    --rollback) ACTION=rollback ;;
    --uninstall) ACTION=uninstall ;;
    -h|--help) sed -n '5,20s/^# \{0,1\}//p' "$0" 2>/dev/null || true; exit 0 ;;
    *) die "unknown option $1 (see --help)" ;;
  esac
  shift
done

[ "$(id -u)" -eq 0 ] || die "please run with sudo"
[ "$(uname -s)" = Linux ] || die "pishow runs on Linux (Raspberry Pi OS)"

systemd_units() {
  groups=""
  for g in video render input; do getent group "$g" >/dev/null && groups="$groups $g"; done
  cat >/etc/systemd/system/pishow-display.service <<EOF
[Unit]
Description=pishow slideshow on the screen
After=systemd-user-sessions.service plymouth-quit-wait.service
StartLimitIntervalSec=0

[Service]
Type=notify
NotifyAccess=main
User=$USER_NAME
Group=$USER_NAME
SupplementaryGroups=$groups
EnvironmentFile=-$SERVICE_ENV
ExecStart=$PREFIX/current/bin/pishow display
Restart=always
RestartSec=3
WatchdogSec=120
TimeoutStopSec=10
Nice=-2

[Install]
WantedBy=multi-user.target
EOF
  cat >/etc/systemd/system/pishow-reset-password.service <<EOF
[Unit]
Description=pishow: new admin password from pishow-password.txt on the boot partition
Before=pishow-server.service
ConditionPathExists=|/boot/firmware/pishow-password.txt
ConditionPathExists=|/boot/pishow-password.txt

[Service]
Type=oneshot
ExecStart=/usr/local/sbin/pishow-reset-password

[Install]
WantedBy=multi-user.target
EOF
  cat >/etc/systemd/system/pishow-server.service <<EOF
[Unit]
Description=pishow web interface, API and synchronization
After=network-online.target pishow-reset-password.service
Wants=network-online.target
StartLimitIntervalSec=0

[Service]
Type=notify
NotifyAccess=main
User=$USER_NAME
Group=$USER_NAME
EnvironmentFile=-$SERVICE_ENV
ExecStart=$PREFIX/current/bin/pishow server
Restart=always
RestartSec=3
TimeoutStopSec=10
AmbientCapabilities=CAP_NET_BIND_SERVICE
ProtectSystem=full
# /etc is read-only for every process of this unit, also for the root helper that sudo
# starts; pishow-auto-updates writes 20auto-upgrades there (the pishow user itself has no
# write permission in that folder)
ReadWritePaths=$CONF $DATA -/etc/apt/apt.conf.d
PrivateTmp=yes

[Install]
WantedBy=multi-user.target
EOF
  # started by the web interface (sudoers rule) or by its update window; runs outside
  # pishow-server's cgroup, so the restart of the server does not stop it (ADR 0010)
  cat >/etc/systemd/system/pishow-update.service <<EOF
[Unit]
Description=pishow: install the latest release
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
ExecStart=/usr/local/sbin/pishow-self-update
StandardOutput=truncate:$UPDATE_LOG
StandardError=inherit
TimeoutStartSec=1h
PrivateTmp=yes
EOF
  # WLAN setup network when no network is reachable (ADR 0016); NetworkManager only
  cat >/etc/systemd/system/pishow-wifi.service <<EOF
[Unit]
Description=pishow: WLAN setup network when no network is reachable
After=NetworkManager.service
ConditionPathExists=/usr/local/sbin/pishow-wifi

[Service]
Type=oneshot
ExecStart=/usr/local/sbin/pishow-wifi auto
# a retry in setup mode tries up to 3 saved networks before the setup network comes back:
# ap_off 15 s + 10 s + 45 s + 3 × 25 s + ap_on 20 s; a kill in between leaves no network
TimeoutStartSec=5min
EOF
  cat >/etc/systemd/system/pishow-wifi.timer <<EOF
[Unit]
Description=pishow: check the WLAN every 30 seconds

[Timer]
OnBootSec=20s
OnUnitInactiveSec=30s
AccuracySec=5s

[Install]
WantedBy=timers.target
EOF
  # the USB cache drive (ADR 0024): mounted whenever a drive with the label pishow-cache is
  # plugged in (also at boot), unmounted when it is pulled; never needed to boot
  cat >"/etc/systemd/system/$USB_UNIT" <<'EOF'
[Unit]
Description=pishow: USB cache drive
BindsTo=dev-disk-by\x2dlabel-pishow\x2dcache.device
After=dev-disk-by\x2dlabel-pishow\x2dcache.device

[Mount]
What=/dev/disk/by-label/pishow-cache
Where=/media/pishow-cache
Type=ext4
Options=noatime,nofail,errors=remount-ro
TimeoutSec=2min

[Install]
WantedBy=dev-disk-by\x2dlabel-pishow\x2dcache.device
EOF
  systemctl daemon-reload
}

install_helper() {  # $1: name of a root helper in the package's sbin folder
  helper=$("$TARGET/bin/python" -c 'import pathlib, sys, pishow; print(pathlib.Path(pishow.__file__).parent / "sbin" / sys.argv[1])' "$1")
  if [ -f "$helper" ]; then
    install -m 0755 "$helper" "/usr/local/sbin/$1.new"
    mv "/usr/local/sbin/$1.new" "/usr/local/sbin/$1"
  fi
}

usb_helper() {
  install_helper pishow-usb
  systemctl enable --quiet "$USB_UNIT" 2>/dev/null || warn "USB cache drive: mount unit not enabled"
}

wifi_helper() {
  install_helper pishow-wifi
  if command -v nmcli >/dev/null 2>&1 && [ -x /usr/local/sbin/pishow-wifi ]; then
    systemctl enable --quiet --now pishow-wifi.timer || warn "pishow-wifi.timer did not start"
  else
    systemctl disable --quiet --now pishow-wifi.timer 2>/dev/null || true
    say "WLAN settings: not available (NetworkManager is missing)"
  fi
}

self_update_script() {
  install -d -m 0755 /usr/local/sbin
  # a new file instead of overwriting: this script may be running right now (sh reads
  # scripts while it executes them)
  cat >/usr/local/sbin/pishow-self-update.new <<SCRIPT
#!/bin/sh
# pishow: install the latest release with install.sh --unattended. Run by
# pishow-update.service only; takes no arguments. The last line of the output says how it
# ended (the web interface reads it): ok, rolled back, failed.
set -u
echo "pishow-self-update: started \$(date '+%Y-%m-%d %H:%M:%S %Z')"
dir=\$(mktemp -d) || exit 1
trap 'rm -r -f -- "\$dir"' EXIT
if ! curl -fsSL --max-time 120 -o "\$dir/install.sh" "https://github.com/$REPO/releases/latest/download/install.sh"; then
  echo "pishow-self-update: failed (download)"
  exit 1
fi
sh "\$dir/install.sh" --unattended
rc=\$?
case \$rc in
  0) echo "pishow-self-update: ok" ;;
  3) echo "pishow-self-update: rolled back" ;;
  *) echo "pishow-self-update: failed (\$rc)" ;;
esac
exit \$rc
SCRIPT
  chmod 0755 /usr/local/sbin/pishow-self-update.new
  mv /usr/local/sbin/pishow-self-update.new /usr/local/sbin/pishow-self-update
  # readable for the web interface (group pishow), written by root through systemd only;
  # never truncated here: an update may be writing to it right now
  [ -e "$UPDATE_LOG" ] || install -m 0640 /dev/null "$UPDATE_LOG"
  chown root:"$USER_NAME" "$UPDATE_LOG"
  chmod 0640 "$UPDATE_LOG"
}

reset_script() {
  install -d -m 0755 /usr/local/sbin
  cat >/usr/local/sbin/pishow-reset-password <<EOF
#!/bin/sh
# Reads pishow-password.txt from the boot partition (readable from any computer), sets it as
# the admin password and deletes the file. Empty or shorter than 8 characters: the password
# is removed and the web interface asks for a new one.
for f in /boot/firmware/pishow-password.txt /boot/pishow-password.txt; do
  [ -f "\$f" ] || continue
  # Windows editors may add a byte order mark and CRLF line ends
  pw=\$(head -n 1 "\$f" | sed 's/^\xef\xbb\xbf//' | tr -d '\r\n')
  if [ \${#pw} -ge 8 ]; then
    # Python checks the length in characters (dash counts bytes): keep the file when it
    # refuses the password, so that the log says why and the next boot tries again
    if printf '%s\n' "\$pw" | runuser -u $USER_NAME -- $PREFIX/current/bin/pishow passwd --stdin; then
      echo "pishow: admin password set from \$f"
    else
      echo "pishow: password in \$f refused (at least 8 characters); file kept"
      continue
    fi
  else
    runuser -u $USER_NAME -- $PREFIX/current/bin/pishow passwd --clear
    echo "pishow: admin password removed (\$f); the web interface asks for a new one"
  fi
  rm -f "\$f"
done
EOF
  chmod 0755 /usr/local/sbin/pishow-reset-password
}

auto_updates_script() {
  install -d -m 0755 /usr/local/sbin
  cat >/usr/local/sbin/pishow-auto-updates <<'SCRIPT'
#!/bin/sh
# pishow: switch automatic security updates (unattended-upgrades) on or off.
# Called by the web interface through sudo; accepts nothing but "on" and "off".
set -eu
case "${1:-}" in
  on) v=1 ;;
  off) v=0 ;;
  *) echo "usage: pishow-auto-updates on|off" >&2; exit 2 ;;
esac
command -v unattended-upgrade >/dev/null || { echo "unattended-upgrades is not installed" >&2; exit 1; }
f=/etc/apt/apt.conf.d/20auto-upgrades
printf 'APT::Periodic::Update-Package-Lists "%s";\nAPT::Periodic::Unattended-Upgrade "%s";\n' "$v" "$v" >"$f.pishow"
chmod 0644 "$f.pishow"
mv "$f.pishow" "$f"
echo "automatic security updates: $1"
SCRIPT
  chmod 0755 /usr/local/sbin/pishow-auto-updates
}

sleep_script() {
  install -d -m 0755 /usr/local/sbin
  cat >/usr/local/sbin/pishow-sleep <<'SCRIPT'
#!/bin/sh
# pishow: suspend the Pi to RAM and let its RTC wake it after SECONDS (ADR 0011).
# Called by the display service through sudo; accepts one number, 300 to 604800.
set -eu
[ $# -eq 1 ] || { echo "usage: pishow-sleep SECONDS" >&2; exit 2; }
case "$1" in ''|*[!0-9]*) echo "usage: pishow-sleep SECONDS" >&2; exit 2 ;; esac
[ ${#1} -le 6 ] && [ "$1" -ge 300 ] && [ "$1" -le 604800 ] ||
  { echo "SECONDS must be between 300 and 604800" >&2; exit 2; }
grep -qw mem /sys/power/state || { echo "this system cannot suspend" >&2; exit 1; }
alarm=/sys/class/rtc/rtc0/wakealarm
[ -e "$alarm" ] || { echo "no RTC wake alarm" >&2; exit 1; }
echo 0 >"$alarm"
echo "+$1" >"$alarm"
systemctl suspend
SCRIPT
  chmod 0755 /usr/local/sbin/pishow-sleep
}

stop_services() {
  systemctl stop pishow-display.service pishow-server.service 2>/dev/null || true
}

start_services() {
  systemctl enable --quiet pishow-reset-password.service pishow-display.service pishow-server.service
  systemctl restart pishow-server.service pishow-display.service
}

port() {
  sed -n 's/^PISHOW_PORT=//p' "$SERVICE_ENV" 2>/dev/null | tail -n 1
}

https_port() {
  sed -n 's/^PISHOW_HTTPS_PORT=//p' "$SERVICE_ENV" 2>/dev/null | tail -n 1
}

https_default() {  # 443, or 8443 when something else listens there
  if command -v ss >/dev/null && ss -ltnH "sport = :443" | grep -q .; then
    echo 8443
  else
    echo 443
  fi
}

wait_healthy() {
  p=$(port); p=${p:-80}
  # ask where the server listens: 127.0.0.1 does not answer if PISHOW_BIND is one address
  b=$(sed -n 's/^PISHOW_BIND=//p' "$SERVICE_ENV" 2>/dev/null | tail -n 1)
  case "$b" in
    ""|0.0.0.0|::) host=127.0.0.1 ;;
    *:*) host="[$b]" ;;
    *) host="$b" ;;
  esac
  i=0
  while [ $i -lt 60 ]; do
    if curl -fsS --max-time 5 -o /dev/null "http://$host:$p/healthz" 2>/dev/null; then return 0; fi
    i=$((i + 1)); sleep 1
  done
  return 1
}

current_version() {
  if [ -x "$PREFIX/current/bin/pishow" ]; then "$PREFIX/current/bin/pishow" version 2>/dev/null || true; fi
}

version_lt() {  # version_lt A B: A is an older version than B
  [ "$1" != "$2" ] && [ "$(printf '%s\n%s\n' "$1" "$2" | sort -V | head -n 1)" = "$1" ]
}

# Updates start at this release at the earliest: it is the last one that reads the
# configuration keys of older releases (ADR 0080).
MIN_UPDATE_FROM=0.23.0

normalize_config() {  # $1: release folder of 0.23.x; rewrites config.toml with its code
  [ -f "$CONF/config.toml" ] && [ -x "$1/bin/python" ] || return 0
  runuser -u "$USER_NAME" -- "$1/bin/python" -I -c '
import sys, tomllib
from pathlib import Path
from pishow import config
p = Path(sys.argv[1])
try:
    tomllib.loads(p.read_text("utf-8"))
except (OSError, ValueError):
    sys.exit(0)
config.save(config.load(p), p)
' "$CONF/config.toml" || warn "could not rewrite $CONF/config.toml with the previous version"
}

# ---------------------------------------------------------------------------- uninstall
if [ "$ACTION" = uninstall ]; then
  step "Removing pishow"
  stop_services
  systemctl disable --quiet pishow-display.service pishow-server.service pishow-reset-password.service 2>/dev/null || true
  systemctl disable --quiet --now pishow-wifi.timer 2>/dev/null || true
  systemctl disable --quiet "$USB_UNIT" 2>/dev/null || true
  if command -v nmcli >/dev/null 2>&1 && nmcli -t -f NAME connection show 2>/dev/null | grep -qx pishow-setup; then
    nmcli connection delete pishow-setup >/dev/null 2>&1 || true
  fi
  rm -f /etc/systemd/system/pishow-display.service /etc/systemd/system/pishow-server.service \
    /etc/systemd/system/pishow-reset-password.service /usr/local/sbin/pishow-reset-password \
    /usr/local/sbin/pishow-auto-updates /etc/systemd/system/pishow-update.service \
    /usr/local/sbin/pishow-self-update "$UPDATE_LOG" /usr/local/sbin/pishow-sleep \
    /usr/local/sbin/pishow-wifi /etc/systemd/system/pishow-wifi.service \
    /etc/systemd/system/pishow-wifi.timer /usr/local/sbin/pishow-usb \
    "/etc/systemd/system/$USB_UNIT"
  rm -rf /var/lib/pishow-wifi
  systemctl daemon-reload
  rm -f /etc/sudoers.d/pishow /etc/udev/rules.d/70-pishow.rules /usr/local/bin/pishow
  rm -rf "$PREFIX"
  say "Program, services and system rules removed."
  if [ -z "$YES" ] && ask "Also delete settings ($CONF) and data ($DATA: index, thumbnails, synchronized copies and the pictures uploaded in the web interface)? Your own picture folders are not touched."; then
    rm -rf "$CONF" "$DATA"
    rm -f "$SERVICE_ENV"
    userdel "$USER_NAME" 2>/dev/null || true
    say "Settings and data deleted."
  else
    say "Kept: $CONF, $DATA and $SERVICE_ENV."
  fi
  say "Packages installed with apt (rclone, python3-pygame, …) stay; remove them with apt if not needed."
  exit 0
fi

# ---------------------------------------------------------------------------- rollback
if [ "$ACTION" = rollback ]; then
  active=$(readlink "$PREFIX/current" 2>/dev/null || true)
  previous=""
  # newest first by modification time; release folder names contain no spaces
  # shellcheck disable=SC2045
  for d in $(ls -1dt "$PREFIX"/releases/* 2>/dev/null); do
    [ "$d" = "$active" ] && continue
    # a release that does not start (half built, or one that was rolled back) is skipped
    "$d/bin/pishow" version >/dev/null 2>&1 || continue
    previous="$d"; break
  done
  [ -n "$previous" ] || die "no previous version in $PREFIX/releases"
  step "Rolling back: $(basename "$active") → $(basename "$previous")"
  ln -sfn "$previous" "$PREFIX/current"
  touch "$previous"  # newest mtime = most recently active
  start_services
  wait_healthy && say "pishow $(current_version) is running." || warn "the server did not answer; see: journalctl -u pishow-server"
  exit 0
fi

# ---------------------------------------------------------------------------- install / update
step "Checking the system"
command -v apt-get >/dev/null 2>&1 || die "apt-get not found: pishow needs Raspberry Pi OS (or Debian)"
MODEL=$(tr -d '\0' </proc/device-tree/model 2>/dev/null || echo "")
if [ -n "$MODEL" ]; then say "Model: $MODEL"; else warn "this does not look like a Raspberry Pi; continuing anyway"; fi
# in a subshell: os-release defines VERSION, which is ours
OS_NAME=$(. /etc/os-release && echo "$PRETTY_NAME")
CODENAME=$(. /etc/os-release && echo "${VERSION_CODENAME:-}")
say "System: $OS_NAME ($(uname -m))"
case "$CODENAME" in
  bookworm|trixie|forky) ;;
  *) warn "tested on Raspberry Pi OS bookworm and trixie; ${CODENAME:-this release} may work" ;;
esac
OLD_VERSION=$(current_version)

# a full card stops the install halfway; the server also needs room for its database
NEED_FREE_MB=300
free_dir=/opt; [ -d "$free_dir" ] || free_dir=/
FREE_MB=$(df -Pk "$free_dir" | awk 'NR == 2 { print int($4 / 1024) }')
if [ -n "$FREE_MB" ] && [ "$FREE_MB" -lt "$NEED_FREE_MB" ]; then
  die "only $FREE_MB MB free on the SD card, $NEED_FREE_MB MB needed. Make space first; the copies of picture sources are in $DATA/library (each folder is one source)."
fi

if systemctl is-active --quiet display-manager.service 2>/dev/null; then
  warn "a desktop is running. pishow draws directly on the screen and needs the desktop off."
  if ask "Switch the Pi to boot to the console (no desktop)? The desktop stays installed."; then
    systemctl disable --quiet display-manager.service 2>/dev/null || true
    systemctl set-default multi-user.target >/dev/null
    NEED_REBOOT=1
  else
    warn "the slideshow will not show until the desktop is stopped (sudo systemctl stop display-manager)"
  fi
fi

for cfg in /boot/firmware/config.txt /boot/config.txt; do
  [ -f "$cfg" ] || continue
  if grep -Eq '^[[:space:]]*dtoverlay=vc4-fkms-v3d' "$cfg"; then
    warn "$cfg uses the old fake-KMS driver (vc4-fkms-v3d)."
    if ask "Switch it to the KMS driver (vc4-kms-v3d)? Needs a reboot."; then
      sed -i 's/^\([[:space:]]*\)dtoverlay=vc4-fkms-v3d/\1dtoverlay=vc4-kms-v3d/' "$cfg"
      NEED_REBOOT=1
    fi
  elif ! grep -Eq '^[[:space:]]*dtoverlay=vc4-kms-v3d' "$cfg"; then
    warn "$cfg does not enable the KMS driver."
    if ask "Add dtoverlay=vc4-kms-v3d? Needs a reboot."; then
      printf '\n[all]\ndtoverlay=vc4-kms-v3d\n' >>"$cfg"
      NEED_REBOOT=1
    fi
  fi
  break
done

# SDL's kmsdrm driver needs EGL and GBM from Mesa with the vc4/v3d driver even without a
# desktop, and its default renderer loads libGL.so.1 (without it the screen stays black);
# with --no-install-recommends, Raspberry Pi OS Lite lacks them ("EGL not initialized").
step "Checking packages"
packages="python3 python3-venv python3-pip python3-pil python3-pygame python3-jinja2
  fonts-dejavu-core rclone openssh-client v4l-utils curl ca-certificates sudo acl unattended-upgrades
  openssl iw e2fsprogs fdisk libgl1-mesa-dri libegl-mesa0 libegl1 libgbm1 libgles2 libgl1
  libopengl0"
missing=""
for package in $packages; do
  dpkg-query -W -f='${db:Status-Status}\n' "$package" 2>/dev/null | grep -qx installed \
    || missing="$missing $package"
done
if [ -n "$missing" ]; then
  step "Installing packages (apt)"
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -q -o DPkg::Lock::Timeout=600
  if ! dpkg -s unattended-upgrades >/dev/null 2>&1; then
    # automatic security updates stay off until switched on in the web interface (ADR 0009)
    echo "unattended-upgrades unattended-upgrades/enable_auto_updates boolean false" |
      debconf-set-selections
  fi
  # wait instead of failing while unattended-upgrades holds the dpkg lock
  # shellcheck disable=SC2086  # the list has no spaces
  apt-get install -y -q --no-upgrade --no-install-recommends -o DPkg::Lock::Timeout=600 \
    $missing
else
  say "All packages are already installed."
fi

step "User and folders"
if ! id "$USER_NAME" >/dev/null 2>&1; then
  useradd --system --home-dir "$DATA" --shell /usr/sbin/nologin "$USER_NAME"
fi
for g in video render input; do
  getent group "$g" >/dev/null && usermod -aG "$g" "$USER_NAME"
done
install -d -o "$USER_NAME" -g "$USER_NAME" -m 0750 "$CONF" "$DATA"
install -d -m 0755 "$PREFIX/releases"
[ ! -L "$SERVICE_ENV" ] || die "$SERVICE_ENV must not be a symbolic link"
if [ -e "$SERVICE_ENV" ] && { [ ! -f "$SERVICE_ENV" ] ||
    [ "$(stat -c '%u:%a' "$SERVICE_ENV")" != '0:644' ]; }; then
  die "$SERVICE_ENV must be a regular file owned by root with mode 0644"
fi
case "$PORT" in
  *[!0-9]*) die "--port must be a number from 1 to 65535" ;;
  ?*) [ "${#PORT}" -le 5 ] && [ "$PORT" -ge 1 ] && [ "$PORT" -le 65535 ] ||
        die "--port must be a number from 1 to 65535" ;;
esac
if [ ! -f "$SERVICE_ENV" ]; then
  p=${PORT:-80}
  if [ -z "$PORT" ] && command -v ss >/dev/null && ss -ltnH "sport = :80" | grep -q .; then
    p=8080
    warn "port 80 is in use; pishow uses port 8080"
  fi
  lang=$(sed -n 's/^LANG=//p' /etc/default/locale 2>/dev/null | tr -d '"' | head -n 1)
  env_tmp=$(mktemp /etc/.pishow.env.XXXXXX)
  cat >"$env_tmp" <<EOF
# pishow settings for the services (restart after a change: sudo systemctl restart 'pishow-*')
PISHOW_PORT=$p
# settings and sign-in only over HTTPS, with a self-signed certificate (0: HTTPS off)
PISHOW_HTTPS_PORT=$(https_default)
PISHOW_BIND=::
# daily check for new releases on GitHub (true/false)
PISHOW_UPDATE_CHECK=true
LANG=${lang:-C.UTF-8}
EOF
  chmod 0644 "$env_tmp"
  mv -f "$env_tmp" "$SERVICE_ENV"
fi
if [ -n "$PORT" ]; then
  env_tmp=$(mktemp /etc/.pishow.env.XXXXXX)
  sed '/^PISHOW_PORT=/d' "$SERVICE_ENV" >"$env_tmp"
  printf 'PISHOW_PORT=%s\n' "$PORT" >>"$env_tmp"
  chmod 0644 "$env_tmp"
  mv -f "$env_tmp" "$SERVICE_ENV"
fi

step "Installing pishow"
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
if [ -n "$SOURCE" ]; then
  [ -f "$SOURCE/pyproject.toml" ] || die "$SOURCE is not a pishow checkout"
  SOURCE=$(cd "$SOURCE" && pwd)
  NEW_VERSION=$(sed -n 's/^VERSION = "\(.*\)"/\1/p' "$SOURCE/src/pishow/version.py")
  PACKAGE="$SOURCE"
  CONSTRAINTS="$SOURCE/deploy/requirements.txt"
else
  if [ -z "$VERSION" ]; then
    VERSION=$(curl -fsSL --max-time 15 "https://api.github.com/repos/$REPO/releases/latest" 2>/dev/null |
      sed -n 's/.*"tag_name": *"v\{0,1\}\([0-9.]*\)".*/\1/p' | head -n 1)
    VERSION=${VERSION:-$FALLBACK_VERSION}
  fi
  NEW_VERSION="$VERSION"
  base="https://github.com/$REPO/releases/download/v$VERSION"
  PACKAGE="$TMP/pishow-$VERSION-py3-none-any.whl"
  CONSTRAINTS="$TMP/requirements.txt"
  curl -fsSL --max-time 600 --retry 3 --retry-delay 5 -o "$PACKAGE" \
    "$base/pishow-$VERSION-py3-none-any.whl" || die "cannot download pishow $VERSION"
  curl -fsSL --max-time 120 --retry 3 --retry-delay 5 -o "$CONSTRAINTS" \
    "$base/requirements.txt" || die "cannot download requirements.txt"
fi
stamp=$(date +%Y%m%d%H%M%S)
TARGET="$PREFIX/releases/$NEW_VERSION-$stamp"
say "Version: ${OLD_VERSION:-none} → $NEW_VERSION"
if [ -n "$OLD_VERSION" ] && version_lt "$OLD_VERSION" "$MIN_UPDATE_FROM" &&
    ! version_lt "$NEW_VERSION" 0.24.0; then
  die "pishow $OLD_VERSION cannot update to $NEW_VERSION directly. Install $MIN_UPDATE_FROM first (README › Update): curl -fsSL https://github.com/$REPO/releases/download/v$MIN_UPDATE_FROM/install.sh | sudo sh -s -- --version $MIN_UPDATE_FROM. Then update again."
fi
python3 -m venv --system-site-packages "$TARGET" || { rm -rf "$TARGET"; die "cannot create $TARGET"; }
"$TARGET/bin/pip" install --quiet --no-cache-dir --disable-pip-version-check \
  -c "$CONSTRAINTS" "$PACKAGE" || { rm -rf "$TARGET"; die "pip install failed"; }
# HEIC (iPhone) support where a wheel exists for this Pi; optional. Pinned to the Pillow
# from apt: new pillow-heif releases would pull a pip Pillow into the venv (ADR 0006).
pil=$("$TARGET/bin/python" -c 'import PIL; print(PIL.__version__)' 2>/dev/null || true)
if [ -n "$pil" ]; then
  printf 'pillow==%s\n' "$pil" >"$TMP/heif-constraints.txt"
  "$TARGET/bin/pip" install --quiet --no-cache-dir --disable-pip-version-check --only-binary=:all: \
    -c "$TMP/heif-constraints.txt" pillow-heif >/dev/null 2>&1 && say "HEIC support: yes" ||
    say "HEIC support: not available on this system"
fi
"$TARGET/bin/pishow" version >/dev/null || { rm -rf "$TARGET"; die "the new version does not start"; }

step "System integration"
cat >/usr/local/bin/pishow <<EOF
#!/bin/sh
# pishow command line; runs as the pishow user so that files keep the right owner.
# Switch user first so CLI commands use the same permissions as the services.
if [ "\$(id -u)" -eq 0 ]; then exec runuser -u $USER_NAME -- /usr/local/bin/pishow "\$@"; fi
set -a; [ -r $SERVICE_ENV ] && . $SERVICE_ENV; set +a
exec $PREFIX/current/bin/pishow "\$@"
EOF
chmod 0755 /usr/local/bin/pishow
# written beside and renamed after the check: a power loss must never leave a half file
# that sudo cannot read (sudo skips names with a dot, so the temporary file is ignored)
cat >/etc/sudoers.d/.pishow.new <<EOF
# pishow may shut down and restart the Pi, switch automatic security updates, start
# its own update (web interface and API) and suspend the Pi (display schedule; the
# helper accepts nothing but a number of seconds), set up the WLAN (the helper reads
# network name and password from stdin and checks them) and erase a USB drive for the
# cache or unmount it (the helper accepts only a USB disk that the system does not use)
$USER_NAME ALL=(root) NOPASSWD: /usr/bin/systemctl poweroff, /usr/bin/systemctl reboot, /usr/local/sbin/pishow-auto-updates on, /usr/local/sbin/pishow-auto-updates off, /usr/bin/systemctl start --no-block pishow-update.service, /usr/local/sbin/pishow-sleep *, /usr/local/sbin/pishow-wifi scan, /usr/local/sbin/pishow-wifi connect, /usr/local/sbin/pishow-wifi add, /usr/local/sbin/pishow-wifi order, /usr/local/sbin/pishow-wifi forget, /usr/local/sbin/pishow-wifi fallback on, /usr/local/sbin/pishow-wifi fallback off, /usr/local/sbin/pishow-usb format *, /usr/local/sbin/pishow-usb eject, /usr/local/sbin/pishow-usb mount
EOF
chmod 0440 /etc/sudoers.d/.pishow.new
if visudo -cf /etc/sudoers.d/.pishow.new >/dev/null; then
  sync /etc/sudoers.d/.pishow.new 2>/dev/null || sync
  mv -f /etc/sudoers.d/.pishow.new /etc/sudoers.d/pishow
else
  rm -f /etc/sudoers.d/.pishow.new
  warn "sudoers rule invalid; shutdown from the web interface will not work"
fi
cat >/etc/udev/rules.d/70-pishow.rules <<'EOF'
# pishow: let the video group put the monitor into power saving (DPMS) through fbdev
SUBSYSTEM=="graphics", KERNEL=="fb0", RUN+="/bin/chgrp video /sys%p/blank", RUN+="/bin/chmod g+w /sys%p/blank"
EOF
udevadm control --reload 2>/dev/null || true
udevadm trigger --subsystem-match=graphics 2>/dev/null || true
reset_script
auto_updates_script
self_update_script
sleep_script
systemd_units
wifi_helper
usb_helper

stop_services
OLD_TARGET=$(readlink "$PREFIX/current" 2>/dev/null || true)
case "$OLD_VERSION" in
  0.23.*) [ -z "$OLD_TARGET" ] || normalize_config "$OLD_TARGET" ;;
esac
ln -sfn "$TARGET" "$PREFIX/current"
# keep the newest releases for --rollback, and always the one we come from
ls -1dt "$PREFIX"/releases/* 2>/dev/null | tail -n +$((KEEP_RELEASES + 1)) | while read -r old; do
  [ "$old" = "$OLD_TARGET" ] || rm -rf "$old"
done

PASSWORD=""
if [ -z "$UNATTENDED" ]; then
  # not for self-updates: nobody would see it; /setup asks for a password instead
  # the services are stopped here: a failure must not end the installer (set -e)
  PASSWORD=$(runuser -u "$USER_NAME" -- env PISHOW_CONFIG_DIR="$CONF" PISHOW_DATA_DIR="$DATA" \
    "$PREFIX/current/bin/pishow" passwd --generate --if-unset) ||
    { PASSWORD=""; warn "no admin password set; the web interface asks for one"; }
fi

if [ -n "$NO_START" ]; then
  systemctl enable --quiet pishow-reset-password.service pishow-display.service pishow-server.service
  say "Installed; not started (--no-start). Start: sudo systemctl start pishow-server pishow-display"
else
  step "Starting"
  start_services || warn "the services did not start"
  if wait_healthy; then
    say "pishow $(current_version) is running."
  else
    warn "the server did not answer within a minute: journalctl -u pishow-server -n 50"
    if [ -n "$UNATTENDED" ] && [ -n "$OLD_TARGET" ] && [ -d "$OLD_TARGET" ]; then
      step "Rolling back: $(basename "$TARGET") → $(basename "$OLD_TARGET")"
      ln -sfn "$OLD_TARGET" "$PREFIX/current"
      touch "$OLD_TARGET"  # newest mtime = most recently active
      rm -rf "$TARGET"  # never a candidate for a later --rollback
      start_services || true
      if wait_healthy; then say "pishow $(current_version) is running again."
      else warn "the previous version does not answer either: journalctl -u pishow-server -n 50"; fi
      exit 3
    fi
    [ -z "$UNATTENDED" ] || exit 1
    [ -n "$OLD_VERSION" ] && say "Back to the previous version: sudo sh install.sh --rollback"
  fi
fi

p=$(port); suffix=""; [ "${p:-80}" = 80 ] || suffix=":$p"
addr=$(hostname -I 2>/dev/null | awk '{print $1}')
printf '\n'
say "Open:    http://$(hostname).local$suffix/   or   http://${addr:-<address>}$suffix/"
hp=$(https_port)
if [ "${hp:-0}" != 0 ]; then
  hsuffix=""; [ "$hp" = 443 ] || hsuffix=":$hp"
  say "Settings: https://$(hostname).local$hsuffix/settings (self-signed certificate: the browser warns once)"
fi
if [ -n "$PASSWORD" ]; then
  important "IMPORTANT: ADMIN PASSWORD (shown only this once)" "" \
    "    ${HI} $PASSWORD ${OFF}" "" \
    "Write it down now. Change it under Settings › System." \
    "Forgot it? On the Pi: sudo pishow passwd" \
    "Or put pishow-password.txt with a new password on the boot partition and restart."
else
  say "Forgot the admin password? On the Pi: sudo pishow passwd"
fi
say "Update:  the same install command again.  Remove: sudo sh install.sh --uninstall"
say "Check the display: pishow doctor"
if [ -n "${NEED_REBOOT:-}" ]; then
  warn "a reboot is needed for the display settings: sudo reboot"
fi
