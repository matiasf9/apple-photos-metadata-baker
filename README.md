# Apple Photos Metadata Migration Pipeline

A robust, local utility to identify Apple Photos with manually adjusted metadata (dates, times, and locations), physically embed (bake) these adjustments into their EXIF headers, and re-import them for a duplicate-free migration to Google Photos.

---

## ⚡ TL;DR (What it does)

- **The Problem**: Manual date/location edits made in Apple Photos are kept in a local SQLite database and are **not** written to the image files. Exporting/syncing these files directly results in a total loss of your curated metadata.
- **The Solution**: 
  1. **Detect**: Scans your database to isolate photos where the app metadata differs from the source file EXIF (date diff > 60s, or location coordinates changed/added). Tags them in a Photos album named `"Mismatched_Metadata"`.
  2. **Bake**: Exports the tagged files with `.xmp` sidecars and uses `exiftool` in a highly optimized batch mode to bake the metadata back into the image binary headers.
  3. **Re-Import**: Re-imports the fixed images into a `"Mismatched_Metadata_Fixed"` album for verification, enabling you to safely delete the old versions to avoid duplicates.

---

## ⚠️ Before You Start

This tool reads your Photos library database and Step 3's cleanup instructions have you **permanently delete original photos**. Back up your library first (Time Machine, or a manual copy of your `.photoslibrary` file) so a bug or a mistaken step can't cost you real photos.

You'll also need to grant your terminal (or IDE) **Full Disk Access** in `System Settings > Privacy & Security > Full Disk Access` — `osxphotos` reads the Photos library's SQLite database directly and will fail without it. This is separate from the Automation permission prompt Photos.app itself will show you.

If you use iCloud Photos with **"Optimize Mac Storage"** enabled (`System Settings > Apple ID > iCloud > Photos`), some originals may only exist in iCloud, not on disk yet. This tool skips those photos rather than acting on incomplete data, and will tell you how many were skipped. For full coverage, switch to "Download Originals to this Mac" and let iCloud finish syncing before running Step 1, or use `02_export_and_bake.py --force-download` to fetch missing originals on demand (slower).

---

## 🛠️ Installation

This tool requires **Python 3.10+** (to support modern typing syntax used by `osxphotos`) and **ExifTool**.

1. **Install System Dependencies** (using Homebrew):
   ```bash
   brew install exiftool python
   ```

2. **Set up the Virtual Environment & Dependencies**:
   Inside the `fix_apple_photos/` directory:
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

By default, photos whose displayed date/time is identical to the original and only differ in recorded timezone offset are treated as false positives (not a manual edit) and excluded. Pass `--include-timezone-only` to flag those too.

### Step 2: Export & EXIF Baking
Export all photos from `"Mismatched_Metadata"` to the local `export_temp/` directory (including each photo's Live Photo video and RAW pair, if any), generate sidecars, and use `exiftool` to bake the database metadata directly into the image files:
```bash
./venv/bin/python 02_export_and_bake.py
```
If any photos couldn't be exported (not yet downloaded from iCloud, or an export error), they're listed in `export_temp/_NOT_EXPORTED_do_not_delete_from_Mismatched_Metadata.txt` — **do not delete those from the `Mismatched_Metadata` album** in the cleanup step below until you've resolved them (re-run with `--force-download` to fetch missing originals from iCloud, slower but complete).

### Step 3: Re-Import Fixed Photos
Import the baked files back into Photos.app under a new album `"Mismatched_Metadata_Fixed"`:
```bash
./venv/bin/python 03_reimport_fixed.py
```

---

## 🧹 Verification & Cleanup

1. **Verify**: Open Photos.app, go to `"Mismatched_Metadata_Fixed"`, and confirm that the dates and locations look correct, and that the count matches what you expect (check Step 2's output/report for any photos that were skipped or failed).
2. **Delete Old Versions**:
   - Open the `"Mismatched_Metadata"` album in Photos.app.
   - **Only if every photo was successfully fixed** (no skipped/failed entries from Step 2) — select all photos inside this album (`Cmd + A`).
   - Press **Command + Delete (⌘ + ⌫)** to move them to the "Recently Deleted" bin (do *not* press just `Delete`, which only removes them from the album).
   - Empty the "Recently Deleted" folder in Photos if you want to reclaim space immediately.
3. **Clean workspace**: Delete the temporary directory:
   ```bash
   rm -rf export_temp/
   ```
