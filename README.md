# pishow

![A pishow frame on a shelf showing a photo with place, date, weather card and map, next to a phone with the live view](docs/screenshots/pishow_frame.jpg)

pishow turns a Raspberry Pi with any HDMI display into a digital photo frame: pictures from
local folders, Nextcloud/WebDAV, SFTP or SMB, their date and title on screen, and a web
interface and REST API to set it up and to control it from your phone.

## Screenshots

<a href="docs/screenshots/pishow_screenshot_0.21.1_01.png"><img src="docs/screenshots/pishow_screenshot_0.21.1_01.png" alt="Live view: the picture on the frame with its info, an info card, controls and the spotlight tiles"></a>

<table>
<tr><td width="50%"><a href="docs/screenshots/pishow_screenshot_0.21.1_02.png"><img src="docs/screenshots/pishow_screenshot_0.21.1_02.png" alt="Slideshow settings: interval, fit, favorites and new pictures, weighted sources"></a><br><sub>Slideshow settings: interval, fit, favorites and new pictures, weighted sources</sub></td><td width="50%"><a href="docs/screenshots/pishow_screenshot_0.21.1_03.png"><img src="docs/screenshots/pishow_screenshot_0.21.1_03.png" alt="Picture info: the text lines on the screen with date, place and camera"></a><br><sub>Picture info: the text lines on the screen with date, place and camera</sub></td></tr>
<tr><td width="50%"><a href="docs/screenshots/pishow_screenshot_0.21.1_05.png"><img src="docs/screenshots/pishow_screenshot_0.21.1_05.png" alt="Info cards with their schedules on a timeline"></a><br><sub>Info cards with their schedules on a timeline</sub></td><td width="50%"><a href="docs/screenshots/pishow_screenshot_0.21.1_06.png"><img src="docs/screenshots/pishow_screenshot_0.21.1_06.png" alt="Screen schedule: one line per weekday on a timeline"></a><br><sub>Screen schedule: one line per weekday on a timeline</sub></td></tr>
<tr><td width="50%"><a href="docs/screenshots/pishow_screenshot_0.21.1_07.png"><img src="docs/screenshots/pishow_screenshot_0.21.1_07.png" alt="Picture sources with their state and the list of source types"></a><br><sub>Picture sources with their state and the list of source types</sub></td><td width="50%"><a href="docs/screenshots/pishow_screenshot_0.21.1_09.png"><img src="docs/screenshots/pishow_screenshot_0.21.1_09.png" alt="System: load charts and the storage card with the cache"></a><br><sub>System: load charts and the storage card with the cache</sub></td></tr>
<tr><td width="50%"><a href="docs/screenshots/pishow_screenshot_0.21.1_11.png"><img src="docs/screenshots/pishow_screenshot_0.21.1_11.png" alt="API card with ready-to-copy commands for scripts and home automation"></a><br><sub>API card with ready-to-copy commands for scripts and home automation</sub></td><td width="50%"><a href="docs/screenshots/pishow_screenshot_0.21.1_12.png"><img src="docs/screenshots/pishow_screenshot_0.21.1_12.png" alt="Help page with one topic for each part of the frame"></a><br><sub>Help page with one topic for each part of the frame</sub></td></tr>
</table>

## Key features

- **Any Raspberry Pi, any HDMI screen** – from the Pi Zero 2 W to the Pi 5, no desktop
  and no browser on the Pi; TV on and off by HDMI-CEC, weekly schedule on a timeline,
  night dimming.
- **Many picture sources** – folders and USB sticks on the Pi, uploads from the browser
  or Telegram, Nextcloud and Dropbox links, WebDAV, SFTP, SMB, Immich, PhotoPrism and
  webcams. pishow only reads them.
- **Large libraries, little storage** – remote pictures load when needed, scaled to the
  screen, into a cache on the SD card or a USB stick; works on without network.
- **A slideshow that runs for weeks** – random order without repeats, favorites and new
  pictures more often, similar pictures only once, sources weighted by hand; a
  spotlight (newest, favorites, around this time of year …) for a while.
- **Picture info on the screen** – title, date, place from GPS, map of the country or a
  QR code, and info cards with values from your own queries (weather, Home Assistant).
- **Live view on your phone** – the current picture, back, pause, next, screen on/off and
  the recently shown pictures; installable as a web app.
- **Set up in the browser** – German and English, help for every setting, Wi-Fi and
  setup network, HTTPS, settings backup and factory reset.
- **Runs without attention** – self-updates with rollback, notifications by Telegram,
  load charts and a check of the writes to the SD card, REST API for scripts.

## Parts list

A frame with a Pi Zero 2 W behind the screen in an IKEA frame, for about 125 € (prices
of December 2026, Austria and Germany):

| Part | Price | Example |
|---|---|---|
| Picture frame IKEA VÄSTANHED | 5 € | [IKEA](https://www.ikea.com/at/de/p/vaestanhed-bilderrahmen-weiss-40479216/) |
| Raspberry Pi Zero 2 W | 40 € | [Amazon](https://www.amazon.de/dp/B09KLVX4RT) |
| Screen, 7", 1024 × 600 | 50 € | [Amazon](https://www.amazon.de/dp/B076J8ZWFF) |
| HDMI cable | 6 € | [Amazon](https://www.amazon.de/dp/B0DPSHG187) |
| HDMI adapter, U-shaped 180° (optional) | 6 € | [Amazon](https://www.amazon.de/dp/B0C9DV6ZS7) |
| Micro USB to micro USB cable, Pi to screen | 5 € | [Amazon](https://www.amazon.de/dp/B09GKQMCPN) |
| USB-C to micro USB cable, power supply to Pi | 7 € | [Amazon](https://www.amazon.de/dp/B0DJ1666J8) |
| USB-C power supply | 6 € | [Amazon](https://www.amazon.de/dp/B0FBGDXHMP) |
| 3D-printed mounting plate | | [hardware/](hardware/) |

## Quickstart

You need a Raspberry Pi (Zero 2 W, 3, 4, 5, 400/500; Zero W and Pi 1 work, more slowly)
with Raspberry Pi OS Lite (bookworm or newer), a network connection and an HDMI display.

1. Write **Raspberry Pi OS Lite** to the SD card with
   [Raspberry Pi Imager](https://www.raspberrypi.com/software/). Take the 64-bit version
   where the Pi supports it (Zero 2 W, 3, 4, 5; HEIC pictures need it). In the Imager's
   settings, set a hostname (e.g. `pishow`), a user with password, your Wi-Fi and the
   time zone, and enable SSH.
2. Connect the display, start the Pi and wait until it is in the network (a minute or two
   at the first boot).
3. Sign in from your computer with `ssh <user>@<hostname>.local` and run:

```sh
curl -fsSL https://github.com/reschcloud/pishow/releases/latest/download/install.sh | sudo sh
```

The script installs the packages it needs, sets up two services and shows the address
and a one-time admin password. Open `http://<hostname>.local/` (or the IP address shown
on the frame) and add a picture source under **Settings › Picture sources**. The settings
open over HTTPS with a certificate the Pi made itself: the browser warns once (see
[HTTPS](#https)); the live view also opens over HTTP without a warning. If the
installer asks for a reboot (desktop or display driver switched), run `sudo reboot` first.
Pictures on the Pi itself or on a USB disk: see [Local pictures](#local-pictures).

### Raspberry Pi Connect

On some models SSH over Wi-Fi hardly works: on a Pi 3 Model B the session stalls or reacts
very slowly. Then use [Raspberry Pi Connect](https://www.raspberrypi.com/software/connect/),
a remote shell in the browser from Raspberry Pi Ltd (free, with a Raspberry Pi ID).
Enable it in the Imager's settings if your Imager offers it. Otherwise, with a keyboard on
the Pi or in a short SSH session:

```sh
sudo apt install rpi-connect-lite
rpi-connect on
rpi-connect signin        # open the link it shows and confirm
loginctl enable-linger    # keeps it running when nobody is signed in on the Pi
```

Then open <https://connect.raspberrypi.com/>, choose the Pi and "Remote shell", and run
the install command there.

**Update** – run the same command again (details: [Update](#update)).

**Uninstall** – `curl -fsSL https://github.com/reschcloud/pishow/releases/latest/download/install.sh | sudo sh -s -- --uninstall`.
It removes the program and asks before it deletes settings, synchronized and uploaded pictures;
your own picture folders are never touched.

## Update

```sh
curl -fsSL https://github.com/reschcloud/pishow/releases/latest/download/install.sh | sudo sh
```

pishow checks once a day whether a new release exists and shows it next to the version
number in the web interface (for signed-in admins). Instead of the command you can also
click **Update now** under Settings › System › Updates, or let pishow install new
releases by itself in a nightly time window (off until you switch it on). Updates from
the web interface return to the previous version by themselves if the new one does not
start; the result and the log are shown there. Settings and pictures stay.

If a new version misbehaves later, `sudo sh install.sh --rollback` (see
[Rollback](#rollback)) returns to the previous one.

Versions before 0.23.0 cannot update to 0.24.0 or later directly. Install 0.23.0 first,
then update again:

```sh
curl -fsSL https://github.com/reschcloud/pishow/releases/download/v0.23.0/install.sh | sudo sh -s -- --version 0.23.0
```

## Tested devices

Devices on which the [hardware test](docs/hardware-test.md) passed. Other models from the
list in the [Quickstart](#quickstart) should work but have not been tried yet.

| Device | Raspberry Pi OS | pishow | Result |
|---|---|---|---|
| Raspberry Pi Zero 2 W Rev 1.0 | trixie, 64-bit | 0.4.0 | works |
| Raspberry Pi 3 Model B Rev 1.2 | trixie, 64-bit | 0.4.0 | works (SSH over Wi-Fi is very slow: use [Raspberry Pi Connect](#raspberry-pi-connect)) |

## Features

- Runs without a desktop or browser: draws directly on the display (DRM/KMS), starts in
  seconds, works on a Pi Zero 2 W. Picks up the resolution of whatever is connected and
  notices when a display is plugged in later.
- Upload pictures in the web interface (several at once, drag and drop) or through the
  API. A new frame starts with three pictures in the source “Uploaded pictures”, enabled
  in the slideshow; delete them there or switch the source off under Slideshow.
- Sources: folders on the Pi or a USB disk; a Nextcloud/ownCloud share link (read-only),
  a Dropbox link, picture addresses (webcams, single files on the web),
  Nextcloud/ownCloud/WebDAV, SFTP, Windows shares (SMB), Immich and PhotoPrism. The source is the truth: the
  frame lists it at an interval, loads each picture when it shows it and removes what was
  deleted there; when the network is down it shows the cached pictures. pishow only reads
  from sources. Per source a minimum rating: only pictures with at least that many stars.
- Webcam directories: public webcams from foto-webcam.eu (Alps), Statens vegvesen
  (roads in Norway), Fintraffic (roads in Finland), Trafikverket (roads in Sweden),
  ČHMÚ (Czechia), ARSO (Slovenia), MeteoGalicia (Galicia), Open Data Hub (South Tyrol),
  HPWREN (mountains in California), the US National Park Service and Windy (worldwide);
  Trafikverket, NPS and Windy need a free API key of your own. A filter keeps cameras by
  name or place. The frame loads each picture just before it shows it, shows it whole
  with the source the terms of the directory ask for, and skips dark pictures at night.
  The spotlight “Webcams” shows only them.
- Slideshow: shuffle (every picture once before repeating) with a cross-fade of 3 s;
  a spotlight in the live view (newest, long unseen, oldest, favorites, around this time
  of year, 4 stars and up) for 30 minutes to 6 hours, ending early when all its pictures
  were shown, with a spotlight icon on its pictures; similar pictures shown only once; sources
  weighted by hand with a slider and a bar of the shares;
  a webcam or other single-picture source fetched after every N pictures; favorites and new pictures 4
  times as often (a switch each); hide single pictures from the live view; whole picture with a blurred background, black bars
  or cropped, or landscape filling the screen and portrait on a blurred background;
  rotation for portrait screens (Settings › Display › Rotation).
- Picture information on screen from EXIF, XMP and IPTC: title, date, "3 years ago",
  place, camera, exposure, keywords, folder … with a template you can edit; one of 6
  fonts, bold if you like; always bottom left, the distance from the edges set by dragging.
  Without a place in the picture, the nearest town to its GPS position, looked up offline.
- Bottom right a small map of the country with a dot where the picture was taken (from its
  GPS position, offline), or a QR code with the address of the live view.
- Info cards top right: text in Markdown with values from web APIs, for example the
  weather, the next waste collection or a sensor of your home automation. Queries work
  like the REST sensors of Home Assistant (Jinja templates over `value_json`); each card
  has its own schedule, one card shows at a time (Settings › Info cards, all schedules on one timeline; help with examples at `/help/queries`).
- Live view for the phone: the current picture with date, place, camera and source,
  previous / pause / next / screen off, and the recently shown pictures as a list with
  the start and end of spotlights. It follows the frame in real time and shows at
  once that a button works. The dot beside “Live” shows on every page, including the
  settings, that the slideshow is running. Installable as an app.
- Switches the TV on and off by HDMI-CEC and puts monitors into standby, by hand or on a
  weekly schedule with its own time windows for each day, set on a timeline;
  can dim the picture at night. On a Raspberry Pi 5 it can also put the whole Pi to sleep
  while the display is off ([Sleep](#sleep-raspberry-pi-5)).
- REST API for scripts and home automation, including shutdown and restart
  ([docs/api.md](docs/api.md)); Settings › System › API shows the token and lists the most used commands ready to copy.
- Large remote folders: the frame reads only the list and loads each picture when it
  needs it, by default scaled to the screen, into a cache on the SD card or a USB stick
  with a size you set; scaling and JPEG quality are settings ([Cache](#cache)). Its use
  is shown per source. Each picture shows for at least 15 seconds while the next 3 load.
- Hide pictures by words in the file name, folder or picture info (Settings › Slideshow › Hide pictures, a searchable list for hundreds of words).
- Covered screen edges: a black border of its own size at each side, with a test picture
  (Settings › Screen).
- WLAN in the web interface (Settings › WLAN), up to 3 networks tried in order. When no
  network is reachable, the frame opens its own setup WLAN and shows a QR code to join it
  ([WLAN](#wlan)).
- Settings over HTTPS, with a self-signed certificate or your own; the live view also over HTTP ([HTTPS](#https)).
- Automatic security updates of the operating system (unattended-upgrades), switched on
  or off under Settings › System; off until you switch them on.
- Updates itself from the web interface, by a click or automatically in a time window
  (off until you switch it on), and rolls back if the new version does not start.
- Telegram messages when a picture source fails, the SD card is almost full, the screen
  shows no pictures, an automatic update starts or an update ended (Settings › System ›
  Notifications; off until you set it up). Photos sent to the bot from the configured
  chats go to “Uploaded pictures”.
- Settings › System › Logs shows the important events of the last 30 days: source
  connection errors and recoveries, updates, sign-ins, spotlights and system warnings.
- Settings › System shows the use of SD card, memory, cache, CPU and temperature as bars,
  whether the frame writes much to the SD card (“High” above 2 GB a day), and charts of
  the last 24 hours or 30 days (Load): loading time from picture sources, data written to
  the SD card, CPU, memory and temperature.
- Factory reset (Settings › System › Restart and reset), possible only after you
  downloaded the settings: deletes all settings, passwords, pictures, the cache, the logs
  and the WLAN networks, and restarts the frame as after the installation.
- IPv4 and IPv6: the web interface answers on both; Settings › System lists the
  addresses.
- A name for each frame in the title bar and the browser tab (Settings › System ›
  Appearance; default the host name).
- A help page in the web interface (Help in the menu) explains every setting.
- German and English, light and dark theme. Nothing is loaded from the internet except
  the optional daily update check; Telegram messages and the queries of info cards only
  when you set them up.

## Configuration

Everything is set in the web interface under **Settings**; it is stored in
`/etc/pishow/config.toml` (passwords separately in `/etc/pishow/credentials.toml`).

Service settings are in `/etc/pishow.env` (after a change:
`sudo systemctl restart pishow-server pishow-display`):

| Variable | Default | Meaning |
|---|---|---|
| `PISHOW_PORT` | `80` (`8080` if 80 was taken at install) | port of the web interface (HTTP) |
| `PISHOW_HTTPS_PORT` | `443` (`8443` if 443 was taken at install) | port of the settings over HTTPS; `0` switches HTTPS off |
| `PISHOW_BIND` | `::` | address the web interface listens on; `::` or `0.0.0.0`: all IPv4 and IPv6 addresses |
| `PISHOW_UPDATE_CHECK` | `true` | daily check for new releases on GitHub |
| `LANG` | system locale | language on the frame when not set in the web interface |

Access without signing in (**Settings › System › Access and password › Live view without
sign-in**): on (default) lets everyone in the network view the pictures and control the
slideshow; off asks for the sign-in. Settings, sources, the API token and shutdown always
need the admin password or the API token.

**Nextcloud, read-only (recommended):** in Nextcloud, share the folder with a link, set
the permission to "Read only" (or "View only") and copy the link. In pishow, add a source
"Nextcloud share (link)" and paste the link; add the link password if it has one. pishow
can then only read, and your account password is not stored on the Pi.

**Dropbox:** share the folder (or a single picture) with "Anyone with the link" and paste
the link into a source "Dropbox link". pishow downloads the folder as ZIP and takes the
pictures out; that is the whole folder at every sync, so keep the interval long (default
6 hours). Dropbox refuses ZIP downloads of very large folders.

**Webcams and pictures on the web:** add a source "Picture address" with the address of
one picture (also cameras in your network such as `http://192.168.1.20/snapshot.jpg`);
add one source per address. There is no sync: the frame asks the address about 10
seconds before the picture's turn and loads it again only when it changed. If the
address does not answer, the frame skips the picture. For HTTPS addresses whose
certificate is self-signed, “Verify the HTTPS certificate” can be switched off for that
source. To show a webcam regularly between the photos, set
"Fetch every … pictures" for it under **Settings › Slideshow**; the overlay
placeholder `{age}` shows "5 min ago".

**Webcam directories:** add a source "Webcam directory" and choose a directory. The sync
reads its list of cameras (each camera is one picture); the frame loads each picture about
10 seconds before its turn, keeps it only in memory and skips it when it is dark at
night. The screen always shows the camera, its place, the age of the picture and the
credit of the directory, and never cuts the picture. "Filter" keeps only cameras whose
name or place contains one of the words, separated by commas (`Tirol, Garda`). The spotlight "Webcams" in
the live view shows only webcams.

| Directory | Cameras | API key | Credit on the screen |
|---|---|---|---|
| foto-webcam.eu | Alps, about 350 | – | www.foto-webcam.eu |
| Statens vegvesen | roads in Norway, about 900 | – | Statens vegvesen, NLOD |
| Fintraffic | roads in Finland, about 2,000 views | – | Fintraffic / digitraffic.fi, CC BY 4.0 |
| Trafikverket | roads in Sweden, about 1,500 | free, [api.trafikinfo.trafikverket.se](https://api.trafikinfo.trafikverket.se/) | Trafikverket, CC0 |
| ČHMÚ | weather cameras in Czechia, about 100 | – | ČHMÚ, CC BY 4.0 |
| ARSO | weather cameras in Slovenia, about 190 views | – | Vir: ARSO |
| MeteoGalicia | coast and mountains of Galicia, about 35 | – | MeteoGalicia, CC BY-SA 4.0 |
| Open Data Hub | South Tyrol and Dolomites, about 170 | – | Open Data Hub Südtirol, CC0 |
| HPWREN | mountains in California, about 180 | – | HPWREN, hpwren.ucsd.edu |
| National Park Service | US national parks, about 190 | free, [nps.gov/subjects/developer](https://www.nps.gov/subjects/developer/) | National Park Service |
| Windy | worldwide, up to 1,000 (small pictures with the free key) | free, [api.windy.com](https://api.windy.com/) | Webcams provided by windy.com |

Each frame uses a key of its own; enter it on the page of the source. Only directories
whose operators publish the pictures for reuse are built in
([ADR 0081](docs/adr/0081-webcam-directories.md)).

**Mixing sources:** under **Settings › Slideshow**, "Weight the sources by hand" gives
each source its share however many pictures it has: a slider per source (rare … often),
and a bar shows the share of each source while you move it. Off, every picture comes
equally often.

**Favorites and hidden pictures:** the heart in the live view or on the picture page marks
a favorite; favorites come 4 times as often (Settings › Slideshow › Show favorites more
often, on by default). "Show new pictures more often" does the same for the 30 days after
a picture came to the frame. "Hide" takes a picture out of the slideshow: its path goes
into "Hide pictures with these words" (Settings › Slideshow); delete the line or select
"Show again" on the picture page to bring it back.

**Google Photos/Drive, iCloud, OneDrive, Amazon Photos:** not built in. Their shared links
can only be read with an account, an API key or undocumented web pages that change
without notice ([ADR 0015](docs/adr/0015-public-links-of-cloud-services.md)). Let their
desktop app synchronize a folder to a computer or NAS and add that as SMB or WebDAV source.

**Nextcloud with an account:** create an app password (Settings › Personal › Security) and
use the WebDAV address `https://<server>/remote.php/dav/files/<user>/`, the folder as path.
pishow never writes to a source, but the account could.

## Operation

### Commands

```sh
pishow doctor                       # display outputs, KMS, GPU/OpenGL, CEC, rclone, HEIC
sudo pishow passwd                  # set a new admin password
sudo pishow token                   # show the API token (--renew for a new one)
sudo pishow scan                    # read all sources now
systemctl status pishow-display pishow-server
journalctl -u pishow-display -u pishow-server -f
```

### Forgotten password

There is one admin password and no user name. It is stored only as a hash in
`/etc/pishow/credentials.toml`. To set a new one:

- **With the SD card in any computer:** create the file `pishow-password.txt` on the boot
  partition (the one that shows up on Windows/macOS, with `config.txt`), write the new
  password into the first line (at least 8 characters), put the card back and start the Pi.
  pishow sets the password at boot and deletes the file. An empty file removes the
  password; the web interface then asks the first visitor to choose one.
- **On the Pi:** `sudo pishow passwd`.

The API token is in the same file; `sudo pishow token --renew` replaces it.

### Local pictures

The simplest way: **Settings › Picture sources › Upload pictures** (several at once, or
drag them onto the box). They are stored in `/var/lib/pishow/uploads` and shown at once.
For many pictures, a folder or a USB disk is better:

The services run as the user `pishow`, which needs read access to the folder.

- **On the SD card:** `sudo mkdir -p /srv/pictures`, copy the pictures there (e.g.
  `scp -r ~/Pictures/frame <user>@pishow.local:` and then
  `sudo cp -r ~/frame/. /srv/pictures/`), and add `/srv/pictures` as a local source.
- **USB disk or stick:** Raspberry Pi OS Lite does not mount it by itself. Find its UUID
  with `lsblk -f`, then:

  ```sh
  sudo mkdir -p /mnt/pictures
  echo 'UUID=<uuid> /mnt/pictures auto ro,nofail,x-systemd.device-timeout=10s,umask=022 0 0' | sudo tee -a /etc/fstab
  sudo systemctl daemon-reload && sudo mount /mnt/pictures
  ```

  `umask=022` makes FAT/exFAT/NTFS disks readable for everyone; for ext4 drop it and make
  the folder readable (`sudo chmod -R a+rX /mnt/pictures`). `nofail` lets the Pi boot
  without the disk; pishow keeps the pictures in its index while the disk is missing.
  Add `/mnt/pictures` as a local source.

### Sleep (Raspberry Pi 5)

On a Pi 5, Pi 500 or CM5 pishow can suspend the whole Pi while the display schedule has
the screen off: about 0.15 W instead of about 2.3 W, and it is back in under a second at
the on time. Raspberry Pi OS offers suspend as a beta for now:

1. `sudo apt update && sudo apt full-upgrade`, reboot.
2. `sudo raspi-config` › Advanced Options › enable the beta, reboot.
3. `pishow doctor` shows `sleep: yes`.
4. Settings › Display: switch on the schedule and **Put the Pi to sleep while the display
   is off**.

While it sleeps, the web interface, the API and synchronization are unreachable;
synchronization catches up afterwards. To keep it awake one evening, switch the display
on in the web interface (it stays on until the next switching time). The power button
wakes it for 10 minutes. With automatic updates on, it stays awake during the update
window. Older Pis do not offer the setting.

### Data and backup

| Path | Content |
|---|---|
| `/etc/pishow/` | `config.toml` settings, `credentials.toml` admin password hash, API token and source passwords |
| `/etc/pishow.env` | Root-owned service settings |
| `/var/lib/pishow/pishow.db` | picture index and history |
| `/var/lib/pishow/library/` | cache of remote folders, copies of Dropbox links (webcam pictures and picture addresses stay in memory) |
| `/var/lib/pishow/uploads/` | pictures uploaded in the web interface and the pictures included at the first start (back them up!) |
| `/var/lib/pishow/cache/` | thumbnails (can be deleted) |
| `/opt/pishow/` | the program (one folder per installed version) |

A backup of `/etc/pishow` and `/var/lib/pishow/uploads` is enough to set up a frame
again; remote sources synchronize themselves. Settings › System › Settings backup
downloads the settings as a file (without secrets, or encrypted with them) and restores
them on the same or a new frame. Uploaded pictures are not in that file.

### Rollback

```sh
curl -fsSLO https://github.com/reschcloud/pishow/releases/latest/download/install.sh
sudo sh install.sh --rollback
```

switches back to the previously installed version (the last three are kept).

### HTTPS

The settings, the sign-in and the API token work only over HTTPS; `http://…` forwards
there. The live view (also from the QR code on the screen) and the API without a token
also work over HTTP, so that guests meet no certificate warning. The Pi creates
its own certificate at the first start (valid 10 years, renewed by itself). Browsers do
not know it and warn once per device: compare the fingerprint under **Settings › System ›
HTTPS certificate** and accept it. Scripts use `curl -k` (see Settings › System › API). To avoid
the warning, upload your own certificate and key (PEM) on the same page, for example from
your own certificate authority for the name of the frame.

### Cache

Nextcloud, WebDAV, SFTP, SMB, Immich and PhotoPrism folders are not copied. A sync reads only the list of
pictures; the frame loads a picture when it shows it (the next 3 while the current one is
on screen), reads its picture info and by default keeps a copy scaled to the screen.
A larger screen later loads the pictures again. Loaded pictures stay in the cache until it
is full; then the pictures loaded first leave first. Without network the frame shows the
cached pictures. What is deleted at the source leaves the frame at the next sync, also
when it is most of the folder. The page of a source shows how many of its pictures are
cached and empties its part of the cache; deleting a source deletes its pictures on the
frame.
**Settings › System › Storage** sets on/off, the size (0: automatic, half the card), the
storage place (SD card or USB drive), whether pictures are scaled down before storing and
the JPEG quality (1–100, default 90) used for that, and the largest picture file the
frame loads from any source. Without scaling, the cache keeps the
original files. Changing scaling or quality loads cached pictures again when needed.

**A USB stick or disk as cache drive** spares the SD card: plug it in and choose
**Settings › System › Storage › USB drive for the cache › Erase and use as cache drive**. The frame
erases it (ext4, label `pishow-cache`) and uses it only for the cache; from then on it is
mounted whenever it is plugged in, also after a restart. Before you pull it out, choose
**Remove safely**; without the drive the frame uses the SD card until it is back. Only USB
drives can be erased there, never the drive the system runs from. A drive you mounted
yourself below `/media` or `/mnt` also works (the user `pishow` must be allowed to write;
for FAT/exFAT sticks mount with `uid=pishow`).

### WLAN

**Settings › WLAN** shows the network the frame uses, the networks around and up to 3
saved ones; there you add a network, connect to another network (also hidden ones), move
one up or remove one. Without a connection the frame tries the saved networks in this
order. This needs
NetworkManager, which Raspberry Pi OS uses since bookworm.

When the frame finds no network for 90 seconds (new place, new router), it opens its own
WLAN `pishow-xxxx` and shows on the screen a QR code to join it (name and password are
written below) and a second one for `https://10.42.0.1/`. Choose your WLAN there; the
frame switches at once, so connect your phone to your own WLAN again. If the connection
fails, the setup WLAN comes back after about a minute. Without visitors the frame tries
the known networks again every 10 minutes. The setup WLAN can be switched off on the same
page.

### Reverse proxy and TLS

pishow is meant for the home network. To reach it from outside, put it behind a reverse
proxy with a certificate. The proxy must talk HTTPS to the Pi, otherwise the settings stay
closed. Example for **Caddy**:

```
pishow.example.org {
    reverse_proxy https://<pi-address>:443 {
        transport http {
            tls_insecure_skip_verify
        }
    }
}
```

### VPN (WireGuard)

A frame at someone else's home can reach your pictures (Nextcloud, SFTP, SMB in your
network) and be reached by you through WireGuard. pishow does not set this up itself; on
Raspberry Pi OS (bookworm or newer) NetworkManager does it with a few commands.

1. Create a WireGuard connection for the frame on your router or VPN server and download
   its configuration file (FRITZ!Box: Internet › Permit Access › VPN (WireGuard) › Add
   connection › single device). Name it like the connection should be called, at most
   15 characters, e.g. `wg-home.conf`.
2. Copy it to the Pi and import it:

   ```sh
   scp wg-home.conf <user>@pishow.local:
   ssh <user>@pishow.local
   sudo nmcli connection import type wireguard file wg-home.conf
   sudo nmcli connection modify wg-home connection.autoconnect yes
   rm wg-home.conf   # contains the private key; NetworkManager keeps its own copy
   ```

3. Check it: `nmcli connection show --active` lists `wg-home`;
   `sudo apt install wireguard-tools && sudo wg show` shows a recent "latest handshake".

Notes:

- **The two networks need different address ranges.** If the frame's network and your
  home network both use e.g. `192.168.178.0/24` (the FRITZ!Box default), the frame cannot
  reach your home network and may lose its own; change the range of one router.
- `AllowedIPs` decides what goes through the tunnel: your home network only (e.g.
  `192.168.178.0/24`) is enough for the picture sources; `0.0.0.0/0` sends all traffic of
  the frame through your home connection.
- Picture sources then use the addresses of your home network. Names such as
  `nextcloud.fritz.box` need the `DNS =` line of the configuration file.
- The web interface listens on all interfaces, so you reach it at the frame's VPN address
  as well (`ip -4 addr show wg-home`).
- Off: `sudo nmcli connection down wg-home`; remove: `sudo nmcli connection delete
  wg-home`.
- Without NetworkManager (systems upgraded from bullseye): `sudo apt install
  wireguard-tools`, copy the file to `/etc/wireguard/wg0.conf` (mode 0600) and run
  `sudo systemctl enable --now wg-quick@wg0`; a `DNS =` line then needs `sudo apt install
  openresolv`.

### Troubleshooting

- **Black screen, frame not shown:** `pishow doctor` must list a connected output. A TV that
  is off at boot may not report itself; pishow retries every few seconds. To force a mode,
  add e.g. `video=HDMI-A-1:1920x1080@60D` to `/boot/firmware/cmdline.txt` and reboot.
- **The screen shows the console, the log says "EGL not initialized", or the screen stays
  black:** Mesa's EGL/GBM or OpenGL libraries are missing (`pishow doctor` shows
  `egl: missing`). Install them with
  `sudo apt install libgl1-mesa-dri libegl-mesa0 libgbm1 libegl1 libgles2 libgl1 libopengl0` and run
  `sudo systemctl restart pishow-display`; installs from 0.0.7 on include them.
- **Monitor above 2048 pixels on a Pi 1–3 or Zero:** their GPU draws at most 2048×2048
  pixels (Pi 4/5: 4096), so pishow picks the largest mode of the monitor that fits (e.g.
  1920×1080 instead of 2560×1440) and says so in the log and in `pishow doctor`.
- **A desktop is running:** the frame needs the console; `sudo raspi-config` › System ›
  Boot › Console, or let the installer switch it.
- **TV does not switch off:** not every TV supports HDMI-CEC; enable it in the TV's
  menu (Anynet+, SimpLink, Bravia Sync, …). Monitors without CEC go into standby.
- **Shutdown in the web interface does nothing:** the sudoers rule from `install.sh` is
  missing; run the installer again.
- **Local folder shows no pictures:** the services run as the user `pishow`, which cannot
  read home folders (`/home/<user>` is private). Use a folder like `/srv/pictures`, or
  grant read access: `sudo setfacl -R -m u:pishow:rX /home/<user>/Pictures` and
  `sudo setfacl -m u:pishow:x /home/<user>`.
- **Sync fails:** Settings › Picture sources › the source shows the error and the log of
  the last run. "Test connection" checks address and password.

## Development

Instructions for development and for coding agents are in [AGENTS.md](AGENTS.md),
decisions with their reasons in [docs/adr/](docs/adr/README.md).

```sh
git clone https://github.com/reschcloud/pishow.git
cd pishow
python3 -m venv .venv && .venv/bin/pip install -e '.[dev,display]'
.venv/bin/pytest -q
sudo sh install.sh --source .     # on a Pi: install the checkout
```

## License

pishow is licensed under the [European Union Public Licence 1.2](LICENSE)
(EUPL-1.2). Third-party components and their licenses are listed in
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
