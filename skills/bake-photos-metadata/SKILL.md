---
name: bake-photos-metadata
description: Find photos and videos whose date, time, or location was edited only inside the Apple Photos database, bake those values into the media files themselves, re-import with albums/favorites/keywords preserved, back up originals, verify quality, stage cleanup safely, and verify after manual deletion. Use when the user wants to bake, persist, or export Apple Photos metadata edits on macOS.
version: "1.0.0"
license: MIT
tags:
  - apple-photos
  - exif
  - exiftool
  - macos
  - metadata
  - osxphotos
keywords:
  - apple photos
  - exif
  - gps
  - date fixed
  - metadata baker
  - macos photos
  - icloud photos
---

# Apple Photos Metadata Baker

Bake date, time, UTC offset, and GPS edits stored only in the Apple Photos database into the actual image and video files, verify every output, carry over library-only metadata, and safely guide the user through removing the originals.

## Prerequisites & Platform

- **macOS only** (Apple Photos app + `osascript`). Tested on macOS 27 with `osxphotos 0.78.3`.
- **Python 3.10+**
- **Homebrew tools:** `exiftool` (required) and `ffmpeg` / `ffprobe` (needed for AVI/MPG/3GP video conversion in Step 2b and quality checks in Step 7):
  ```bash
  brew install exiftool ffmpeg
  ```
- **Full Disk Access** for the terminal/IDE running these scripts (System Settings › Privacy & Security › Full Disk Access).
- **Automation permission** for Photos.app (macOS prompts on first AppleScript call).
- **Photos.app ready:** Open Photos once and dismiss any "What's New" or welcome sheet before starting; otherwise AppleScript calls hang silently at 0% CPU.
- **Disk space:** Roughly 2× the total size of the flagged photos (`export_temp/` + backup archive).

## Standalone Layout & Working Directory Rule

Resolve `<SKILL_DIR>` from the directory containing this `SKILL.md`:

```text
<SKILL_DIR>/
├── SKILL.md
├── LICENSE
├── requirements.txt
├── references/
│   ├── RUNBOOK.md
│   └── LESSONS.md
└── scripts/
    ├── pipeline_common.py
    ├── 00_preflight.py          # included when present
    ├── 01_detect_mismatches.py
    └── ...
```

**Never write `venv/`, `export_temp/`, backups, or logs inside `<SKILL_DIR>`.** Create a dedicated user working directory and pass `--export-dir` explicitly to every script that uses it:

```bash
WORKDIR="$HOME/PhotosMetadataBake"
mkdir -p "$WORKDIR"
python3 -m venv "$WORKDIR/venv"
"$WORKDIR/venv/bin/pip" install -r "<SKILL_DIR>/requirements.txt"
PY="$WORKDIR/venv/bin/python"
SCRIPTS="<SKILL_DIR>/scripts"
EXPORT_DIR="$WORKDIR/export_temp"
```

Read `<SKILL_DIR>/references/RUNBOOK.md` fully before running anything, and consult `<SKILL_DIR>/references/LESSONS.md` if Photos, `osxphotos`, or video re-encoding behaves unexpectedly.

## Ground Rules (Non-Negotiable)

1. **Treat photos as irreplaceable.** Assume there is no other backup. Move to the next phase only after the current phase's **Check** passes.
2. **Never delete photos yourself.** No script deletes photos. Deletion happens once, by the user, in Photos (Phase 6), after explicit approval. Deleting empty *albums* is safe, but still report what was removed.
3. **Never empty "Recently Deleted."** Remind the user to keep it for a few weeks (it is the 30-day undo).
4. **Stop and report** on any failed check, mismatched count, or unexpected Photos behavior. Fix the root cause or ask—do not bypass checks.
5. **Never mutate the `.photoslibrary` package directly** (no SQLite writes, no deleting internal files). Read via `osxphotos`; modify via the bundled scripts (AppleScript/`photoscript`).
6. **Protect privacy.** Do not paste personal filenames, locations, or people names into commits, issues, or anything leaving the user's machine.
7. **Run long steps in the background** (Steps 2, 4, 5, 6) with log files under `"$WORKDIR/"` and report progress counts.

## Phase-by-Phase Workflow

Track Phases 0–7 as a checklist and only advance when each check passes.

### Phase 0: Preflight (read only)
- If `"$SCRIPTS/00_preflight.py"` exists, run it first:
  ```bash
  "$PY" "$SCRIPTS/00_preflight.py" --export-dir "$WORKDIR"
  ```
- Confirm `exiftool` and `ffmpeg` are installed, Full Disk Access works (`ls ~/Pictures/Photos\ Library.photoslibrary/database/`), Photos has no blocking "What's New" sheet, and record starting library counts:
  ```bash
  "$PY" -c "import osxphotos as o; d=o.PhotosDB(); print('live', len(d.photos()), 'recently deleted', len(d.photos(intrash=True)))"
  ```
- If `osxphotos` fails with `no such table`, upgrade `osxphotos` (and `photoscript`) in `"$WORKDIR/venv"`.

### Phase 1: Detect mismatches (Step 1)
```bash
"$PY" "$SCRIPTS/01_detect_mismatches.py" --dry-run
```
- Show the user the per-reason breakdown and verify 1–2 photos they remember fixing are included.
- After confirmation, run without `--dry-run`.
- **Check:** Album `Mismatched_Metadata` matches the dry-run count (exit code 0).

### Phase 2: Export, bake, and verify (Steps 2, 2b, 3)
```bash
"$PY" "$SCRIPTS/02_export_and_bake.py" --export-dir "$EXPORT_DIR" --force-download
"$PY" "$SCRIPTS/02b_remux_unbakeable_videos.py" --export-dir "$EXPORT_DIR"   # only if Step 2 listed AVI/MPG/3GP
"$PY" "$SCRIPTS/03_verify_export.py" --export-dir "$EXPORT_DIR"
```
- **Check:** `03_verify_export.py` exits 0 with N/N OK and `"$EXPORT_DIR/_NOT_EXPORTED_do_not_delete_from_Mismatched_Metadata.txt"` does not exist.

### Phase 3: Re-import and carry over library info (Steps 4, 5)
```bash
"$PY" "$SCRIPTS/04_reimport_fixed.py" --export-dir "$EXPORT_DIR"
"$PY" "$SCRIPTS/05_carry_over_library_info.py" --export-dir "$EXPORT_DIR" --dry-run
"$PY" "$SCRIPTS/05_carry_over_library_info.py" --export-dir "$EXPORT_DIR"
"$PY" "$SCRIPTS/05_carry_over_library_info.py" --export-dir "$EXPORT_DIR" --dry-run
```
- **Check:** Pairing reports N/N paired with 0 problems; Step 5 `--dry-run` reports 0 copies needing changes; spot-check 3–5 copies in Photos with the user.

### Phase 4: Back up originals (Step 6)
```bash
BACKUP_DIR="$HOME/Pictures/PhotosBackup_$(date +%F)"
"$PY" "$SCRIPTS/06_backup_originals.py" --dest "$BACKUP_DIR" --zip --zip-include-export "$EXPORT_DIR"
```
- **Check:** `"Backup check: N/N photos complete"` and the zip was written and tested.
- Tell the user the exact backup zip path and size and ask them to copy it to an external drive **before** Phase 6.

### Phase 5: Quality check and staging (Steps 7, 8)
```bash
"$PY" "$SCRIPTS/07_compare_quality.py" --export-dir "$EXPORT_DIR" --backup-dir "$BACKUP_DIR"
"$PY" "$SCRIPTS/08_stage_deletion.py" --export-dir "$EXPORT_DIR" --dry-run --quality-report "$EXPORT_DIR/_quality_report.json"
"$PY" "$SCRIPTS/08_stage_deletion.py" --export-dir "$EXPORT_DIR" --quality-report "$EXPORT_DIR/_quality_report.json"
```
- **Check:** Step 8 prints `"Staging verified. Nothing was deleted."`
- Show the user: backup zip path & size, any Step 7 failures (kept in `_REVIEW_quality`), and staging counts (`_DELETE_originals`, `_REVIEW_quality`, `_DELETE_discarded_copies`). Ask for explicit approval before Phase 6.

### Phase 6: Manual deletion (by the user, in Photos)
- Record the current "Recently Deleted" count first.
- In Photos, open `_DELETE_originals`, press `⌘A`, then **`⌘⌫`** (Command-Delete; plain Delete only removes from the album). Repeat for `_DELETE_discarded_copies`.
- Leave `_REVIEW_quality` untouched unless the user decides to delete those items.

### Phase 7: Post-deletion verification and tidy (Step 9)
```bash
"$PY" "$SCRIPTS/09_verify_after_deletion.py" --export-dir "$EXPORT_DIR"
"$PY" "$SCRIPTS/09_verify_after_deletion.py" --export-dir "$EXPORT_DIR" --delete-empty-albums --rename-fixed-album "Corrected photos"
```
- **Check:** All originals are in Recently Deleted, all kept copies are live with 0 pairing problems and 0 differences, and "Other items in Recently Deleted" matches the pre-Phase-6 count.
- Remind the user: keep the backup zip on an external drive, don't empty Recently Deleted for a few weeks, `$EXPORT_DIR` can be cleaned up once satisfied, and named faces are re-recognized by Photos over time (sidecar JSONs in the backup list them).

## Known Limitations

- Named faces / People tags cannot be reassigned by script (Photos re-recognizes faces automatically; the backup JSON sidecars retain the names).
- Hidden photos and Shared Album items are skipped by Step 1.
- Edited photos re-import as the rendered edit; untouched originals are preserved in the Step 6 backup.
