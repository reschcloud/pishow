# 0018 – Remote folders are listed, and pictures are loaded into a limited cache

- Status: accepted; the deletion check is superseded by 0022
- Date: 2026-12-16

## Context

ADR 0007 copies each remote source completely into `library/<source id>/`. A large
Nextcloud or NAS folder (tens of thousands of pictures) does not fit on an SD card, and
every sync writes to the card. Users want to set how much space the frame uses, and the
frame must keep running when the source is offline. Some users want the cache on a USB
stick to protect the SD card.

## Decision

- Supersedes ADR 0007 for folder sources (`nextcloud_share`, `webdav`, `sftp`, `smb`).
  Dropbox links and picture addresses keep their full copy (ADR 0015, 0017).
- A sync runs `rclone lsjson -R --files-only` and keeps one row per picture in `images`
  (`remote = 1`) without the file. The listing is applied in one transaction. If it
  would remove more than half of the rows (and more than 20), nothing is removed
  (`too_many_deletions`), as `--max-delete` does for copies.
- A picture is loaded with `rclone cat` when it is needed: the display loads the next
  picture while it shows the current one; the web pages load an original on request.
  Each file is written under a temporary name, synced and renamed.
- The cache has a limit (`system.cache_gb`; 0 = automatic: half of the card, 1 GB stays
  free; 90 % of a drive of its own). Over the limit, the pictures loaded first are
  deleted first (`cached_at`); the 2 pictures loaded last always stay. With
  `system.cache = false` the limit is 0, so only these 2 stay.
- `system.cache_dir` moves the cache to a folder on another drive
  (`<cache_dir>/pishow-cache/<source id>/`). The folder counts only if it is on another
  file system than `/var/lib/pishow`; without the drive the cache uses the card, so an
  unmounted mount point never fills the card. Previews stay on the card.
- A source that does not answer is marked offline for 5 minutes; meanwhile the
  slideshow shows only its cached pictures. A missing picture is not marked broken.
- rclone gets only read commands from the remote: `lsjson`, `cat`, `lsf`, and `sync`/
  `copy` from the remote to the Pi.

## Consequences

- Any folder size works; the card holds only what the limit allows.
- Title, rating and keywords of a picture are known only after it was loaded one time.
  The rating filter lets unread pictures pass; the exclude list matches them by path.
- A picture that was never loaded cannot be shown offline.
- Old full copies become the cache at the first listing (no second download).

## Alternatives considered

- **Keep full copies with a size limit** – a partial copy is a random subset, and every
  sync still writes the whole folder.
- **rclone mount with VFS cache** – needs FUSE, a long-running mount and root setup; a
  hanging mount blocks the display.
- **Cache on the USB drive without the file-system check** – a missing stick leaves an
  empty mount point on the card, and the cache would fill the card.
