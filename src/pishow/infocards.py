# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""Info cards in the top-right corner (ADR 0059): which card is on, its Markdown, and the
file through which the server hands the finished text to the display.

The server fills in the values of the queries (queries.py) and writes the text of the
card that is on into ``card.json`` (in memory when it can, ADR 0069); the display reads
it and draws it. Both decide by the same schedule which card is on, so a card also
leaves the screen at the end of its time when the server does not write.

Markdown here is a small part of it, one line of the source is one line on the screen:
``#``/``##`` headings, ``- `` list items, ``---`` a rule, ``**bold**``, ``*italic*``
(shown upright: the fonts have no italic), ``\\`` before a character keeps it as it is.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from markupsafe import Markup, escape

from pishow.schedule import wanted_on_week

CARD_FILE = "card.json"
LEAD_S = 5 * 60  # the queries of a card are asked this long before its time starts
MAX_AGE_S = 65 * 60  # the server writes at least every 30 min; older: the server is gone
ESCAPED = "\\*_#-+`[]>|~"
_TOKEN = re.compile(r"\\.|\*\*|__|\*")


@dataclass
class Line:
    kind: str  # h1, h2, li, hr, gap, p
    runs: list[tuple[str, bool]]  # (text, bold)

    @property
    def text(self) -> str:
        return "".join(t for t, _ in self.runs)


def active_card(cfg: Any, now: datetime | None = None) -> Any:
    """The card that is on now: the first one in the list whose schedule wants it."""
    now = now or datetime.now()
    for card in cfg.cards:
        if not card.enabled or not card.text.strip():
            continue
        try:
            if wanted_on_week(now, card.schedule):
                return card
        except ValueError:  # a bad schedule: the card is off
            continue
    return None


def upcoming_cards(cfg: Any, now: datetime | None = None) -> list[Any]:
    """The cards that are on now or in ``LEAD_S`` (their values are asked ahead)."""
    now = now or datetime.now()
    out = []
    for at in (now, now + timedelta(seconds=LEAD_S)):
        card = active_card(cfg, at)
        if card is not None and card not in out:
            out.append(card)
    return out


def escape_md(value: str) -> str:
    """A value from a query as plain text: its characters do not format the card."""
    value = " ".join(str(value).split("\n"))
    return "".join("\\" + ch if ch in ESCAPED else ch for ch in value)


def _inline(text: str) -> list[tuple[str, bool]]:
    tokens: list[tuple[str, str]] = []  # (kind, text): text, bold, italic
    pos = 0
    for m in _TOKEN.finditer(text):
        if m.start() > pos:
            tokens.append(("text", text[pos:m.start()]))
        tok = m.group()
        if tok.startswith("\\"):
            tokens.append(("text", tok[1]))
        else:
            tokens.append(("bold" if len(tok) == 2 else "italic", tok))
        pos = m.end()
    if pos < len(text):
        tokens.append(("text", text[pos:]))
    # a marker without its partner is plain text
    for kind in ("bold", "italic"):
        marks = [i for i, (k, _) in enumerate(tokens) if k == kind]
        if len(marks) % 2:
            i = marks[-1]
            tokens[i] = ("text", tokens[i][1])
    runs: list[tuple[str, bool]] = []
    bold = False
    for kind, tok in tokens:
        if kind == "bold":
            bold = not bold
        elif kind == "text":
            if runs and runs[-1][1] == bold:
                runs[-1] = (runs[-1][0] + tok, bold)
            else:
                runs.append((tok, bold))
    return [r for r in runs if r[0]]


def parse(text: str) -> list[Line]:
    """The lines of a card; empty lines at the start and the end are dropped, several
    empty lines in a row count as one."""
    lines: list[Line] = []
    for raw in text.replace("\r\n", "\n").split("\n"):
        line = raw.strip()
        if not line:
            if lines and lines[-1].kind != "gap":
                lines.append(Line("gap", []))
            continue
        if re.fullmatch(r"(-\s*){3,}|(\*\s*){3,}|(_\s*){3,}", line):
            lines.append(Line("hr", []))
        elif m := re.match(r"^(#{1,6})\s+(.*)$", line):
            lines.append(Line("h1" if len(m.group(1)) == 1 else "h2", _inline(m.group(2))))
        elif m := re.match(r"^[-*+]\s+(.*)$", line):
            lines.append(Line("li", _inline(m.group(1))))
        else:
            lines.append(Line("p", _inline(line)))
    while lines and lines[-1].kind == "gap":
        lines.pop()
    return lines


def to_html(text: str) -> Markup:
    """The card for the web pages, escaped (the live view and the preview)."""
    out: list[str] = []
    in_list = False
    for line in parse(text):
        if line.kind == "li" and not in_list:
            out.append("<ul>")
            in_list = True
        elif line.kind != "li" and in_list:
            out.append("</ul>")
            in_list = False
        inner = "".join(f"<strong>{escape(t)}</strong>" if b else str(escape(t))
                        for t, b in line.runs)
        if line.kind == "h1":
            out.append(f'<p class="h1">{inner}</p>')
        elif line.kind == "h2":
            out.append(f'<p class="h2">{inner}</p>')
        elif line.kind == "li":
            out.append(f"<li>{inner}</li>")
        elif line.kind == "hr":
            out.append("<hr>")
        elif line.kind == "gap":
            out.append('<div class="gap"></div>')
        else:
            out.append(f"<p>{inner}</p>")
    if in_list:
        out.append("</ul>")
    return Markup("".join(out))


# ------------------------------------------------------------------ the file
def _folders(data_dir: Path, write: bool = False) -> list[Path]:
    """Memory first, then the data folder (ADR 0069): a card with the time in it changes
    every minute. Both processes run as the same user."""
    from pishow import cache

    ram = cache.scratch_dir(data_dir, 64 * 1024) if write else cache.ram_folder()
    return [ram, data_dir] if ram not in (None, data_dir) else [data_dir]


def path(data_dir: Path) -> Path:
    """The file the display reads: the one in memory if there is one."""
    folders = _folders(data_dir)
    for folder in folders:
        if (folder / CARD_FILE).exists():
            return folder / CARD_FILE
    return folders[0] / CARD_FILE


def write(data_dir: Path, card_id: str | None, text: str) -> None:
    """Server: the text of the card that is on (None: no card)."""
    data = {"card": card_id, "text": text if card_id else "", "written": time.time()}
    folders = _folders(data_dir, write=True)
    # an older file in the other folder must not answer for this one
    for other in [f for f in _folders(data_dir) if f != folders[0]]:
        (other / CARD_FILE).unlink(missing_ok=True)
    data_dir = folders[0]
    fd, tmp = tempfile.mkstemp(dir=data_dir, prefix=f".{CARD_FILE}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False)
        os.chmod(tmp, 0o644)
        os.replace(tmp, data_dir / CARD_FILE)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def read(data_dir: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path(data_dir).read_text("utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("text"), str):
        return None
    return data


def shown_text(cfg: Any, data: dict[str, Any] | None, now: datetime | None = None,
               wall: float | None = None) -> str:
    """Display: the text to draw now, or "" (no card on, the file belongs to another card
    or is too old)."""
    card = active_card(cfg, now)
    if card is None or not data or data.get("card") != card.id:
        return ""
    written = data.get("written")
    wall = time.time() if wall is None else wall
    if not isinstance(written, int | float) or wall - written > MAX_AGE_S:
        return ""
    return str(data["text"])
