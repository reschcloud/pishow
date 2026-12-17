# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""Write coverage.txt beside each overlay font in src/pishow/server/static/fonts/<id>/.

The file lists the code points that both regular.ttf and bold.ttf contain, as ranges
("0020-007E", one per line). The display reads it to draw missing characters (for
example ★ of {rating}) with the system font, without fontTools on the Pi.
Needs fontTools on the development machine only:

    .venv/bin/pip install fonttools && python tools/fonts.py
"""

from pathlib import Path

from fontTools.ttLib import TTFont

ROOT = Path(__file__).resolve().parent.parent
FONTS = ROOT / "src" / "pishow" / "server" / "static" / "fonts"


def ranges(points: list[int]) -> list[str]:
    out: list[str] = []
    start = prev = None
    for p in sorted(points):
        if start is None:
            start = prev = p
        elif p == prev + 1:
            prev = p
        else:
            out.append(f"{start:04X}-{prev:04X}")
            start = prev = p
    if start is not None:
        out.append(f"{start:04X}-{prev:04X}")
    return out


def main() -> None:
    for folder in sorted(p for p in FONTS.iterdir() if p.is_dir()):
        sets = [set(TTFont(folder / f"{w}.ttf").getBestCmap()) for w in ("regular", "bold")]
        both = [p for p in sets[0] & sets[1] if p >= 0x20]
        (folder / "coverage.txt").write_text("\n".join(ranges(both)) + "\n")
        print(folder.name, len(both), "characters")


if __name__ == "__main__":
    main()
