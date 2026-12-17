# 0025 – Place names from GPS positions are looked up offline in a shipped GeoNames extract

- Status: accepted
- Date: 2026-12-17

## Context

Many photos have a GPS position but no place name in XMP/IPTC; only those written by
Lightroom, digiKam and similar tools have one. `{place}` stays empty for them. A lookup
service (Nominatim, Google) would send the positions of private photos to a third party
and needs the internet; the standard forbids sending data without a setting.

## Decision

- pishow ships `geodata/places.tsv`: GeoNames `cities1000` (populated places with at
  least 1000 inhabitants, without parts of cities), reduced to position, name and ISO
  country code (162 000 places, 4.6 MB), sorted by 1-degree cells; and
  `geodata/countries.json` with the country names in German and English from Unicode
  CLDR. `tools/geonames.py` builds both from the downloads.
- `geo.py` reads the file once to index the cells, then each lookup reads the 9 cells
  around the point and takes the nearest place within 25 km.
- The server looks up rows with a position and no `geo_place` after each scan (also
  remote pictures after their first loading) and stores the name and the country code
  (`geo_place`, `geo_country`; '' when nothing is near). The country is written out in the
  language of the screen or page when `{place}` is formatted.
- A place from the picture itself (XMP/IPTC) always wins. `overlay.gps_place` (on by
  default) switches the lookup result off for the overlay.

## Consequences

- `{place}` shows "Konstanz, Deutschland" for most photos with a position, without the
  internet and without sending anything.
- Large cities have their English GeoNames name ("Vienna", "Munich"); villages under 1000
  inhabitants show the nearest larger place.
- The package grows by about 2 MB (compressed); the display process never loads the data.
- CC BY 4.0 needs attribution: `THIRD_PARTY_NOTICES.md` and the license texts in
  `geodata/`.

## Alternatives considered

- **Nominatim or another web service** – sends private positions, needs the internet
  and rate limits.
- **cities500 or the full GeoNames dump** – more places, 2 to 100 times the size.
- **German names from `alternateNamesV2`** – 180 MB download for the build and a larger
  file; may come later.
