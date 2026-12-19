# 0052 – Word filter on its own searchable page

- Status: accepted
- Date: 2026-12-19

## Context

The slideshow settings contained the word filter as pills directly in the form. With
hundreds of words, especially long picture paths, the page became very tall and every
keystroke in the add field rebuilt all pills, which slowed the page (extends 0035).

## Decision

- “Hide pictures” is a page of its own at `/settings/hidden`, linked from the slideshow
  settings. The slideshow form no longer edits `slideshow.exclude`, so saving it keeps
  the filter unchanged.
- The page shows the entries as a compact list with a search field, 100 entries at a
  time and a “Show more” button. Typing in the add field updates only the suggestions
  and duplicate hint, not the list.
- Without JavaScript the page still shows all entries in the textarea; JavaScript hides
  the textarea and renders the list from it.

## Consequences

The slideshow settings stay short and fast regardless of the size of the filter. The
words live in the same configuration field and keep working for hiding a picture from
the live view or the picture page. Links from a hidden picture point to the new page.

## Alternatives considered

- **Keep the pills in the slideshow form** – every picture change or word addition would
  still build a large DOM and make the settings page slow.
- **Only a textarea** – simple, but searching and removing single entries is awkward with
  hundreds of lines.
