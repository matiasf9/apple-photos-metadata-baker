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
   ./venv/bin/pip install osxphotos photoscript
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

### Step 2: Export & EXIF Baking
Export all photos from `"Mismatched_Metadata"` to the local `export_temp/` directory, generate sidecars, and use `exiftool` to bake the database metadata directly into the image files:
```bash
./venv/bin/python 02_export_and_bake.py
```

### Step 3: Re-Import Fixed Photos
Import the baked files back into Photos.app under a new album `"Mismatched_Metadata_Fixed"`:
```bash
./venv/bin/python 03_reimport_fixed.py
```

---

## 🧹 Verification & Cleanup

1. **Verify**: Open Photos.app, go to `"Mismatched_Metadata_Fixed"`, and confirm that the dates and locations look correct.
2. **Delete Old Versions**:
   - Open the `"Mismatched_Metadata"` album in Photos.app.
   - Select all photos inside this album (`Cmd + A`).
   - Press **Command + Delete (⌘ + ⌫)** to move them to the "Recently Deleted" bin (do *not* press just `Delete`, which only removes them from the album).
   - Empty the "Recently Deleted" folder in Photos if you want to reclaim space immediately.
3. **Clean workspace**: Delete the temporary directory:
   ```bash
   rm -rf export_temp/
   ```
