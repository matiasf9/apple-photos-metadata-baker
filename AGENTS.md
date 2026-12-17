# AGENTS.md: runbook for running this pipeline on someone's photo library

This file is for an AI agent, or a careful human, running the pipeline end to end on a real
library. The README explains what the project does. This file explains how to run it safely.

## Ground rules

1. **These are someone's irreplaceable photos.** Assume there is no other backup. Every
   step below must be verifiable and reversible, and you only move forward when the
   previous step's check passed.
2. **Never delete photos yourself.** No script here deletes photos. Deleting happens once, by
   the user, in Photos (Phase 6), after they approve it. Deleting *albums* is harmless (it
   never deletes photos), but still say what you delete.
3. **Never empty "Recently Deleted"**, and tell the user not to for a few weeks. It is the undo.
4. **Stop and report** whenever a check fails, a count doesn't add up, or Photos behaves
   unexpectedly. Don't work around a failed check. Fix the cause or ask.
5. **Don't edit the user's library by any other means** (SQLite writes, deleting files inside
   the `.photoslibrary` package). Read the database with osxphotos; change things only
   through the scripts here (AppleScript via photoscript).
6. **Privacy.** Photo names, places and people are personal. Don't paste them into
   commits, issues or anything that leaves the machine.
7. **Long runs.** Steps 2, 4, 5 and 6 can take hours on large libraries. Run them in the
   background with a log file, and watch progress rather than blocking.

Commands below assume the repo root as working directory and `PY=./venv/bin/python`.

## Phase 0: preflight (read only)

```bash
brew install exiftool ffmpeg
python3 -m venv venv && ./venv/bin/pip install -r requirements.txt
$PY -m unittest discover -s tests -t .
ls ~/Pictures/Photos\ Library.photoslibrary/database/   # must list files (Full Disk Access)
```

- If osxphotos errors with `no such table` or similar, the macOS version is newer than the
  pinned osxphotos. Upgrade `osxphotos` (and `photoscript` if pip complains), re-run the
  tests, and commit the bump.
- Ask the user to **open Photos and dismiss any "What's New" / welcome sheet**. While it is up,
  every AppleScript call blocks forever with no error. If any later step seems stuck with
  0% CPU, check this first.
- Note down the starting counts. Later phases compare against them:
  ```bash
  $PY -c "import osxphotos as o; d=o.PhotosDB(); print('live', len(d.photos()), 'recently deleted', len(d.photos(intrash=True)))"
  ```
- Free disk: needs about 2× the size of the flagged photos (export + backup). Check after Step 1.

## Phase 1: find the photos (Step 1)

```bash
$PY 01_detect_mismatches.py --dry-run
```
Show the user the per-reason breakdown. Ask them to name 1–2 photos they remember fixing and
confirm those are flagged. Then:
```bash
$PY 01_detect_mismatches.py
```
**Check:** the album `Mismatched_Metadata` holds the number of photos the dry run reported (the
script re-reads and verifies; exit code 0).

## Phase 2: bake and verify (Steps 2, 2b, 3)

```bash
$PY 02_export_and_bake.py --force-download     # background + log for big albums
$PY 02b_remux_unbakeable_videos.py              # only if Step 2 reported AVI/MPG/3GP videos
$PY 03_verify_export.py
```
**Check:** `03_verify_export.py` exits 0 and reports N/N OK with N = the album size, and
`export_temp/_NOT_EXPORTED_*.txt` does not exist. If photos remain in that report, resolve
them (usually `--force-download` or 2b) before continuing. Photos that can't be fixed must
stay out of any deletion. Step 8 refuses to stage anything that has no copy.

## Phase 3: import the copies (Steps 4, 5)

```bash
$PY 04_reimport_fixed.py
$PY 05_carry_over_library_info.py --dry-run
$PY 05_carry_over_library_info.py
$PY 05_carry_over_library_info.py --dry-run   # must report 0 copies needing changes
```
**Check:**
- `Mismatched_Metadata_Fixed` has one copy per original (more if Live Photos or RAW pairs count
  separately; Step 5's pairing reports N/N paired and 0 problems).
- Step 5's dry run reports `Copies needing changes: 0`. Re-run Step 5 until it does (a failed
  album add, `-600`, is usually Photos being busy).
- Spot-check 3–5 copies in Photos with the user: date, time and map location as expected.

If a copy was wrong and you regenerated its file (e.g. `02b ... --uuid <uuid>` then Step 4
again), the old copy is still in the Fixed album. Step 8 detects these "superseded copies" and
puts them in `_DELETE_discarded_copies`.

## Phase 4: back up (Step 6)

```bash
$PY 06_backup_originals.py --dest ~/Pictures/PhotosBackup_$(date +%F) --zip --zip-include-export export_temp
```
**Check:** "Backup check: N/N photos complete" and the zip was written and tested. If
originals are missing (common for edited photos stored only in iCloud), the script asks Photos
directly. If they're still missing, Photos is probably blocked (see Phase 0); fix it and re-run.
**Tell the user where the zip is and to copy it to an external drive now.** Get their
confirmation before Phase 6.

## Phase 5: quality and staging (Steps 7, 8)

```bash
$PY 07_compare_quality.py --backup-dir ~/Pictures/PhotosBackup_<date>
$PY 08_stage_deletion.py --dry-run --quality-report export_temp/_quality_report.json
$PY 08_stage_deletion.py --quality-report export_temp/_quality_report.json
```
Step 7 only looks at copies that aren't byte-identical to their original: converted BMP/GIF,
re-encoded MPEG-1/3GP video, and photos edited in Photos (the copy is the edit; the untouched
original survives only in the backup). It passes a copy when:
- SSIM ≥ 0.97
- frame count is within 1
- duration is within 0.1 s
- audio and video stay in sync
- no animation was lost
- for edited photos, the untouched original is in the backup

Show the user the failures. Failed items stay in `_REVIEW_quality` and are **not** deleted
unless the user decides so. A video that lost frames can be regenerated with
`02b_remux_unbakeable_videos.py --uuid <uuid>`, followed by Steps 3–5 and 7–8 again.

**Check:** Step 8 ends with "Staging verified. Nothing was deleted." and reports the counts:

| Album | Expected contents |
|---|---|
| `_DELETE_originals` | originals whose copy is lossless or passed Step 7 |
| `_REVIEW_quality` | the rest of the originals |
| `_DELETE_discarded_copies` | superseded or test imports, no keeper, no original |

## Phase 6: the deletion (the user does it, or approves it explicitly)

Write down the "recently deleted" count first. Then, in Photos:
1. Open `_DELETE_originals`, click one photo, ⌘A, then **⌘⌫** (Command-Delete). Plain Delete only
   removes photos from the album. Confirm. For thousands of photos, wait until the Recently
   Deleted count stops growing.
2. Same for `_DELETE_discarded_copies`.
3. `_REVIEW_quality`: only if the user decided to.

If you drive Photos with computer-use, clicking a photo in grid view may *open* it; press
Escape/back, then select. Ask the user to approve before pressing ⌘⌫.

## Phase 7: verify and tidy (Step 9)

```bash
$PY 09_verify_after_deletion.py
$PY 09_verify_after_deletion.py --delete-empty-albums --rename-fixed-album "Corrected photos"
```
**Check:**
- Originals: N, all in Recently Deleted.
- Kept copies: N, all in the library.
- "Other items in Recently Deleted" equals the count noted before Phase 6.
- 0 pairing problems and 0 differences.

If a kept copy shows up in Recently Deleted, tell the user to recover it right away.

Final message to the user:
- where the backup zip is (keep it, ideally on an external drive)
- don't empty Recently Deleted for a few weeks; it empties itself after 30 days
- `export_temp/` can be deleted once they're confident (the zip has the baked copies too)
- named faces are re-recognized by Photos over time; the JSON sidecars in the backup list them

## Rollback

| Situation | Undo |
|---|---|
| Before Phase 6 | Nothing was deleted. Delete the pipeline albums and, if wanted, the copies in `Mismatched_Metadata_Fixed` (⌘⌫). The library is back to where it started. |
| After Phase 6, within 30 days | Photos › Recently Deleted › select › Recover. Album membership comes back with them. |
| After 30 days | Re-import from the backup zip (`originals/<uuid>/`); dates and places are in the `.json` sidecars. |

## Known traps (details in docs/LESSONS.md)

- A "What's New" sheet blocks AppleScript silently. Dismiss it, restart Photos if needed.
- Photos' AppleScript `add` silently drops whole batches. Every script re-reads and verifies.
- osxphotos `photos(albums=[name])` still matches albums that were deleted. Use
  `PhotosDB().album_info` for live albums.
- Never carry pipeline albums over to copies; Step 5 excludes them. Otherwise the keepers end up
  staged for deletion too, and Step 8 refuses to continue.
- Re-encoding variable-frame-rate phone video needs `-fps_mode passthrough`, or frames are
  dropped and the audio drifts. Step 2b does this and Step 7 catches it.
