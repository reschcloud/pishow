# UI review: wording, terminology and help texts

- **Date:** 2026-12-17
- **Scope:** Running pishow web interface (0.3.3), read-only, in English and German.
- **Pages reviewed:** `/`, `/settings`, `/settings/slideshow`, `/settings/overlay`, `/settings/display`, `/settings/sources`, `/settings/system`, `/settings/wifi`, `/settings/api`, `/settings/uploads`, `/settings/hidden`, `/help`, `/login`, the image detail page, the source detail page and every source form (`/settings/sources/new?type=…` for local, Nextcloud share, Dropbox link, SMB, WebDAV, SFTP and image URL).
- **Method:** Chromium via Playwright with `pishow_lang` set to `en` or `de` in separate browser contexts; rendered page text, form labels, help texts, option lists and source detail pages were compared with `src/pishow/locales/de.json`, `src/pishow/locales/en.json` and the templates. No form was submitted, no setting changed, no action triggered and no logout performed. No personal data, names, addresses, credentials or screenshots are included here.
- **Known stale item:** The running 0.3.3 build still shows the Ken Burns setting and its help item. The removal is already in the working tree. This is noted at the end as a known stale item and is not counted as a main finding.

## Summary

| ID | Severity | Area | Finding |
| --- | --- | --- | --- |
| F01 | High | Source form / help | Dropbox deletion option has a fragment label, an empty help text, and contradicts the help statement that deleted pictures are always deleted on the frame. |
| F02 | High | Sources / German | Upload help names the target source “Hochgeladen”, but the UI calls the source “Uploads”. |
| F03 | Medium | System › Cache | Several inconsistent or ambiguous terms: “Caching aktivieren” vs “Use the cache”, “Storage place”, duplicated “Own size”, ambiguous “1 GB on the drive”. |
| F04 | Medium | Overlay | Placeholders are called “details” / “Angaben” in the UI but “placeholders” / “Platzhalter” in help; English chip labels start lowercase. |
| F05 | Medium | Help accuracy | Help says cached pictures stay on the SD card and that notifications report a “full” SD card; the UI supports a USB cache drive and reports an “almost full” card. |
| F06 | Medium | Help style | Several help texts are telegraphic fragments that are easy to misread (“0: never.”, “Same times: at any time.”, “Empty field: …”). |
| F07 | Medium | Slideshow › Fit | Fit help has incomplete comparisons and jargon (“aspect ratio”, “crops”). |
| F08 | Medium | Screen settings | “Switch the screen by a schedule”, “A switch by hand …” and an unexplained startup-address duration; internal `LANG` / `pishow.env` details in normal UI. |
| F09 | Medium | API page | German fragment “Bildschirm wieder nach Zeitplan”; “resume / weiter / Continue” mismatch; API token location is vague. |
| F10 | Medium | Source form fields | Ambiguous “Share” without help, “Server-Art”, “User (optional)” vs “User name”, and “Nextcloud share (link)” vs the actual type name “Nextcloud/ownCloud share (link)”. |
| F11 | Medium | USB | “USB stick / USB disk / USB drive” mixed; non-idiomatic “plug out”; an error text refers to a control that does not exist. |
| F12 | Medium | Sources | Local source called three different things; “Connect a picture source” vs “Add a picture source”. |
| F13 | Medium | Messages / pluralization | Missing singular forms and missing nouns in `test_found`, `msg_upload_rejected`, `state_offline` and `n_broken`. |
| F14 | Medium | Performance | German “höchstens {value}” translates “highest {value}” with the wrong meaning; “Skalieren {scale}” is awkward. |
| F15 | Low | Slideshow › Hide | Exclude help mentions only title and keywords, but all picture metadata is searched; “capital letters do not matter” is colloquial and imprecise. |
| F16 | Low | Certificate help | “With your own certificate … the browser does not warn” overclaims; fingerprint help has awkward English. |
| F17 | Low | Favorites | “Show this picture more often” promises an effect that only exists in random order; “Remove from the favorites” is unidiomatic. |
| F18 | Low | Image page / units | “File” / “Datei” vs “Dateiname”; sizes have no unit; “Map” / “Karte” is a noun on an action button. |
| F19 | Low | Help prose | Awkward formulations such as “The picture source is always correct”, “Other possibility…”, “at your family”; footer update link says “Install” but only navigates. |
| F20 | Low | Consistency / capitalization | “off” vs “Off” / “ausgeschaltet” vs “Ausgeschaltet”; “covered edges” vs “covered screen edges”; “Time on the screen” vs “Anzeigedauer”; host name vs hostname. |
| F21 | Nit | Known stale item | Ken Burns setting and help item are still visible in 0.3.3. |

---

## Detailed findings

### F01 – Dropbox deletion option is unclear, has no help, and contradicts the help page (High)

**Where:** `/settings/sources/new?type=dropbox_link` (and the edit page of an existing Dropbox source), `f_source_mode`, `h_source_mode`, `o_mode_mirror`, `o_mode_copy`; `/help#sources`.

**Current text:**

- EN label: “Pictures deleted in the picture source”
- EN options: “Delete them on the frame too” / “Keep them on the frame”
- EN help: *(empty)*
- DE label: “In der Bildquelle gelöschte Bilder”
- DE options: “Auch auf dem Bilderrahmen löschen” / “Auf dem Bilderrahmen behalten”
- DE help: *(empty)*
- Help page EN: “The picture source is always correct: a picture that is deleted there is also deleted on the frame at the next sync.”
- Help page DE: “Die Bildquelle gilt immer: Ein Bild, das dort gelöscht wird, löscht der Bilderrahmen beim nächsten Abgleich auch.”

**Problem:** The label is a noun fragment, not a question or instruction. The two options describe a destructive choice but do not say what happens to the local copy. `h_source_mode` is present as an empty key in both locales, so the form renders no help. The help page says deletion always propagates, which contradicts the “Keep them on the frame” choice. This is the most consequential wording gap because it affects whether pictures disappear from the frame.

**Suggested text:**

- EN label: “When pictures are deleted in the picture source”
- EN option mirror: “Also delete them on the frame”
- EN option copy: “Keep them on the frame”
- EN help: “Also delete them on the frame: the frame deletes its local copy at the next sync. Keep them on the frame: the local copy stays on the frame. The picture source itself does not change.” (Maintainer note: the mirror sync deletes at most half of the local files per run, at least 20, `--max-delete`; the help must not promise a complete deletion in one sync.)
- DE label: “Gelöschte Bilder in der Bildquelle”
- DE option mirror: “Auch auf dem Bilderrahmen löschen”
- DE option copy: “Auf dem Bilderrahmen behalten”
- DE help: “Auch auf dem Bilderrahmen löschen: Der Bilderrahmen löscht seine Kopie beim nächsten Abgleich. Auf dem Bilderrahmen behalten: Die Kopie bleibt auf dem Bilderrahmen. Die Bildquelle selbst ändert sich nicht.”
- Help page: qualify the “picture source is always correct” sentence, for example: “For network folders and share links, a picture deleted in the picture source is also deleted on the frame at the next sync. A Dropbox link can keep the pictures on the frame; see the settings of the picture source.”

### F02 – Upload help names the source “Hochgeladen”, but the source is called “Uploads” (High)

**Where:** `/settings/sources`, `upload_help` (German), source list and upload form.

**Current text:**

- EN: “Up to {n} pictures at one time (JPEG, PNG, WebP, HEIC and others, 100 MB each or less). You can also drag pictures here. They go into the picture source “Uploads”. The example pictures then switch off.”
- DE: “Bis zu {n} Bilder auf einmal (JPEG, PNG, WebP, HEIC und andere, je höchstens 100 MB). Bilder auch hierher ziehen. Sie kommen in die Bildquelle „Hochgeladen“. Die Beispielbilder schalten sich dann aus.”

**Problem:** The source is displayed as “Uploads” in both languages, including the German page. The German help text sends users to a source named “Hochgeladen” that does not exist under that name. In both languages “the example pictures then switch off” / “Die Beispielbilder schalten sich dann aus” is colloquial and anthropomorphic; “100 MB each or less” is awkward.

**Suggested text:**

- EN: “Up to {n} pictures at once (JPEG, PNG, WebP, HEIC or similar; max. 100 MB each). You can also drag pictures here. They go into the picture source “Uploads”. The frame then stops showing the example pictures.”
- DE: “Bis zu {n} Bilder auf einmal (JPEG, PNG, WebP, HEIC oder ähnlich; je höchstens 100 MB). Bilder auch hierher ziehen. Die Bilder kommen in die Bildquelle „Uploads“. Der Bilderrahmen zeigt dann keine Beispielbilder mehr.”

### F03 – Cache card: inconsistent terms, duplicated label and ambiguous help (Medium)

**Where:** `/settings/system` › Cache.

**Current text:**

- `f_system_cache`: EN “Use the cache” / DE “Caching aktivieren”
- `f_system_cache_dir`: EN “Storage place” / DE “Speicherort”
- `f_system_cache_size`: EN “Size” / DE “Größe”; option `o_cache_size_custom`: EN “Own size” / DE “Eigene Größe”
- `f_system_cache_gb`: EN “Own size” / DE “Eigene Größe” (shown when “Own size” is selected)
- `h_system_cache_gb`: EN “When the cache is full, the frame deletes the pictures that it loaded first. 1 GB on the drive always stays free.” / DE “Ist der Cache voll, löscht der Bilderrahmen zuerst die Bilder, die er zuerst geladen hat. 1 GB auf dem Laufwerk bleibt immer frei.”
- `h_system_cache`: EN “On: the frame loads a picture only one time and shows it also without network.” / DE “Ein: Der Bilderrahmen lädt ein Bild nur einmal und zeigt es auch ohne Netz.”

**Problem:**

- German uses the jargon “Caching aktivieren” while English uses “Use the cache”; the fixed term is “Cache”.
- “Storage place” is not idiomatic English for a cache location.
- The select option and the number field are both called “Own size” / “Eigene Größe”; the field label does not tell the user that the value is in GB (the unit appears separately, but the label is repeated verbatim).
- “1 GB on the drive always stays free” does not say whether “the drive” means the SD card, the USB cache drive or the selected storage location.
- “shows it also without network” has an unnatural word order.

**Suggested text:**

- `f_system_cache`: DE “Cache verwenden” (matching EN “Use the cache”).
- `f_system_cache_dir`: EN “Cache location” (or “Storage location”).
- `o_cache_size_custom`: EN “Custom size” / DE “Eigene Größe”; field `f_system_cache_gb`: EN “Custom size” / DE “Größe in GB” (or “Eigene Größe in GB”). Prefer one distinct label for the field.
- `h_system_cache_gb`: EN “When the cache is full, the frame deletes the pictures it loaded first. 1 GB of the selected storage location always stays free.” / DE “Ist der Cache voll, löscht der Bilderrahmen zuerst die Bilder, die er zuerst geladen hat. 1 GB des gewählten Speicherorts bleiben immer frei.”
- `h_system_cache`: EN “For picture sources in the network and in the cloud. On: the frame loads a picture once and also shows it without a network. Off: it loads each picture again every time.” / DE “Für Bildquellen im Netz und in der Cloud. Ein: Der Bilderrahmen lädt ein Bild nur einmal und zeigt es auch ohne Netz. Aus: Er lädt jedes Bild jedes Mal neu.”

### F04 – Overlay placeholder terminology and capitalization are inconsistent (Medium)

**Where:** `/settings/overlay`, `placeholders_title`, `placeholders_help`, `p_*`, `h_overlay_template`; `/help#overlay`.

**Current text:**

- `placeholders_title`: EN “Add details” / DE “Angaben einfügen”
- `placeholders_help`: EN “Click to put the detail at the cursor. If a picture does not have a detail, the frame leaves it out.” / DE “Anklicken, um die Angabe an der Stelle des Cursors einzufügen. Fehlt eine Angabe bei einem Bild, lässt der Bilderrahmen sie weg.”
- Help page: EN “Placeholders are in curly brackets, for example {title}, {date} or {place}. Click a placeholder to put it in.” / DE “Platzhalter stehen in geschweiften Klammern, z. B. {title}, {date} oder {place}. Ein Klick auf einen Platzhalter fügt ihn ein.”
- Chips EN: “title”, “description”, “date taken, long”, “date taken, short”, “time taken”, “year”, “month”, “e.g. “3 years ago””, “camera”, “lens”, “exposure, aperture, ISO, focal length”, “keywords”, “stars”, “place (for example from Lightroom or digiKam)”, “file name”, “folder”, “picture source name”.
- Chips DE: “Titel”, “Beschreibung”, “Aufnahmedatum, lang”, …

**Problem:** The same UI element is called “detail” / “Angabe” in the settings card and “placeholder” / “Platzhalter” in the help page. English chip labels are lowercase while German nouns are capitalized; the chips read like field keys rather than UI labels. “Click to put the detail…” is also awkward English.

**Suggested text:**

- Use “placeholder” / “Platzhalter” everywhere:
  - EN title: “Add placeholders”; help: “Click to insert the placeholder at the cursor. If a picture has no value for it, the frame leaves it out.”
  - DE title: “Platzhalter einfügen”; help: “Anklicken, um den Platzhalter an der Cursorposition einzufügen. Fehlt die Angabe bei einem Bild, lässt der Bilderrahmen sie weg.”
- Use consistent sentence case for English chip labels: “Title”, “Description”, “Date taken, long”, “Date taken, short”, “Time taken”, “Year”, “Month”, “Camera”, “Lens”, “Exposure”, “Keywords”, “Stars”, “Place”, “File name”, “Folder”, “Picture source name”; keep the example hints in a separate muted part or capitalise them as labels too.
- `h_overlay_template`: DE “Jede Zeile hier ist eine Zeile auf dem Bild. Unten auswählen, welche Angaben eingefügt werden.” (instead of “was dazukommen soll”).

### F05 – Help texts contradict current cache and notification behavior (Medium)

**Where:** `/help#sources` (cache item), `/help#updates` (notifications item); `/settings/system` › Notifications.

**Current text:**

- Help EN: “Cache: loaded pictures stay on the SD card until the space is full.”
- Help DE: “Cache: Geladene Bilder bleiben auf der SD-Karte, bis der Platz voll ist.”
- Help EN: “Notifications: … The frame reports failed picture sources, a full SD card, a screen without pictures and updates.”
- Help DE: “Benachrichtigungen: … Der Bilderrahmen meldet ausgefallene Bildquellen, eine volle SD-Karte, einen Bildschirm ohne Bilder und Updates.”
- Notifications help EN: “Problems are: a picture source fails, the SD card is almost full, or the screen shows no pictures.”
- Notifications help DE: “Probleme sind: Eine Bildquelle fällt aus, die SD-Karte ist fast voll oder der Bildschirm zeigt keine Bilder.”

**Problem:** Cached pictures can be stored on a USB cache drive, which is a supported setting and is active on the reviewed frame. The help page also says notifications report a “full” SD card, while the notification trigger and the settings help say “almost full” / “fast voll”. Both are factual mismatches between help topics and the actual settings.

**Suggested text:**

- Help cache:
  - EN: “Cache: loaded pictures stay in the cache, on the SD card or a USB drive, until the space is full. Then the frame deletes the pictures that it loaded first. Without a network, it shows the pictures in the cache. Size, use and on/off: Settings › System. To empty the cache of one picture source: open the picture source.”
  - DE: “Cache: Geladene Bilder bleiben im Cache, auf der SD-Karte oder einem USB-Laufwerk, bis der Platz voll ist. Dann löscht der Bilderrahmen zuerst die Bilder, die er zuerst geladen hat. Ohne Netz zeigt er die Bilder im Cache. Größe, Belegung und Ein/Aus: Einstellungen › System. Cache einer Bildquelle leeren: die Bildquelle öffnen.”
- Help notifications:
  - EN: “… The frame reports failed picture sources, an almost full SD card, a screen without pictures and updates.”
  - DE: “… Der Bilderrahmen meldet ausgefallene Bildquellen, eine fast volle SD-Karte, einen Bildschirm ohne Bilder und Updates.”

### F06 – Telegraphic help fragments are ambiguous (Medium)

**Where:** `/settings/display` (`h_system_update_until`), `/settings/overlay` (`h_overlay_qr_text`), `/settings/system` (`h_notify_token`, `h_system_name`, `h_system_auto_update`), `/settings/sources/new?type=image_url` (`h_source_max_age_min`).

**Current text and problem:**

- `h_source_max_age_min`: EN “If the picture does not change for this long (camera off), it is no longer shown. 0: never.” / DE “Ändert sich das Bild so lange nicht (Kamera aus), wird es nicht mehr gezeigt. 0: nie.” — “0: never” can be misread as “never show the picture” instead of “never stop showing it”. The passive “is no longer shown” / “wird … gezeigt” also hides who acts.
- `h_system_update_until`: EN “Local time. A time window past midnight is possible. Same times: at any time.” / DE “Ortszeit. Ein Zeitfenster über Mitternacht ist möglich. Gleiche Zeiten: zu jeder Uhrzeit.” — “Same times: at any time” is a fragment and does not say what the frame does.
- `h_system_auto_update`: EN “Only in the time window below and only with the daily check.” / DE “Nur im Zeitfenster unten und nur mit der täglichen Suche.” — “the daily check” / “der täglichen Suche” does not match the label “Look for new versions every day” / “Jeden Tag nach neuen Versionen suchen” and sounds like a separate feature.
- `h_overlay_qr_text`: EN “Empty field: the default again.” / DE “Leeres Feld: wieder der Standard.”
- `h_notify_token`: EN “Empty field: the token does not change.” / DE “Leeres Feld: Das Token bleibt unverändert.”
- `h_system_name`: EN “Empty: the host name.” / DE “Leer: der Hostname.”

**Suggested text:**

- `h_source_max_age_min`:
  - EN: “The frame stops showing the picture when it does not change for this long (for example, when the camera is off). 0: no limit.”
  - DE: “Der Bilderrahmen zeigt das Bild nicht mehr, wenn es sich so lange nicht ändert (z. B. wenn die Kamera aus ist). 0: kein Limit.”
- `h_system_update_until`:
  - EN: “Local time. The time window can cross midnight. If both times are the same, the frame can update at any time.”
  - DE: “Ortszeit. Das Zeitfenster darf über Mitternacht gehen. Wenn beide Zeiten gleich sind, kann der Bilderrahmen jederzeit aktualisieren.”
- `h_system_auto_update`:
  - EN: “Works only inside the time window below and only when “Look for new versions every day” is on. The screen is dark for about 1 minute. If the new version does not start, the old version comes back.”
  - DE: “Gilt nur im Zeitfenster unten und nur, wenn „Jeden Tag nach neuen Versionen suchen“ eingeschaltet ist. Der Bildschirm ist etwa 1 Minute dunkel. Wenn die neue Version nicht startet, kommt die alte Version zurück.”
- `h_overlay_qr_text`:
  - EN: “Default: the address of the live view. For other content, enter the text or the address. Leave the field empty to use the default again.”
  - DE: “Standard: die Adresse der Live-Ansicht. Für einen anderen Inhalt den Text oder die Adresse eingeben. Leer lassen, um wieder den Standard zu verwenden.”
- `h_notify_token`:
  - EN: “From @BotFather. The frame does not show the token again. Leave the field empty to keep the token.”
  - DE: “Von @BotFather. Der Bilderrahmen zeigt das Token nicht wieder an. Leer lassen, um das Token zu behalten.”
- `h_system_name`:
  - EN: “Shown in the header, in the browser tab and in messages. Leave empty to use the host name.”
  - DE: “Steht in der Kopfzeile, im Browser-Tab und in Nachrichten. Leer lassen, um den Hostnamen zu verwenden.”

### F07 – Fit-to-screen help has incomplete comparisons and jargon (Medium)

**Where:** `/settings/slideshow` › Fit to the screen, `h_slideshow_fit`, `o_fit_cover`, `f_slideshow_fit`.

**Current text:**

- EN help: “For pictures with an aspect ratio that is not the same as the screen. “Automatic”: pictures in the format of the screen fill it. The other pictures get a blurred background.”
- DE help: “Für Bilder mit einem anderen Seitenverhältnis als der Bildschirm. „Automatisch“: Bilder im Format des Bildschirms füllen ihn, die anderen erhalten einen unscharfen Hintergrund.”
- EN option: “Fill the screen (crops)”
- DE option: “Bildschirm füllen (beschneidet)”

**Problem:** The first sentence is a fragment; the German comparison “als der Bildschirm” lacks a verb/possessive and is grammatically incomplete. “Aspect ratio” and “crops” are jargon for a household audience. “Automatic” as an option has no visible effect description in the option itself.

**Suggested text:**

- EN help: “Controls pictures that have a different shape than the screen. “Automatic”: pictures in the screen format fill the screen; other pictures get a blurred background. “Whole picture, black bars”: the whole picture stays visible. “Fill the screen (cuts off the edges)”: the picture fills the screen, but parts of the edges are cut off.”
- DE help: “Steuert Bilder, die ein anderes Format als der Bildschirm haben. „Automatisch“: Bilder im Format des Bildschirms füllen ihn, andere Bilder erhalten einen unscharfen Hintergrund. „Ganzes Bild, schwarze Ränder“: Das ganze Bild bleibt sichtbar. „Bildschirm füllen (schneidet Ränder ab)“: Das Bild füllt den Bildschirm, aber Teile der Ränder werden abgeschnitten.”
- Option `o_fit_cover`: EN “Fill the screen (cuts off edges)” / DE “Bildschirm füllen (schneidet Ränder ab)”.

### F08 – Screen settings wording and one unexplained duration (Medium)

**Where:** `/settings/display`, `f_display_schedule_enabled`, `h_display_off_time`, `f_display_startup_info_s`, `h_display_language`.

**Current text:**

- `f_display_schedule_enabled`: EN “Switch the screen by a schedule” / DE “Bildschirm nach Zeitplan schalten”
- `h_display_off_time`: EN “Times after midnight are possible. A switch by hand stays until the next switching time.” / DE “Zeiten nach Mitternacht sind möglich. Ein Schalten von Hand gilt bis zur nächsten Schaltzeit.”
- `f_display_startup_info_s`: EN “Show the address for phone and computer after switch-on” / DE “Adresse für Handy und Computer nach dem Einschalten zeigen”; unit `s`, no help.
- `h_display_language`: EN ““Automatic”: the language of the system (LANG in /etc/pishow/pishow.env). The installer takes it from Raspberry Pi OS.” / DE “„Automatisch“: die Sprache des Systems (LANG in /etc/pishow/pishow.env). Der Installer übernimmt sie aus Raspberry Pi OS.”

**Problem:**

- “Switch the screen by a schedule” is not idiomatic; “by” suggests an agent.
- “A switch by hand stays until…” and “Ein Schalten von Hand gilt…” are nominal style and do not say who switches. “Times after midnight are possible” is awkward.
- The startup-address duration is a confusing setting: users cannot tell what is shown, or that 0 disables it. The label is long and does not name the unit context (the unit `s` appears after the input, which is easy to miss).
- The language help exposes internal configuration details (`LANG`, `/etc/pishow/pishow.env`, “installer”) in a normal settings card.

**Suggested text:**

- `f_display_schedule_enabled`: EN “Switch the screen on a schedule” / DE “Bildschirm nach Zeitplan ein- und ausschalten”.
- `h_display_off_time`: EN “Times after midnight are possible. If the screen is switched by hand, the frame keeps that state until the next scheduled switch.” / DE “Zeiten nach Mitternacht sind möglich. Der Bilderrahmen behält eine manuelle Schaltung bis zur nächsten Schaltzeit bei.”
- `f_display_startup_info_s`: EN “Show the web addresses after switch-on” / DE “Web-Adressen nach dem Einschalten zeigen”; add `h_display_startup_info_s`: EN “Shows the picture count and the web addresses of the frame on the screen for this many seconds after switch-on. 0: off.” / DE “Zeigt die Bildanzahl und die Web-Adressen des Bilderrahmens nach dem Einschalten so viele Sekunden lang auf dem Bildschirm. 0: aus.”
- `h_display_language`: EN ““Automatic”: uses the language of the operating system that was set during installation.” / DE “„Automatisch“: verwendet die Sprache des Betriebssystems, die bei der Installation eingestellt wurde.”

> **Maintainer note:** `LANG` in `/etc/pishow/pishow.env` is the only place to change the
> automatic language later. If the help text drops it, put it into the help page or the
> README instead of removing it.

### F09 – API page: German fragment, inconsistent resume wording, vague token location (Medium)

**Where:** `/settings/api`, `api_display_auto`, `api_toggle`, `api_token_where`, `api_open_*`, `api_k_help`; `/help#api`.

**Current text:**

- `api_display_auto`: EN “Screen follows the schedule again” / DE “Bildschirm wieder nach Zeitplan”
- `api_toggle`: EN “Pause / resume” / DE “Pause / weiter”; live-view button `resume`: EN “Continue” / DE “Fortsetzen”
- `api_token_where`: EN “Commands with a token need the API token. It is under” + link `System`; DE “Befehle mit Token brauchen das API-Token. Es steht unter” + link `System`.
- `api_open_control` etc.: EN “… Change this under” + link `System`; DE “… Ändern unter” + link `System`.

**Problem:** The German `api_display_auto` is a fragment with no verb. The “resume” command is called “resume”, “Continue” and “weiter” in different places. The token is in the collapsed “For experts” section on System, but the page only says “under System”; users have to expand that section to find it. “Change this under System” is also telegraphic.

**Suggested text:**

- `api_display_auto`: DE “Bildschirm folgt wieder dem Zeitplan”.
- `api_toggle`: EN “Pause / continue” (or rename the live-view label to “Resume” and keep “Pause / resume”); DE “Pause / Fortsetzen”. Use the same pair in the live view, API page and help.
- `api_token_where`: EN “Commands with a token need the API token. It is under Settings › System › For experts.” / DE “Befehle mit Token brauchen das API-Token. Das Token steht unter Einstellungen › System › Für Fortgeschrittene.”
- `api_open_*`: EN “To change this, open Settings › System › Access.” / DE “Zum Ändern: Einstellungen › System › Zugriff öffnen.”
- `api_k_help`: EN “-k: curl accepts the self-signed certificate of the frame. With your own trusted certificate, -k is not necessary.” / DE “-k: curl nimmt das selbst erstellte Zertifikat des Bilderrahmens an. Mit einem eigenen vertrauenswürdigen Zertifikat ist -k nicht nötig.”

### F10 – Source form fields: ambiguous “Share”, inconsistent field names and type name (Medium)

**Where:** `/settings/sources/new?type=smb`, `/settings/sources/new?type=webdav`, `/settings/sources/new?type=image_url`, `/settings/sources/new?type=nextcloud_share`; `f_source_share`, `f_source_vendor`, `f_source_user__image_url`, `webdav_share_hint`.

**Current text:**

- `f_source_share`: EN “Share” / DE “Freigabe” — no help.
- `f_source_vendor`: EN “Server type” / DE “Server-Art”
- `f_source_user__image_url`: EN “User (optional)” / DE “Benutzer (optional)”; compare `f_source_user`: EN “User name” / DE “Benutzername”.
- `webdav_share_hint`: EN “For Nextcloud folders, use “Nextcloud share (link)”. The frame can then only read and needs no account password.” / DE “Für Nextcloud-Ordner besser „Nextcloud-Freigabe (Link)“ verwenden. …”
- Actual type name `o_type_nextcloud_share`: EN “Nextcloud/ownCloud share (link)” / DE “Nextcloud/ownCloud-Freigabe (Link)”.

**Problem:** “Share” on the SMB form is the name of the shared folder on the NAS or PC, not a sharing mode or link; without help, users can confuse it with the share-link sources. “Server-Art” is unusual German for “Server type” (“Server-Typ” is standard). “User (optional)” uses a different term than “User name” on the other forms. The WebDAV hint quotes a shorter type name than the actual option, so users cannot match it exactly.

**Suggested text:**

- `f_source_share`: EN “Share name” / DE “Freigabe” (or “Freigabe-Name”); add help: EN “The name of the shared folder on the server, for example photos.” / DE “Der Name des freigegebenen Ordners auf dem Server, z. B. fotos.”
- `f_source_vendor`: DE “Server-Typ”.
- `f_source_user__image_url`: EN “User name (optional)” / DE “Benutzername (optional)”.
- `webdav_share_hint`: quote the full option name: EN “For Nextcloud folders, use “Nextcloud/ownCloud share (link)”. The frame can then only read and needs no account password.” / DE “Für Nextcloud-Ordner besser „Nextcloud/ownCloud-Freigabe (Link)“ verwenden. Der Bilderrahmen kann dann nur lesen und braucht kein Kontopasswort.”

### F11 – USB terminology, “plug out”, and an error text for a missing control (Medium)

**Where:** `/settings/system` › USB drive for the cache (`usb_help`, `usb_none`, `usb_format_erase`, `usb_err_*`, `usb_replug_help`), cache storage select (`cache_on_drive`, `cache_on_usb`).

**Current text:**

- “A USB stick or a USB disk keeps the cache away from the SD card.”
- “No USB drive found. Plug in a USB stick or a USB disk and load the page again.”
- “USB drive for the cache” / “USB drive (cache drive)” / “USB drive {path}”
- “The drive is in use. Remove it from other programs first, or plug it out and in again.”
- “Plug the drive out and in again to use it again.”
- `usb_err_not_confirmed`: EN “Select “Erase all data on this drive” first.” / DE “Zuerst „Alle Daten auf diesem Laufwerk löschen“ auswählen.”

**Problem:** The same object is called “USB stick”, “USB disk” and “USB drive” in English (and “USB-Stick”, “USB-Festplatte”, “USB-Laufwerk” in German). “Plug out” is not idiomatic English. `usb_err_not_confirmed` refers to a checkbox or button labelled “Erase all data on this drive” that does not exist on the page; the page only has the “Set up as cache drive” details and an “Erase and set up” button. “USB drive (cache drive)” is also redundant.

**Suggested text:**

- Use “USB drive” / “USB-Laufwerk” as the fixed term; mention “USB stick or USB disk” only in a one-time explanation: EN “A USB stick or USB disk (USB drive) keeps the cache away from the SD card.” / DE “Ein USB-Stick oder eine USB-Festplatte (USB-Laufwerk) hält den Cache von der SD-Karte fern.”
- Replace “plug … out and in again” with “unplug the drive and plug it in again” / DE “Laufwerk ausstecken und wieder einstecken”.
- `usb_err_not_confirmed`: remove the reference to a missing control: EN “Confirm the erase before you continue.” / DE “Vor dem Fortfahren das Löschen bestätigen.” Or add the actual checkbox and match its label.
- `cache_on_usb`: EN “USB drive (cache)” / DE “USB-Laufwerk (Cache)”.

> **Maintainer note:** the format form sends `erase=on` as a hidden field, so
> `usb_err_not_confirmed` appears only for a request that was not sent by this page. The
> server check must stay; only the text needs to change. Do not add a second checkbox only
> to match the text.

### F12 – Local source wording is inconsistent across page, cards, help and uploads (Medium)

**Where:** `/settings/sources`, local source form, `/help#sources`, `examples_connect`.

**Current text:**

- `o_type_local`: EN “USB stick or folder on the frame” / DE “USB-Stick oder Ordner auf dem Bilderrahmen”
- `d_type_local`: EN “Pictures on a USB stick or on the SD card” / DE “Bilder auf einem USB-Stick oder auf der SD-Karte”
- Help: EN “Folder on the Pi: a folder on the SD card or a USB drive.” / DE “Ordner auf dem Pi: ein Ordner auf der SD-Karte oder einem USB-Laufwerk.”
- `examples_connect`: EN “Connect a picture source” / DE “Bildquelle verbinden”; compare `add_source` / `o_type_*`: “Add a picture source” / “Bildquelle hinzufügen”.

**Problem:** The same local source type is called “USB stick or folder on the frame”, “Pictures on a USB stick or on the SD card” and “Folder on the Pi”. The help card also calls the frame “the Pi”, which is jargon for a household user and inconsistent with the fixed term “frame” / “Bilderrahmen”. The example-banner action says “Connect” / “verbinden”, while every other entry point says “Add” / “hinzufügen”. The uploaded-pictures source is shown with the local type label “USB stick or folder on the frame” even though its pictures are managed under “Uploads” / “Uploaded pictures”.

**Suggested text:**

- Unify the local type:
  - EN name: “Folder on the frame (SD card or USB drive)”; description: “Pictures in a folder on the SD card or on a USB drive.”
  - DE name: “Ordner auf dem Bilderrahmen (SD-Karte oder USB-Laufwerk)”; description: “Bilder in einem Ordner auf der SD-Karte oder auf einem USB-Laufwerk.”
- Help first item: EN “Folder on the frame: a folder on the SD card or a USB drive. The user pishow must have permission to read it.” / DE “Ordner auf dem Bilderrahmen: ein Ordner auf der SD-Karte oder einem USB-Laufwerk. Der Benutzer pishow muss ihn lesen dürfen.”
- `examples_connect`: EN “Add a picture source” / DE “Bildquelle hinzufügen”.
- For the built-in `uploads` source, show a dedicated type label such as “Uploaded pictures” / “Hochgeladene Bilder” instead of the local folder type.

### F13 – Missing singular forms and missing nouns in dynamic messages (Medium)

**Where:** Source detail test banner (`test_found`), upload rejection banner (`msg_upload_rejected`), live view offline badge (`state_offline`), source list broken count (`n_broken`).

**Current text:**

- `test_found`: EN “{folders} folders, {images} pictures at the top level” / DE “{folders} Ordner, {images} Bilder auf oberster Ebene” — no `_1` variants; “1 folders, 1 pictures” / “1 Ordner, 1 Bilder”.
- `msg_upload_rejected`: EN “{n} files not taken:” / DE “{n} Dateien nicht übernommen:” — no `_1` variant; “1 files not taken” / “1 Dateien nicht übernommen”.
- `state_offline`: EN “Picture sources not reachable: {n}” / DE “Bildquellen nicht erreichbar: {n}” — awkward badge, and wrong agreement for 1; does not name the unit naturally.
- `n_broken`: EN “{n} unreadable” / DE “{n} nicht lesbar” — missing noun; appears as e.g. “13672 pictures · 24 unreadable”.

**Problem:** These are generated messages, not prose that can absorb bad grammar. The missing `_1` keys are visible whenever a user tests a source with one folder/picture or uploads one rejected file. The broken-count and offline badges omit the noun, which reads like a truncated label.

**Suggested text:**

- Add `test_found_1` / a separate singular form or rewrite to avoid agreement: EN “Top level: {folders} folders, {images} pictures” still has the 1 problem; better add plural forms: “1 folder, 1 picture at the top level” / “{folders} folders, {images} pictures at the top level”; DE “1 Ordner, 1 Bild auf oberster Ebene” / “{folders} Ordner, {images} Bilder auf oberster Ebene”.
- Add `msg_upload_rejected_1`: EN “1 file not taken:” / DE “1 Datei nicht übernommen:”.
- Add `state_offline_1`: EN “1 picture source not reachable” / DE “1 Bildquelle nicht erreichbar”; for n>1 use EN “{n} picture sources not reachable” / DE “{n} Bildquellen nicht erreichbar”. (Keep the badge short.)
- `n_broken`: EN “{n} unreadable pictures” / DE “{n} nicht lesbare Bilder”; add singular `_1`: EN “1 unreadable picture” / DE “1 nicht lesbares Bild”.

### F14 – German “höchstens” mistranslates “highest”; “Skalieren” is awkward (Medium)

**Where:** `/settings/system` › Performance (Processor temperature chart summary `perf_highest`; load chart tips `perf_loads_tip` / `perf_loads_tip_1` / `perf_loads_summary`).

**Current text:**

- `perf_highest`: EN “highest {value}” / DE “höchstens {value}”
- `perf_loads_tip`: EN “{n} pictures, slowest {max}, scaling {scale}” / DE “{n} Bilder, langsamstes {max}, Skalieren {scale}”
- `perf_loads_tip_1`: EN “1 picture, {max}, scaling {scale}” / DE “1 Bild, {max}, Skalieren {scale}”

**Problem:** “Höchstens 56 °C” means “at most 56 °C” (an upper limit), not “highest measured value 56 °C”. The chart summary is a measurement, so the German label gives the wrong meaning. “Skalieren 4.6 s” is a nominalized verb without a noun; “scaling 4.6 s” is also terse and ambiguous (time spent scaling versus scale factor).

**Suggested text:**

- `perf_highest`: EN “highest {value}” (or “maximum {value}”) / DE “Höchstwert {value}” (or “Maximum {value}”).
- `perf_loads_tip`: EN “{n} pictures, slowest {max}, scaling time {scale}” / DE “{n} Bilder, langsamstes {max}, Skalierzeit {scale}”.
- `perf_loads_tip_1`: EN “1 picture, slowest {max}, scaling time {scale}” / DE “1 Bild, langsamstes {max}, Skalierzeit {scale}”.
- `perf_loads_summary`: EN “{n} pictures, average {avg}, slowest {max}” / DE “{n} Bilder, Durchschnitt {avg}, langsamstes {max}” is acceptable if the values are understood as times; consider “slowest {max}” → “slowest picture {max}”.

### F15 – Slideshow › Hide help is imprecise about metadata and uses colloquial wording (Low)

**Where:** `/settings/slideshow` › Hide pictures with these words, `h_slideshow_exclude`, `/help#slideshow`.

**Current text:**

- EN: “One word or expression per line; capital letters do not matter. The frame does not load or show a picture whose file name, folder or picture info contains it. For picture sources in the network, the frame knows title and keywords only after it loaded the picture one time.”
- DE: “Ein Ausdruck pro Zeile, Groß- und Kleinschreibung egal. Der Bilderrahmen lädt und zeigt kein Bild, dessen Dateiname, Ordner oder Bildinfo den Ausdruck enthält. Bei Bildquellen im Netz kennt er Titel und Schlagwörter erst nach dem ersten Laden.”
- Help EN: “Hide: the frame does not show pictures whose file name, folder or picture info contains one of the words. Capital letters do not matter.”

**Problem:** The actual exclusion search covers the relative path, title, description, keywords, place, camera and lens (all metadata), not only “title and keywords”. “Capital letters do not matter” / “Groß- und Kleinschreibung egal” is colloquial; “case does not matter” / “Groß- und Kleinschreibung spielt keine Rolle” fits rule-based writing. “loaded … one time” should be “loaded once”.

**Suggested text:**

- EN: “One word or phrase per line. Case does not matter. The frame does not load or show pictures whose file name, folder or picture info (for example title, description, keywords or place) contains the word. For network picture sources, the frame knows the picture info only after it loads the picture once.”
- DE: “Ein Ausdruck pro Zeile. Groß- und Kleinschreibung spielt keine Rolle. Der Bilderrahmen lädt und zeigt keine Bilder, deren Dateiname, Ordner oder Bildinfo (z. B. Titel, Beschreibung, Schlagwörter oder Ort) den Ausdruck enthält. Bei Bildquellen im Netz kennt der Bilderrahmen die Bildinfo erst, nachdem er das Bild einmal geladen hat.”
- Help item: apply the same terms (“case does not matter”, “picture info”, “loads once”).

### F16 – Certificate help overclaims and has awkward English (Low)

**Where:** `/settings/system` › For experts › HTTPS certificate, `cert_upload_help`, `cert_key_help`, `tls_fingerprint_help`; `/help#security`.

**Current text:**

- `cert_upload_help`: EN “With your own certificate for the name of the frame, the browser does not warn. Select the certificate and the private key in PEM format.” / DE “Mit einem eigenen Zertifikat für den Namen des Bilderrahmens warnt der Browser nicht mehr. Zertifikat und privaten Schlüssel im PEM-Format auswählen.”
- `cert_key_help`: EN “The key must not have a password.” / DE “Der Schlüssel darf kein Passwort haben.”
- `tls_fingerprint_help`: EN “At the first visit, the browser warns. This is normal for this frame: select “Advanced” and then “Continue to …”. If the fingerprint in the warning is the same, it is surely this frame.” / DE “Beim ersten Aufruf warnt der Browser. Das ist bei diesem Bilderrahmen normal: „Erweitert“ und dann „Weiter zu …“ wählen. Ist der Fingerabdruck in der Warnung gleich, ist es sicher dieser Bilderrahmen.”

**Problem:** A self-signed certificate uploaded as “your own certificate” still triggers a browser warning unless the browser trusts its issuer. The help page mentions a certificate authority, but the card does not require a trusted issuer. “The key must not have a password” is ambiguous (“must not” sounds like a prohibition rather than “must be unencrypted”). “it is surely this frame” is not idiomatic.

**Suggested text:**

- `cert_upload_help`: EN “With a certificate from a trusted certificate authority for the name of the frame, the browser does not warn. Select the certificate and the private key in PEM format.” / DE “Mit einem Zertifikat einer vertrauenswürdigen Zertifizierungsstelle für den Namen des Bilderrahmens warnt der Browser nicht mehr. Zertifikat und privaten Schlüssel im PEM-Format auswählen.”
- `cert_key_help`: EN “Leave empty if the key is in the certificate file. The key must be unencrypted.” / DE “Leer lassen, wenn der Schlüssel in der Zertifikatsdatei ist. Der Schlüssel darf nicht verschlüsselt sein.”
- `tls_fingerprint_help`: EN “On the first visit, the browser warns. This is normal for this frame: select “Advanced” and then “Continue to …”. If the fingerprint in the warning matches, the connection is to this frame.” / DE “Beim ersten Aufruf warnt der Browser. Das ist bei diesem Bilderrahmen normal: „Erweitert“ und dann „Weiter zu …“ wählen. Stimmt der Fingerabdruck in der Warnung überein, besteht die Verbindung zu diesem Bilderrahmen.”

### F17 – Favorites wording promises an effect only available in random order (Low)

**Where:** `/` live view and image page (`favorite_add`, `favorite_remove`); `/settings/slideshow` (`h_slideshow_favorites`).

**Current text:**

- `favorite_add`: EN “Show this picture more often” / DE “Dieses Bild öfter zeigen”
- `favorite_remove`: EN “Remove from the favorites” / DE “Aus den Favoriten entfernen”
- `h_slideshow_favorites`: EN “For a random order only. Mark favorites with the heart in the live view or on the picture page.” / DE “Nur bei zufälliger Reihenfolge. Favoriten mit dem Herz in der Live-Ansicht oder auf der Bildseite markieren.”

**Problem:** The heart button is shown in every order, but favorites only change frequency for “Random” / “Zufällig”. “Show this picture more often” therefore promises something that does not happen in “Newest first” or “By folder”. “Remove from the favorites” is unidiomatic English (normally “Remove from favorites”). The help sentence “Mark favorites with the heart” is also slightly circular; the heart marks a picture as a favorite.

**Suggested text:**

- `favorite_add`: EN “Mark as favorite” / DE “Als Favorit markieren”.
- `favorite_remove`: EN “Remove from favorites” / DE “Aus den Favoriten entfernen”.
- `h_slideshow_favorites`: EN “For a random order only. Mark a picture as a favorite with the heart in the live view or on the picture page.” / DE “Nur bei zufälliger Reihenfolge. Ein Bild mit dem Herz in der Live-Ansicht oder auf der Bildseite als Favorit markieren.”
- Optional: add a short hint when the order is not random.

> **Maintainer note:** do not hide the heart in other orders. Favorites are kept when the
> order changes, and users must be able to mark them before they switch to random order.

### F18 – Image metadata labels and units (Low)

**Where:** Image detail page, System status, `meta_filename`, `show_on_map`, image size and screen size values.

**Current text:**

- Image page EN label: “File” / DE “Datei”; elsewhere `p_filename`: EN “file name” / DE “Dateiname”.
- Image page EN/DE: “Picture size” / “Bildgröße” with value like “3840 × 5760” (no unit).
- System status EN/DE: “Screen” / “Bildschirm” with value like “1024 × 600 · HDMI-A-1” (no unit).
- `show_on_map`: EN “Map” / DE “Karte”.

**Problem:** The image page shows the file name, but labels it “File” / “Datei” instead of the fixed term “File name” / “Dateiname”. Dimensions have no unit, although numbers-with-units is a repo convention and users outside the photo domain may not know that the numbers are pixels. “Map” / “Karte” on a button is a noun; other buttons are actions.

**Suggested text:**

- `meta_filename`: EN “File name” / DE “Dateiname”.
- Image page and System status: append `px` to dimensions, e.g. EN/DE “3840 × 5760 px” and “1024 × 600 px”.
- `show_on_map`: EN “Show on map” / DE “Auf Karte zeigen” (or “Open map” / “Karte öffnen”).

### F19 – Awkward formulations in help and footer action (Low)

**Where:** `/help#sources` (“The picture source is always correct”, “Other possibility…”), `/help#wifi` (“at your family”), `/help#updates` (“the frame makes all other files again”), footer update link (`update_install`).

**Current text:**

- EN help sources: “The picture source is always correct: a picture that is deleted there is also deleted on the frame at the next sync. A deleted picture source takes its pictures on the frame with it.” / DE: “Die Bildquelle gilt immer: Ein Bild, das dort gelöscht wird, löscht der Bilderrahmen beim nächsten Abgleich auch. Eine gelöschte Bildquelle nimmt ihre Bilder auf dem Bilderrahmen mit.”
- EN help sources: “Google Photos, Google Drive, iCloud, OneDrive and Amazon Photos are not built in. Their links work only with an account or an API key. Other possibility: let the app of the service sync a folder to a computer or a NAS.” / DE: “… Andere Möglichkeit: Die App des Dienstes einen Ordner auf einen Computer oder ein NAS abgleichen lassen.”
- EN help wifi: “You can save up to 3 networks there, for example at home and at your family.” / DE: “Dort lassen sich bis zu 3 Netze speichern, z. B. zu Hause und bei der Familie.”
- EN help updates: “Backup: /etc/pishow (settings and passwords) and /var/lib/pishow/uploads (uploaded pictures). The frame makes all other files again.” / DE: “Sicherung: /etc/pishow (Einstellungen und Passwörter) und /var/lib/pishow/uploads (hochgeladene Bilder). Alles andere erstellt der Bilderrahmen neu.”
- Footer update link `update_install`: EN “Install” / DE “Installieren” — actually a link to the update section in Settings › System, not an install action.
- Help footer: EN “More information, also about the installation: README” / DE “Mehr Informationen, auch zur Installation: README”.

**Problem:** “The picture source is always correct” and “Die Bildquelle gilt immer” are not natural explanations of source-of-truth behavior; “takes its pictures … with it” / “nimmt ihre Bilder … mit” is colloquial and imprecise. “Other possibility: let the app …” uses a wrong collocation and the German “Die App … einen Ordner … abgleichen lassen” is missing “Mit”. “at your family” is not idiomatic English; “the frame makes all other files again” / “Alles andere erstellt der Bilderrahmen neu” is understandable but awkward. The footer “Install” link implies an immediate action but only navigates to the settings card.

**Suggested text:**

- Help sources truth sentence: EN “The picture source decides: a picture deleted there is also deleted on the frame at the next sync. Deleting a picture source also deletes its pictures on the frame.” / DE “Die Bildquelle ist maßgeblich: Ein Bild, das dort gelöscht wird, löscht der Bilderrahmen beim nächsten Abgleich auch. Beim Löschen einer Bildquelle werden auch ihre Bilder auf dem Bilderrahmen gelöscht.” Add the Dropbox exception from F01.
- Alternative services: EN “Another option: use the app of the service to sync a folder to a computer or a NAS.” / DE “Andere Möglichkeit: Mit der App des Dienstes einen Ordner auf einen Computer oder ein NAS abgleichen.”
- Wi-Fi example: EN “for example at home and at a second location” / DE “z. B. zu Hause und an einem zweiten Ort” (or “bei der Familie” if intended).
- Backup: EN “The frame creates all other files again.” / DE “Alle anderen Dateien erstellt der Bilderrahmen neu.”
- Footer: EN “Show update” / DE “Update anzeigen” (or “Go to update” / “Zum Update”).
- Help footer: EN “More information, including installation: README” / DE “Weitere Informationen, auch zur Installation: README”.

### F20 – Consistency and capitalization details (Low)

**Where:** Multiple pages and locales.

**Current text and problem:**

- State labels: `disabled` EN “Off” / DE “Ausgeschaltet” (badge, capitalized), `mix_disabled` EN “off” / DE “ausgeschaltet” (lowercase suffix in the slideshow list). `f_source_enabled` EN “On” / DE “Eingeschaltet” is a checkbox label, not a state. Use one pair: “On”/“Off” and “Ein”/“Aus” or “Enabled”/“Disabled” and “Eingeschaltet”/“Ausgeschaltet”, with consistent case.
- “Covered edges” / “covered edges” vs the setting title “Covered screen edges” / “Verdeckte Bildschirmränder”: unify to “Covered screen edges” / “Verdeckte Bildschirmränder” in help and settings summary.
- `f_overlay_duration_s`: EN “Time on the screen” / DE “Anzeigedauer” — align EN and DE, but not to “Display time”: that is the name of the slideshow interval (`f_slideshow_interval_s`, “Time per picture”, `config.MIN_INTERVAL_S`) and would mix up two settings. Name the picture info explicitly, for example EN “Show the picture info for” / DE “Bildinfo zeigen für”.
- `h_system_name`: EN “host name” vs the field key/setting `hostname` and German “Hostname”; choose “host name” or “hostname” consistently.
- `f_system_cache_gb` / `f_source_interval_min` etc. show units after inputs, while help text spells out units (“seconds”, “minutes”); acceptable, but keep whole-number percentage formatting with a space in both languages as already done in overlay help.
- `h_overlay_background_pct`: “100 %: black.” / “100 %: schwarz.” — clarify “black background” / “schwarzer Hintergrund”.

**Suggested text:** Apply the aligned terms above; no new functionality needed.

### F21 – Known stale item: Ken Burns (Nit)

**Where:** `/settings/slideshow` and `/help#slideshow`.

**Current text:** EN “Ken Burns effect” and help item “Ken Burns effect: Settings › Slideshow. Only pictures that fill the screen move.”; DE “Ken-Burns-Effekt” and help item “Ken-Burns-Effekt: Einstellungen › Diashow. Nur Bilder, die den Bildschirm füllen, bewegen sich.”

**Problem:** The 0.3.3 frame still shows the setting and help item; the working tree already removes Ken Burns. This is expected for the running release and should disappear with the next release. No wording change needed beyond the code removal, unless the setting remains for migration in which case mark it as not available.
