# 0057 – One look per kind of action

- Status: accepted
- Date: 2026-12-19

## Context

A UI audit (Nielsen heuristic 4 "Consistency and standards", WCAG 2.2 SC 3.2.4
"Consistent Identification", Material 3 button emphasis) found actions of the same kind
that looked or were named differently: "Remove" and "Delete" for the same deletion, the
`check` icon for save, test and switch on, several primary buttons in one card, help as
paragraphs, tap targets below 44 px. The shared design principles (ADR 0005) have no rules
for buttons yet.

## Decision

- **Emphasis:** one `primary` button per card or form, for its main action; it comes first
  in its `.actions` row. Secondary actions use the default style, low-emphasis actions in
  bars `ghost`. `danger` only for actions that destroy data or switch the device off.
- **Not undoable:** actions that destroy data (delete a picture source or pictures, format
  a drive, restore a backup, renew the API token, reset the certificate) are `danger` and
  ask for confirmation naming the object. Actions that change the device state (restart,
  shut down, self-update) count down 10 s with a cancel (`data-countdown`). Removing one
  entry from a list (a word, a saved network) needs neither.
- **Words:** "Delete"/"Löschen" when data is gone; "Remove"/"Entfernen" when only an entry
  of a list or the settings goes away; "Test"/"testen" for checks of a source.
- **Icons:** one icon per action (`icons.py`): `check` save, `test` test, `send` send a
  message, `update` check for updates, `scan` search for networks, `sync` sync, `upload`
  upload, `download` download, `delete` delete, `close` remove an entry or close,
  `stop` end a mode, `switch_on`/`switch_off` switches, `eject` eject, `more` show more,
  `edit` edit, `reset` back to defaults. `info` is only the help "i".
- **Help** of a field, card or page is an "i" (`m.info`); paragraphs only for states
  (running, countdown, not shown) and inside disclosure sections (`details`).
- **Status** is always a badge with dot and word. **Empty states** are one `.muted` line
  inside a card.
- **Touch:** on `pointer: coarse`, every tap target is at least 44 px.
- **Repeated controls** come from one macro (`m.marks` for favorite and hide).
- Deviation from DESIGN.md section 6 ("no extra back arrows"): settings pages keep the
  back link to the settings overview below 900 px width, where the side bar is hidden;
  wider screens hide it.

## Consequences

- New buttons follow a table instead of the look of their neighbours.
- The rules are a candidate for a "Buttons and actions" section in the shared DESIGN.md.

## Alternatives considered

- **Countdown for every action that cannot be undone** – a countdown that starts a
  deletion by itself is riskier than a question that names what is deleted.
