# Apple Photos Metadata Baker

[![Tests](https://github.com/matiasf9/apple-photos-metadata-baker/actions/workflows/test.yml/badge.svg)](https://github.com/matiasf9/apple-photos-metadata-baker/actions/workflows/test.yml)

When you fix a photo's **date, time or location** in Apple Photos, Photos saves the fix in its
own database, not in the file. Export the photo, move to Google Photos or any other app, or
just copy the files, and the fix is gone.

This repo finds every photo whose date or place you changed in Photos and writes (*bakes*)
those values into the file itself. It puts the fixed files back into Photos, carries over
their albums, favorites and keywords, and backs up the originals. Every result is checked
before anything is deleted. The originals are then removed from the library, so each photo
appears once, now with metadata that travels with it.

It runs locally on your Mac. Nothing is uploaded anywhere except through iCloud Photos, if
you already use it.

> **Using an AI coding agent?** Point it at this repo and ask it to "follow AGENTS.md". That
> file is the step-by-step runbook with every check and stop condition. A human can follow
> it too.

---

## How it works

```mermaid
flowchart LR
    S1["1. Detect<br/>mismatches"] --> S2["2/2b. Export,<br/>remux & bake"]
    S2 --> S3["3. Verify<br/>EXIF/GPS"]
    S3 --> S4["4/5. Re-import &<br/>carry albums"]
    S4 --> S6["6. Backup<br/>originals (.zip)"]
    S6 --> S7["7. Quality<br/>check (SSIM)"]
    S7 --> S8["8. Stage<br/>albums"]
    S8 --> U["You: ⌘⌫<br/>(30d undo)"]
    U --> S9["9. Verify<br/>after deletion"]
```

| Step | Script | What it does | Changes your library? |
|---|---|---|---|
| 1 | `01_detect_mismatches.py` | Finds photos whose date/place in Photos differs from what the file says and puts them in album `Mismatched_Metadata` | Adds an album |
| 2 | `02_export_and_bake.py` | Exports those originals to `export_temp/<uuid>/` and writes the date, UTC offset and GPS into each file | No |
| 2b | `02b_remux_unbakeable_videos.py` | Old AVI/MPG/3GP videos can't hold that metadata: rewraps them as `.mov` (re-encodes only when needed) and bakes them | No |
| 3 | `03_verify_export.py` | Reads every exported file back and checks it matches what Photos shows | No |
| 4 | `04_reimport_fixed.py` | Imports the fixed files into album `Mismatched_Metadata_Fixed` | Adds copies |
| 5 | `05_carry_over_library_info.py` | Copies albums, favorites, keywords and captions from each original to its copy | Adds to copies |
| 6 | `06_backup_originals.py` | Backs up every original (plus edits and Live Photo videos) with a JSON sidecar, checks it, and can zip it | No |
| 7 | `07_compare_quality.py` | For copies that aren't byte-for-byte the original (re-encoded video, BMP/GIF→JPEG, edited photos), measures quality: SSIM, frame count, duration, A/V sync | No |
| 8 | `08_stage_deletion.py` | Puts exactly the originals that are safe to delete in `_DELETE_originals`, the doubtful ones in `_REVIEW_quality`, and leftover copies in `_DELETE_discarded_copies`. Verifies no copy you keep is in them | Adds albums (deletes nothing) |
| — | **you, in Photos** | Select all in `_DELETE_originals` and `_DELETE_discarded_copies`, ⌘⌫ | Moves to Recently Deleted |
| 9 | `09_verify_after_deletion.py` | Proves every original is in Recently Deleted, every copy is live and matches it, then removes the empty pipeline albums | Removes empty albums |

No script deletes photos. The only deletion is the one you do by hand in Photos, after Step 8
has verified the selection. Deleted photos stay in **Recently Deleted for 30 days**.

---

## Before you start

- **A Mac with Photos.** Tested on macOS 27 with osxphotos 0.78.3. A macOS update can break
  older osxphotos versions (they fail with "no such table").
- **Free disk space** of about twice the size of the photos involved: once for `export_temp/`
  and once for the backup. Step 1 tells you how many photos are involved.
- **Full Disk Access** for your terminal or IDE (System Settings › Privacy & Security ›
  Full Disk Access). Check with `ls ~/Pictures/Photos\ Library.photoslibrary/database/`.
- **Automation permission** for Photos. macOS asks the first time a script drives Photos.
- **iCloud "Optimize Mac Storage"** is fine. Originals that aren't downloaded are fetched with
  `--force-download` (Step 2) and `--download-missing` (Step 6). It's slower, but complete.
- **Open Photos once and dismiss any "What's New" screen.** After a macOS update that screen
  silently blocks every script call, and the scripts look hung.
- **No backup of your library?** Step 6 makes one of everything this process deletes. Copy it to
  an external drive before the deletion.

## Install

```bash
brew install exiftool ffmpeg          # ffmpeg: Steps 2b and 7
python3 -m venv venv                  # Python 3.10+
./venv/bin/pip install -r requirements.txt
./venv/bin/python -m unittest discover -s tests -t .    # sanity check, touches nothing
```

## Run it

Always run each step's `--dry-run` first where it has one. Read [AGENTS.md](AGENTS.md) for
what each step's output should look like and when to stop.

```bash
./venv/bin/python 01_detect_mismatches.py --dry-run
./venv/bin/python 01_detect_mismatches.py
./venv/bin/python 02_export_and_bake.py --force-download
./venv/bin/python 02b_remux_unbakeable_videos.py        # only if Step 2 listed AVI/MPG/3GP videos
./venv/bin/python 03_verify_export.py
./venv/bin/python 04_reimport_fixed.py
./venv/bin/python 05_carry_over_library_info.py --dry-run
./venv/bin/python 05_carry_over_library_info.py         # until --dry-run reports 0
./venv/bin/python 06_backup_originals.py --dest ~/Pictures/PhotosBackup --zip --zip-include-export export_temp
./venv/bin/python 07_compare_quality.py --backup-dir ~/Pictures/PhotosBackup
./venv/bin/python 08_stage_deletion.py --dry-run --quality-report export_temp/_quality_report.json
./venv/bin/python 08_stage_deletion.py --quality-report export_temp/_quality_report.json
# copy ~/Pictures/PhotosBackup.zip to an external drive, then delete in Photos (see AGENTS.md)
./venv/bin/python 09_verify_after_deletion.py
./venv/bin/python 09_verify_after_deletion.py --delete-empty-albums
```

Keep the backup zip and `export_temp/` at least until Recently Deleted has emptied itself and
you have looked at your photos.

## What is and isn't carried over

| Kept | How |
|---|---|
| Date, time, UTC offset | Written into the file (EXIF for photos; QuickTime `CreateDate` + `Keys:CreationDate` for videos) |
| GPS location | Written into the file |
| Live Photos, RAW+JPEG pairs | Exported and re-imported together |
| Your edits (crop, filter, trim) | The copy is the edited version; the untouched original goes to the backup |
| Albums, favorites, keywords, titles, captions | Copied in Photos by Step 5 (they're library data, not file data) |
| **People / named faces** | **Not by script.** Photos re-recognizes known faces on its own over time; the backup's JSON sidecars list them |
| Hidden photos, Shared Album items | Skipped by Step 1 |

More background on every pitfall this handles is in [docs/LESSONS.md](docs/LESSONS.md).

## Example output (illustrative)

Anonymized example of what Step 1 (`--dry-run`) and the Step 8/9 safety gates look like:

```text
# Step 1 (--dry-run)
Scanning Apple Photos library...
Flagged 1,240 items:
  date mismatch:       812
  location mismatch:   295
  date + location:     133
Skipped (tz_only / same_instant): 418 (not manual edits)

# Step 8 (stage deletion)
_DELETE_originals:        1,196 (lossless or passed quality check)
_REVIEW_quality:             44 (edited/converted - review manually)
_DELETE_discarded_copies:     3 (superseded imports)
Staging verified. Nothing was deleted.

# Step 9 (verify after deletion)
Originals in Recently Deleted: 1,196 / 1,196
Kept copies live:              1,196 / 1,196
Pairing problems:                  0
Metadata differences:              0
Other items in Recently Deleted:  12 (matches pre-deletion count)
```

## Install as an AI Agent Skill

This repo ships a standalone `SKILL.md` package in [skills/bake-photos-metadata/SKILL.md](skills/bake-photos-metadata/SKILL.md) (for Agensi, `npx skills`, Cursor, Codex, and other `SKILL.md`-compatible agents) alongside the repo-local skill in `.claude/skills/bake-photos-metadata/SKILL.md`.

To build a reproducible standalone `.zip` bundle (no duplicated scripts in git):

```bash
python3 build_skill_zip.py
# Produces and verifies: dist/bake-photos-metadata-1.0.0.zip
```

See [docs/AGENSI_LISTING.md](docs/AGENSI_LISTING.md) for ready-to-use marketplace listing copy.

## Tests

```bash
./venv/bin/python -m unittest discover -s tests -t .
```

The tests cover the decision logic: date and location comparison, pairing originals with
copies, what is safe to delete, backup completeness, and quality thresholds. They never touch
your library.

## License

MIT. See [LICENSE](LICENSE). Use at your own risk: keep the backup and Recently Deleted until you have checked your photos.
