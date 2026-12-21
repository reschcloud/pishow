---
name: review-collector
description: Prepares a review of the current state of pishow - file inventory per area, recent changes, project checks. Call before every review.
tools: Bash, Glob
model: haiku
---
You prepare a code review of the current state of pishow (the working tree, not a diff).
You judge nothing and change no file.

Work in the repository root. Write everything to `/tmp/pishow-review/` (create it, delete
old files in it first).

1. Areas: write `/tmp/pishow-review/areas.txt`. For each area below, a heading
   `## <area>` and then one line per tracked file that exists (`git ls-files`, plus
   untracked files from `git ls-files --others --exclude-standard` outside `data/` and
   `backups/`) with its line count. Leave out binary files (pictures, fonts, `.tsv`,
   3D models).
   - `display`: `src/pishow/display/`, `imaging.py`, `metadata.py`, `overlay.py`,
     `playlist.py`, `schedule.py`, `screenshot.py`, `geomap.py`, `geo.py`, `ipc.py`
   - `server`: `src/pishow/server/*.py`, `backup.py`, `credentials.py`, `factory.py`,
     `i18n.py`, `infocards.py`, `queries.py`, `notify.py`, `uploads.py`, `logbook.py`
   - `sources`: `src/pishow/sources/`, `cache.py`, `indexer.py`, `db.py`, `config.py`,
     `stats.py`
   - `system`: `install.sh`, `src/pishow/sbin/`, `scripts/`, `deploy/`, `system.py`,
     `usb.py`, `wifi.py`, `selfupdate.py`, `updatecheck.py`, `cli.py`, `paths.py`,
     `version.py`, `.github/workflows/`
   - `web`: `src/pishow/server/templates/`, `src/pishow/server/static/` (only `.js`,
     `.css`, `.svg` written by hand, `.webmanifest`), `forms.py`, `web.py`,
     `cards_web.py`, `pwa.py`
   - `texts`: `src/pishow/locales/`, `src/pishow/display/render.py`, `overlay.py`,
     `infocards.py`
   - `tests`: `tests/`
   A file may be in more than one area. List at the end every source file under `src/`
   that is in no area, under `## unassigned`.
2. Recent changes: `git describe --tags --abbrev=0` is the last release. Write
   `git diff --stat <tag>` and `git status --short` to `/tmp/pishow-review/recent.txt`.
3. Checks (the verify commands of AGENTS.md). Run each one, also when an earlier one
   fails, and write its exit code and the last 60 lines of its output to
   `/tmp/pishow-review/checks.txt`:
   - `.venv/bin/pytest -q`
   - `.venv/bin/ruff check src tests tools`
   - `shellcheck -s sh -S warning install.sh scripts/*.sh src/pishow/sbin/pishow-wifi src/pishow/sbin/pishow-usb`
   - `reuse lint`
   A tool that is not installed is noted as "not run", not as a failure.
4. Answer ONLY with: the line count per area, the unassigned files, the files changed
   since the last release, and the result of each check (pass / fail / not run), one
   line each. Do not output file contents.
