# Apple Photos Metadata Migration Pipeline

A robust, local utility to identify Apple Photos with manually adjusted metadata (dates, times, and locations), physically embed (bake) these adjustments into their EXIF headers, and re-import them for a duplicate-free migration to Google Photos.

---

## ⚡ TL;DR (What it does)

- **The Problem**: Manual date/location edits made in Apple Photos are kept in a local SQLite database and are **not** written to the image files. Exporting/syncing these files directly results in a total loss of your curated metadata.
- **The Solution**: 
  1. **Detect**: Scans your Photos database and compares the date/location Photos currently shows against the original EXIF values Photos recorded when the file was imported (date diff > 60s, or location coordinates changed/added). Tags them in a Photos album named `"Mismatched_Metadata"`. No files are read, so it works even for photos not downloaded from iCloud.
  2. **Bake**: Exports the tagged originals (plus Live Photo video and RAW pair) and has `osxphotos` drive `exiftool` to write the adjusted date, UTC offset and GPS straight into the tags consumers read (`EXIF:DateTimeOriginal`, `EXIF:OffsetTimeOriginal`, `EXIF:GPS*`, and `QuickTime:CreateDate`/`GPSCoordinates` for videos).
  3. **Re-Import**: Re-imports the fixed files into a `"Mismatched_Metadata_Fixed"` album for verification, enabling you to safely delete the old versions to avoid duplicates.

---

## ⚠️ Before You Start

This tool reads your Photos library database and Step 3's cleanup instructions have you **permanently delete original photos**. Back up your library first (Time Machine, or a manual copy of your `.photoslibrary` file) so a bug or a mistaken step can't cost you real photos.

You'll also need to grant your terminal (or IDE) **Full Disk Access** in `System Settings > Privacy & Security > Full Disk Access` — `osxphotos` reads the Photos library's SQLite database directly and will fail without it. This is separate from the Automation permission prompt Photos.app itself will show you. Quick check: `ls ~/Pictures/Photos\ Library.photoslibrary/database/` should list files, not say "Operation not permitted".

If you use iCloud Photos with **"Optimize Mac Storage"** enabled (`System Settings > Apple ID > iCloud > Photos`), some originals may only exist in iCloud, not on disk yet. Step 1 still scans those (it only needs the database), but Step 2 needs the file: it skips them and lists them in a report rather than acting on incomplete data. For full coverage, switch to "Download Originals to this Mac" and let iCloud finish syncing before running Step 2, or use `02_export_and_bake.py --force-download` to fetch just the missing originals on demand (slower).

Scope notes:
- **Hidden photos are skipped** by Step 1, and so are items from **iCloud Shared Albums** (they aren't your library originals, and Photos refuses to put them in a regular album).
- Photos you edited in Photos (crop, filter, retouch, trim) are exported as their **edited rendition** (filename suffixed `_edited`), so the edit and the fixed metadata both reach Google Photos. Everything else is exported as the untouched original.
- Step 1 compares against the snapshot of the original file's EXIF that Photos keeps in its database (`ZEXTENDEDATTRIBUTES`). The original *date* in that snapshot was only added in macOS Ventura, so for photos imported before that an edited date may not be detectable. If an asset has no snapshot row at all, location changes on it can't be detected either; the scan tells you how many such photos there are. Sanity-check the dry run against an old photo you know you edited, and treat a surprisingly large "location added" count as a sign that those originals simply had no GPS.

---

## 🛠️ Installation

This tool requires **Python 3.10+** (tested on 3.14; `osxphotos` needs modern typing syntax) and **ExifTool** (Step 2 only). **ffmpeg** is needed only for the optional Step 2b.

1. **Install System Dependencies** (using Homebrew; add `python` if you don't already have Python 3.10+, and `ffmpeg` if Step 2 reports AVI/MPG videos):
   ```bash
   brew install exiftool
   ```

2. **Set up the Virtual Environment & Dependencies**:
   Inside this repository's directory:
   ```bash
   python3 -m venv venv
   ./venv/bin/pip install --upgrade pip
   ./venv/bin/pip install -r requirements.txt
   ```

---

## 🚀 How to Use

### Step 1: Mismatch Detection
Scan your Photos library and group all flagged files into a `"Mismatched_Metadata"` album.

- **Dry Run (Preview results without modifying Photos)**:
  ```bash
  ./venv/bin/python 01_detect_mismatches.py --dry-run
  ```
- **Execute Scan and Tag**:
  ```bash
  ./venv/bin/python 01_detect_mismatches.py
  ```
  *(Note: You will need to grant Automation Permissions to your terminal or IDE in **System Settings > Privacy & Security > Automation** when Photos.app opens.)*

  The script re-reads the album after every batch and retries individually, because Photos' AppleScript `add` silently drops a whole batch when it dislikes one item. Re-running is safe: photos already in the album are skipped. It exits non-zero and lists any photo Photos still refused.

By default, two kinds of timezone-only differences are treated as false positives (Photos re-labelling a timezone, not a manual edit) and excluded: photos whose displayed date/time is identical and only the recorded UTC offset differs, and photos whose actual moment is identical but the displayed time differs (typically Photos storing the same instant as +00:00 while the file says e.g. 11:31 −07:00 — baking that would push the artifact into the file). Pass `--include-timezone-only` to flag both anyway. Location changes under ~200 m are treated as precision noise. The scan ends with a per-reason breakdown; use it to sanity-check the run against a few photos you remember editing.

### Step 2: Export & EXIF Baking
Export all photos from `"Mismatched_Metadata"` into the local `export_temp/` directory — one folder per photo, named by its Photos UUID, holding the original file plus its Live Photo video and RAW pair if any — and bake the database date/time/location into each file with `exiftool`:
```bash
./venv/bin/python 02_export_and_bake.py
```
Per-photo folders are what make this safe: Photos libraries are full of unrelated files that share a name (`IMG_0001.JPG` from several devices), and a flat folder would let one overwrite another. Re-running is also safe: each photo's folder is rebuilt from scratch rather than duplicated.

Format notes: BMP and GIF images are converted to JPEG on export (exiftool can't write into them); minor exiftool errors such as corrupt MakerNotes in old camera JPEGs are ignored so the date/GPS still gets written. **AVI and MPG videos cannot carry this metadata at all** — they are reported as failures (and their folders removed); Step 2b handles them, along with `.3gp` clips Photos can't re-import.

If any photo couldn't be exported **or** baked (not yet downloaded from iCloud, an export error, or an `exiftool` error), the script exits non-zero and lists them in `export_temp/_NOT_EXPORTED_do_not_delete_from_Mismatched_Metadata.txt` — **do not delete those from the `Mismatched_Metadata` album** in the cleanup step below until you've resolved them (re-run with `--force-download` to fetch missing originals from iCloud, slower but complete). A photo is only counted as done when its metadata was actually written.

### Step 2b (only if the album has AVI/MPG/3GP videos): Remux & Bake
Old camera/phone videos in AVI or MPEG-1 containers can't hold a creation date or GPS in any form, and Photos refuses to re-import H.263/AMR `.3gp` clips at all (even its own untouched originals). This step remuxes each one into a QuickTime `.mov` — stream copy (no quality loss) when the codecs are QuickTime-compatible (MJPEG, DV, H.264 with PCM/AAC audio), otherwise re-encoded to H.264/AAC — writes the same date/offset/GPS tags Step 2 writes for videos, puts the result in the photo's `export_temp/<uuid>/` folder, and removes the entry from Step 2's report:
```bash
brew install ffmpeg
./venv/bin/python 02b_remux_unbakeable_videos.py
```
Photos will re-import these as `.mov`; the original AVI/MPG/3GP stays in `Mismatched_Metadata` until you do the cleanup step. Anything it still can't handle stays in the report.

### Verify before Step 3
Reads every exported file back with `exiftool` and compares its baked date, UTC offset and GPS (UTC creation date and GPS for videos) to what Photos shows for that photo, independently of the code that wrote them. Exits non-zero on any mismatch, layout problem, or album photo without an export folder:
```bash
./venv/bin/python verify_export.py
```
Do this every time before Step 3 — the cleanup step deletes the only other copy of that metadata.

### Step 3: Re-Import Fixed Photos
Import the baked files back into Photos.app under a new album `"Mismatched_Metadata_Fixed"`:
```bash
./venv/bin/python 03_reimport_fixed.py
```
Files are imported in batches that never separate a Live Photo's still from its video, so Photos pairs them again. Photos' own duplicate check is turned off for these imports — every baked file is pixel-identical to the original it replaces, so that check would either block on a "duplicate item" sheet or reject whole batches with "Unknown error". Re-run safety comes from the script instead: it skips photos already in the album (matched by original filename **and** size, so same-named photos aren't confused), checks what Photos reports back after every batch, retries anything missing one photo at a time, and exits non-zero listing whatever Photos still refused.

### Step 4: Carry over library-only info
Albums, favorites, keywords and real captions live only in the Photos library, not in the file, so the re-imported copies start without them. This copies them from each original to its copy (only adds; re-runnable; `--dry-run` must report 0 afterwards). Named faces can't be set by script.
```bash
./venv/bin/python 04_carry_over_library_info.py
```

### Step 5: Stage the deletion (deletes nothing)
Fills `_DELETE_originals` (originals whose copy is lossless) and `_REVIEW_quality` (originals whose copy was re-encoded, converted from BMP/GIF, or flattened from an edit — keep these unless you decide otherwise), and verifies that neither they nor `_pipeline_test` contain a copy you are keeping. Back up first: `osxphotos export <dir> --album Mismatched_Metadata --directory "{uuid}" --sidecar json --download-missing`.
```bash
./venv/bin/python 05_stage_deletion.py
```
Superseded copies left in the Fixed album by a re-generated file are added to `_pipeline_test`. Once you have compared the `_REVIEW_quality` copies with their originals (SSIM, frame count and timing) and backed up those originals, `--quality-verified` stages every original in `_DELETE_originals`; delete `_REVIEW_quality` first and re-run.

Then delete `_DELETE_originals` and `_pipeline_test` in Photos (⌘A, ⌘⌫). If Photos shows a "What's New" screen after a macOS update, dismiss it first — it silently blocks every AppleScript call.

---

## 🧹 Verification & Cleanup

1. **Verify**: Open Photos.app, go to `"Mismatched_Metadata_Fixed"`, and confirm that the dates and locations look correct, and that the count matches what you expect: it should equal the number of photos in `"Mismatched_Metadata"` minus anything listed in Step 2's report (`export_temp/_NOT_EXPORTED_do_not_delete_from_Mismatched_Metadata.txt`, only present if something failed).
2. **Delete Old Versions**:
   - Open the `"Mismatched_Metadata"` album in Photos.app.
   - **Only if every photo was successfully fixed** (no skipped/failed entries from Step 2) — select all photos inside this album (`Cmd + A`).
   - Press **Command + Delete (⌘ + ⌫)** to move them to the "Recently Deleted" bin (do *not* press just `Delete`, which only removes them from the album).
   - Empty the "Recently Deleted" folder in Photos if you want to reclaim space immediately.
3. **Clean workspace**: Delete the temporary directory:
   ```bash
   rm -rf export_temp/
   ```

---

## 🧪 Tests

The pure decision logic (date/location comparison, export options, remux codec choices, report editing, verification comparisons, Live-Photo-safe batching, re-run dedupe) is unit tested; nothing in the tests touches your library or Photos.app.
```bash
./venv/bin/python -m unittest discover -s tests -t .
```
