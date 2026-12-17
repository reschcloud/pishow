# 0022 – The picture source is the truth: what it removes, the frame removes

- Status: accepted
- Date: 2026-12-17

## Context

ADR 0018 refuses a listing of a remote folder that would remove more than half of its
pictures (and more than 20), so that a wrong path or an emptied folder cannot empty the
frame. In practice this keeps pictures on the frame that the owner deleted on purpose
(for example after sorting out a folder), and the sync stops with an error that users
do not understand. A source that does not answer does not give a listing at all, so it
is not affected by this check.

## Decision

- Supersedes the deletion check (`too_many_deletions`) of ADR 0018. Each listing that
  rclone completes without an error is applied fully: pictures that are no longer
  listed lose their row, their cached file and their previews, however many they are.
- A source that does not answer, or answers with an error (also "directory not found":
  a missing folder is a moved or unmounted source), keeps all its rows. The slideshow
  continues with the cached pictures (ADR 0018).
- If the source answers "not found" for one picture when it is loaded, the picture is
  removed at once (`cache.forget`), not only at the next listing.
- Deleting a picture source always deletes its copy or its cached pictures. There is no
  option to keep them; to keep a source but change it, edit it.
- The cache of one picture source can be emptied on its settings page; the listing
  stays.
- Copies of Dropbox links and picture addresses (ADR 0015, 0017) keep `--max-delete` and
  their own limits.

## Consequences

- The frame shows what the source has, a few minutes after each change.
- A folder emptied by mistake empties the frame at the next listing. The pictures come
  back with the next listing after the folder is restored (loaded again when needed).
- No more sync errors for large deletions.

## Alternatives considered

- **Keep the check and add a button "remove anyway"** – one more decision for the user
  for each larger change; the owner of the source already decided.
- **Keep pictures of a deleted source on the card** – the files would have no row and
  no owner; the cache would fill with pictures that never show.
