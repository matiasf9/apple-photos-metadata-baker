# Agensi.io Listing Draft — Apple Photos Metadata Baker

Ready-to-paste copy for submitting the standalone skill package to https://www.agensi.io/dashboard/submit.

## Build the upload ZIP

```bash
python3 build_skill_zip.py
# Output: dist/bake-photos-metadata-1.0.0.zip
```

*(Run after merging `00_preflight.py` if you want the automated preflight script bundled in `scripts/`.)*

## Listing Fields

### Name (max 60 chars)
`Apple Photos Metadata Baker`

### Summary (max 300 chars)
Bake date, time, timezone, and GPS edits from Apple Photos into the actual media files on macOS, carry over albums and favorites, verify backups and quality, and safely stage cleanup without auto-deleting photos.

### What it does (5 bullets)
- Detects photos and videos whose date, time, or GPS location in Apple Photos differs from the underlying file metadata.
- Exports originals (or rendered edits) and bakes corrected EXIF, QuickTime, `Keys:CreationDate`, and GPS tags—remuxing legacy AVI/MPG/3GP videos when needed.
- Independently verifies every baked file with `exiftool` and checks non-lossless conversions for SSIM, frame count, duration, and A/V sync.
- Re-imports corrected copies into Photos and carries over albums, favorites, keywords, titles, and captions while preventing duplicate-check stalls.
- Backs up untouched originals with JSON sidecars and stages cleanup albums so you perform the single manual deletion (`⌘⌫`, 30-day Recently Deleted undo).

### Categories (pick up to 3)
- macOS / Desktop Automation
- Photography / Media Tools
- Developer / CLI Workflows

### Icon Guidance
- Square PNG, **512 × 512 px** (up to 5 MB). Keep it simple and recognizable (e.g., a photo frame combined with a metadata tag or checkmark).

### About this skill (Markdown description)

```markdown
## Problem it solves

When you fix a photo's date, time, or location inside Apple Photos, Photos stores that change only in its internal database—not inside the image or video file. If you export the photo, migrate to Google Photos, or archive raw files, those fixes disappear.

## How it works

This skill gives your AI agent a tested, 8-phase runbook plus standalone Python scripts to safely bake database-only metadata edits directly into the media files:

1. **Preflight & detect** — Checks prerequisites (Full Disk Access, `exiftool`, `ffmpeg`, Photos responsiveness) and places mismatched items into `Mismatched_Metadata`.
2. **Export & bake** — Writes EXIF/QuickTime/GPS tags (including `Keys:CreationDate` for video timezones and removing stale XMP dates that outrank EXIF).
3. **Verify export** — Reads every output file back independently with `exiftool` before re-import.
4. **Re-import & carry over** — Imports baked copies into Photos and copies albums, favorites, keywords, titles, and captions.
5. **Back up originals** — Saves untouched originals, edited renders, Live Photo videos, and JSON sidecars into a verified zip archive.
6. **Quality check & stage** — Measures SSIM, frame count, duration, and A/V sync for non-lossless conversions, then stages `_DELETE_originals`, `_REVIEW_quality`, and `_DELETE_discarded_copies`.
7. **Manual deletion & final check** — You delete staged albums by hand (`⌘⌫`, recoverable in Recently Deleted for 30 days), then Step 9 proves every copy is live and intact.

## Safety guarantees

- **No script deletes photos.** Every deletion is performed manually by you after backup and staging verification.
- **No direct database edits.** Reads via `osxphotos` and writes only through AppleScript/`photoscript`.
- **Reversible by design.** Verified backup zip + 30-day Recently Deleted safety net.

## Requirements (macOS only)

- macOS with Apple Photos (tested on macOS 27 with `osxphotos 0.78.3`)
- Python 3.10+
- Homebrew tools: `brew install exiftool ffmpeg`
- Full Disk Access for your terminal/IDE and Automation permission for Photos.app
- Free disk space equal to roughly 2× the size of the flagged photos

## Known limitations

- **macOS only** (relies on Apple Photos and `osascript`).
- **Named faces / People tags** cannot be assigned by script; Photos re-recognizes known faces over time, and backup JSON sidecars record them.
- **Hidden photos and Shared Album items** are skipped.
- **Edited photos** re-import as the rendered edit; untouched originals are preserved in the backup.

## License

MIT open-source project: https://github.com/matiasf9/apple-photos-metadata-baker
```
