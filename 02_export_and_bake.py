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
    parser.add_argument(
        "--force-download",
        action="store_true",
        help=(
            "For photos not yet downloaded from iCloud (e.g. 'Optimize Mac Storage' is on), "
            "ask Photos.app to download the original before exporting instead of skipping it. "
            "Slower (uses AppleScript per photo) and can stall if iCloud is slow/offline."
        ),
    )
    parser.add_argument(
        "--download-timeout",
        type=int,
        default=120,
        help="Timeout in seconds to wait for each iCloud download when --force-download is used.",
    )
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
    skipped_missing = []
    failed_export = []
    for idx, photo in enumerate(photos):
        # If the original hasn't been downloaded from iCloud yet (e.g. "Optimize Mac
        # Storage" evicted it), photo.path is None and a direct filesystem export will
        # just fail. Skip it explicitly (or force a download) rather than losing it silently.
        if photo.ismissing or not photo.path:
            if not args.force_download:
                print(f"[{idx+1}/{len(photos)}] SKIPPING {photo.filename}: not downloaded locally from iCloud (use --force-download to fetch it).", file=sys.stderr)
                skipped_missing.append(photo)
                continue
            print(f"[{idx+1}/{len(photos)}] {photo.filename} not downloaded locally; asking Photos.app to fetch the original from iCloud...")

        print(f"[{idx+1}/{len(photos)}] Exporting {photo.filename} with XMP sidecar...")
        try:
            # Export the photo (plus its Live Photo video and RAW pair, if any) and
            # generate the XMP sidecar containing the database metadata.
            photo.export(
                dest=str(export_path),
                sidecar_xmp=True,
                live_photo=True,
                raw_photo=True,
                use_photos_export=args.force_download,
                timeout=args.download_timeout,
            )
        except Exception as e:
            print(f"Error exporting photo {photo.filename}: {e}", file=sys.stderr)
            failed_export.append(photo)

    if skipped_missing or failed_export:
        print(f"\nWarning: {len(skipped_missing)} photo(s) skipped (not downloaded locally) and {len(failed_export)} photo(s) failed to export.", file=sys.stderr)
        report_path = export_path / "_NOT_EXPORTED_do_not_delete_from_Mismatched_Metadata.txt"
        with open(report_path, "w") as f:
            f.write("These photos from the source album were NOT successfully exported/baked.\n")
            f.write("Do not delete them from the 'Mismatched_Metadata' album until resolved,\n")
            f.write("or you will lose their manually-edited metadata permanently.\n\n")
            f.write("Skipped (not downloaded from iCloud):\n")
            for p in skipped_missing:
                f.write(f"  {p.filename} (UUID: {p.uuid})\n")
            f.write("\nFailed during export:\n")
            for p in failed_export:
                f.write(f"  {p.filename} (UUID: {p.uuid})\n")
        print(f"Details written to: {report_path}", file=sys.stderr)

    print("\nAll photos exported. Running exiftool to bake metadata...")
    exiftool_had_errors = False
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
        # Deliberately not using check=True: exiftool exits non-zero if ANY file in the
        # batch had a problem, even though it bakes files one at a time and most will have
        # already succeeded. Aborting here would skip sidecar cleanup below and leave stray
        # .xmp files in export_temp/ for Step 3 to accidentally re-import.
        res = subprocess.run(cmd, capture_output=True, text=True)
        print("exiftool output:")
        print(res.stdout)
        if res.returncode != 0:
            exiftool_had_errors = True
            print(f"Warning: exiftool exited with code {res.returncode}; some files may not have been updated.", file=sys.stderr)
            if res.stderr:
                print(res.stderr, file=sys.stderr)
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
    if exiftool_had_errors:
        print("Note: exiftool reported errors above — double-check the affected file(s) before trusting the bake.")
    if skipped_missing or failed_export:
        print(f"IMPORTANT: {len(skipped_missing) + len(failed_export)} photo(s) were NOT exported — see the report above. Do not bulk-delete 'Mismatched_Metadata' until those are handled.")

if __name__ == "__main__":
    main()
