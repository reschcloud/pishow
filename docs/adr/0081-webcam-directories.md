# 0081 – Webcam directories as a picture source

- Status: accepted
- Date: 2026-12-21

## Context

A picture address (ADR 0033) shows one webcam. Many operators publish hundreds of
webcams with a machine-readable list: road administrations, a research network, a
national park service, a webcam network of the Alps. A frame could show a random one of
them, as part of the slideshow or as a spotlight, without anyone entering addresses.

Lists of cameras that are open only because nobody changed their password (Insecam and
similar) show private places and people who never agreed. They are out of the question.
Only operators that publish their pictures on purpose, with terms that allow their use,
are candidates. Checked on 2026-12-21:

| Directory | List | Terms |
|---|---|---|
| foto-webcam.eu (Alps) | `/webcam/include/metadata.php`, JSON, no key | use allowed with the source `www.foto-webcam.eu` clearly readable; no stretching or cropping (16:9) |
| Statens vegvesen (Norway) | WFS `datex_3_1:CctvSimple`, GeoJSON, no key | NLOD 2.0, name the source |
| Fintraffic Digitraffic (Finland) | `/api/weathercam/v1/stations`, GeoJSON, gzip, no key | CC BY 4.0, name the source; header `Digitraffic-User` without personal data |
| HPWREN (California) | `/cameras/sites.js`, no key | free use, attribution to HPWREN when published; keep the load low |
| National Park Service (USA) | `/api/v1/webcams`, free API key | public information unless noted; the picture is on the page of each camera |
| Windy (worldwide) | `api.windy.com/webcams/api/v3/webcams`, free API key per user | credit “Webcams provided by windy.com”; only the picture addresses of the API, which end after 10 minutes; pictures not larger than delivered; free key: offset up to 1000, small pictures |

Not taken: the DATEX endpoints of Statens vegvesen (need a registered account), Caltrans
(terms not found), FAA WeatherCams (no documented list).

The Windy terms ask web pages to link each picture to its page at windy.com. A frame
has no links; the credit stays on screen. A Windy employee called a free open-source
integration with its own key per user acceptable (Home Assistant forum).


## Decision

- A new source type `webcams` with the setting `directory` (one of the five above), a
  filter (`path`: words, separated by commas, in name, place or keywords of a camera)
  and, for NPS and Windy, an API key of the user (the source password in
  `credentials.toml`). For Windy two letters in the filter are a country code and a
  category name (`mountain`, `lake` …) a category; both go to Windy, the other words
  filter the names. Windy is read in pages of 50, sorted by popularity, up to the limit
  of the free key (1050 cameras).
- The sync job reads the list (`sources/webcams.py`), at least every 60 minutes
  (default 1 day). Each camera is one row (`<camera id>.jpg`) with name (`title`),
  place, position and the credit (`artist`), written only when they change
  (`cache.apply_webcams`). The list is the truth (ADR 0022); an answer of another shape
  or a list without cameras is an error and keeps the rows.
- Pictures are loaded like a picture address (ADR 0033): shortly before their turn,
  never ahead, with ETag/date/hash (`cache._fetch_fresh`, shared with picture
  addresses). The picture address of a camera is built from its id; for NPS it is read
  from the camera's page and kept in memory for 12 hours; for Windy it is asked from
  `/webcams/{id}` (the largest size the key gets) and kept for 5 minutes, half the life
  of its token. The fields from the directory
  are kept; the file adds size and time.
- One camera that answers with an HTTP error, or a page without its picture, is skipped
  alone; only a missing answer counts for the health of the source (ADR 0060).
- A picture with a mean brightness below `cache.DARK_MEAN` (20 of 255) is skipped: night.
- The screen always shows camera name, place, the credit of the directory and the age of
  the picture, also when the picture info is off: the terms ask for the source. A webcam
  picture is never cut: the fits that crop become `blur`.
- The spotlight “Webcams” (`ADHOC_MODES`) shows the cameras of all webcam directories,
  also of a directory that is off in the slideshow; the live view offers it only when a
  directory exists. In the slideshow a directory is a source like any other (weight,
  switch).
- Requests send `User-Agent: pishow` (no version, nothing about the frame).

## Consequences

- A frame can show thousands of public webcams without addresses to maintain; the
  directories keep their lists current.
- The code depends on six list formats that can change without notice. A changed format
  shows as a failed sync with the error text; the rows stay until it works again.
- Terms can change. The credits live in `webcams.CREDITS` and must follow them.
- The foto-webcam.eu terms describe embedding on web pages and use in media; a photo
  frame is neither. The frame names the source on screen and does not crop; the operator
  can be asked when in doubt.

## Alternatives considered

- **A shipped list of picture addresses** – goes stale, and the terms of every single
  camera would need checking.
- **Windy without a key of the user** – a key shipped with pishow would be shared by all
  frames and break its terms; each user enters a free key of their own.
- **Webcams only as a spotlight** – the slideshow already mixes sources by weight; a
  switch per source decides whether webcams come in the normal slideshow.
