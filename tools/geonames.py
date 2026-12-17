# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""Build the place data of pishow (src/pishow/geodata/places.tsv, countries.json).

Inputs, downloaded by hand into one folder (see THIRD_PARTY_NOTICES.md):

    https://download.geonames.org/export/dump/cities1000.zip   (unzip it)
    https://raw.githubusercontent.com/unicode-org/cldr-json/main/cldr-json/
        cldr-localenames-full/main/{de,en}/territories.json

    python tools/geonames.py FOLDER

places.tsv has one populated place per line, "LAT LON NAME CC" with tabs, coordinates as
whole numbers in 1/10000 degree, sorted by 1-degree cell so that geo.py can read only the
cells around a point.
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "src" / "pishow" / "geodata"
# populated places; PPLX (parts of a city) and abandoned/historical ones are left out
KINDS = {"PPL", "PPLA", "PPLA2", "PPLA3", "PPLA4", "PPLA5", "PPLC", "PPLG", "PPLS", "PPLF",
         "PPLL", "PPLR"}
HEADER = ("# pishow places: data from GeoNames (https://www.geonames.org/), CC BY 4.0;\n"
          "# populated places with at least 1000 inhabitants. Columns: lat lon (1/10000\n"
          "# degree), name, ISO country code. Built by tools/geonames.py.\n")


def main(folder: Path) -> None:
    rows = []
    with (folder / "cities1000.txt").open(encoding="utf-8") as fh:
        for line in fh:
            f = line.rstrip("\n").split("\t")
            if len(f) < 9 or f[7] not in KINDS:
                continue
            name = f[1].replace("\t", " ").strip()
            lat, lon = round(float(f[4]) * 10000), round(float(f[5]) * 10000)
            if name and f[8]:
                rows.append((math.floor(lat / 10000), math.floor(lon / 10000), lat, lon, name,
                             f[8]))
    rows.sort()
    OUT.mkdir(parents=True, exist_ok=True)
    with (OUT / "places.tsv").open("w", encoding="utf-8", newline="\n") as out:
        out.write(HEADER)
        for _, _, lat, lon, name, cc in rows:
            out.write(f"{lat}\t{lon}\t{name}\t{cc}\n")
    codes = sorted({r[5] for r in rows})
    countries = {}
    for lang in ("de", "en"):
        data = json.loads((folder / f"territories_{lang}.json").read_text(encoding="utf-8"))
        names = data["main"][lang]["localeDisplayNames"]["territories"]
        countries[lang] = {cc: names.get(f"{cc}-alt-short", names.get(cc, cc)) for cc in codes}
    (OUT / "countries.json").write_text(
        json.dumps(countries, ensure_ascii=False, separators=(",", ":"), sort_keys=True) + "\n",
        encoding="utf-8")
    print(f"{len(rows)} places, {len(codes)} countries -> {OUT}")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
