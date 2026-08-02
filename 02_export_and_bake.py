#!/usr/bin/env python3
import os
import sys
import argparse
import subprocess
from pathlib import Path
import osxphotos

def main():
    default_export_dir = Path(__file__).parent / "export_temp"

    parser = argparse.ArgumentParser(description="Export mismatched photos and bake metadata using exiftool.")
    parser.add_argument("--album", type=str, default="Mismatched_Metadata", help="Name of the Photos album to export from.")
    parser.add_argument("--export-dir", type=str, default=str(default_export_dir), help="Directory to export photos to.")
    args = parser.parse_args()

    export_path = Path(args.export_dir).resolve()
    export_path.mkdir(parents=True, exist_ok=True)

    print(f"Loading Apple Photos database to export from album '{args.album}'...")
    try:
        photosdb = osxphotos.PhotosDB()
    except Exception as e:
        print(f"Error loading Photos database: {e}", file=sys.stderr)
        sys.exit(1)

    photos = photosdb.photos(albums=[args.album])
    if not photos:
        print(f"No photos found in album '{args.album}'. Has Step 1 been run?")
        sys.exit(0)

    print(f"Exporting {len(photos)} photos to {export_path}...")
    for idx, photo in enumerate(photos):
        print(f"[{idx+1}/{len(photos)}] Exporting {photo.filename} with XMP sidecar...")
        try:
            # Export the photo and generate the XMP sidecar containing the database metadata
            photo.export(
                dest=str(export_path),
                sidecar=osxphotos.SIDECAR_XMP
            )
        except Exception as e:
            print(f"Error exporting photo {photo.filename}: {e}", file=sys.stderr)

    print("\nAll photos exported. Running exiftool to bake metadata...")
    try:
        # exiftool command to copy tags from the XMP sidecars back into the original image files.
        # --ext xmp: process all files in the directory EXCEPT xmp files themselves
        # -overwrite_original: overwrite the original files instead of creating _original backups
        cmd = [
            "exiftool",
            "-tagsfromfile", "%d%f.xmp",
            "-all:all",
            "-overwrite_original",
            "--ext", "xmp",
            str(export_path)
        ]
        print(f"Running command: {' '.join(cmd)}")
        res = subprocess.run(cmd, capture_output=True, text=True, check=True)
        print("exiftool output:")
        print(res.stdout)
    except subprocess.CalledProcessError as e:
        print(f"Error running exiftool: {e}\nStdout: {e.stdout}\nStderr: {e.stderr}", file=sys.stderr)
        sys.exit(1)
    except FileNotFoundError:
        print("Error: exiftool is not installed or not in PATH.", file=sys.stderr)
        sys.exit(1)

    print("\nCleaning up XMP sidecar files...")
    xmp_count = 0
    for file in export_path.glob("*.xmp"):
        try:
            os.remove(file)
            xmp_count += 1
        except Exception as e:
            print(f"Warning: Failed to remove sidecar file {file}: {e}", file=sys.stderr)

    print(f"Successfully cleaned up {xmp_count} sidecar files.")
    print(f"\nStep 2 complete! Mismatched photos are baked and ready in: {export_path}")

if __name__ == "__main__":
    main()
