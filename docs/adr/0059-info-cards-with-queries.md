# 0059 – Info cards with values from queries, like REST sensors of Home Assistant

- Status: accepted; the format and place of the card schedules superseded by 0072
- Date: 2026-12-19

## Context

People want to see more than pictures on the frame: the weather, the next waste
collection, a value from their home automation. The values come from HTTP APIs on the
web or in the home network. The frame has fixed places for its other elements (ADR 0056):
the picture info bottom left, the map or the QR code bottom right, the ad-hoc badge top
left. The top-right corner is free.

Many users of such frames know Home Assistant. Its REST sensors ask an address and make
values with Jinja templates (`value_json`); its Markdown card mixes text and templates.
Jinja2 is already a dependency of the server (pure Python from apt, ADR 0006).

Until now the server asked the internet only for the update check and, when set up,
Telegram (ADR 0023).

## Decision

- **Info cards** (`config.cards`, a list): a name, a text in Markdown with Jinja
  templates, and a schedule with time windows for weekdays and the weekend (the format of
  the screen schedule). Only one card is on at a time: the first card in the list whose
  schedule wants it now (`infocards.active_card`). The order is set in the settings.
- **Queries** (`config.queries`, a list shared by all cards): a name (a template
  variable), an address, optional headers, an interval of at least 5 minutes, certificate
  check on or off, and named values: one `name = template` per line, the template seeing
  `value_json` and `value` like a REST sensor's `value_template`. Only GET. The secret of
  a query (API key, token) is in `credentials.toml` (`query_secrets`) and goes into the
  address or a header as `{{ secret }}`; it is never logged or shown, and only the
  encrypted backup holds it.
- In a card, `{{ q.name }}` is a value of the query `q`, `{{ q.json }}` its parsed answer,
  `{{ q.value }}` its text, `{{ q.updated }}` the time of the answer. Helpers as in Home
  Assistant: `now()`, `as_timestamp`, `as_datetime`, `timestamp_custom`,
  `timestamp_local`, `iif`, `b64encode`; and for the frame's languages `number(digits)`
  (decimal comma in German) and `weekday`. A value that is missing shows as "–".
- All templates run in Jinja's `SandboxedEnvironment`, in the server only. A value of a
  query is put into a card as plain text: Markdown characters in it are escaped. Output is
  limited (4 KB per value, 16 KB per card); answers to 256 KB; requests to 10 s; redirects
  only to http(s).
- A server thread (`queries.Queries`) asks only the queries that the card on now, or the
  card on in 5 minutes, uses, at their intervals; after a failure again after at most 5
  minutes. The last good values count for 3 intervals. A change between working and
  failing is written to the log.
- The server writes the finished Markdown of the card on now into
  `/var/lib/pishow/card.json` (when it changes, at least every 30 minutes). The display
  reads it every 5 seconds and draws it with Pillow into the top-right corner, in the
  font of the picture info, with its own width, text size, distances and background
  (`config.infocard`). The display checks the schedule itself, so a card leaves the
  screen at the end of its time also when the server does not write, and ignores a file
  older than 65 minutes.
- Markdown is a small part of it, one source line per screen line: `#`/`##` headings,
  `- ` list items, `---` rules, `**bold**`; `*italic*` is shown upright (the shipped
  fonts have no italic).
- `GET /api/v1/cards/active` (level view) and the live view show the card on the screen.

## Consequences

- The frame shows anything an HTTP API offers, without code for each service; recipes
  of Home Assistant users mostly work as they are.
- The server asks addresses that the admin sets up. This is a second exception to "the
  server fetches only what it needs", like Telegram: only after the admin set it up, and
  only while a card that uses the query is on.
- A template can loop for a long time; it runs in the server's thread for queries or a
  preview request, never in the display loop. Only the admin writes templates.
- A card has at most the height of the screen minus its margins; lines that do not fit
  are left out.

## Alternatives considered

- **Own placeholder syntax with filters (`{owm.temp|round}`)** – less to learn for
  people new to it, but a second language beside Jinja, and Home Assistant users could not
  reuse their templates.
- **Queries per card** – simpler pages, but two cards with the same data (morning and
  evening weather) would ask twice.
- **POST and other methods** – some APIs need them, but a request that changes something
  should not run every few minutes from a picture frame; GET covers the usual weather,
  calendar and home automation APIs.
- **The display asks the queries itself** – it would need the secrets and the network
  code in the process that must never stall; the server already has both.
- **A full Markdown library** – it produces HTML; the screen needs lines and runs for
  Pillow, which the small parser gives directly.
