#!/usr/bin/env python3
import os
import sys
import argparse
from pathlib import Path
import osxphotos
import photoscript
from pipeline_common import REPORT_FILENAME

# Media types osxphotos/Photos can actually export - excludes the Step 2 report (.txt) or
# any other non-media files that might be left behind in export_temp/.
MEDIA_EXTENSIONS = {
    ".jpg", ".jpeg", ".heic", ".heif", ".png", ".tif", ".tiff", ".gif", ".bmp",
    ".mov", ".mp4", ".m4v", ".avi",
    ".cr2", ".cr3", ".nef", ".arw", ".dng", ".orf", ".raf", ".rw2",
}


def _is_media(path):
    return path.is_file() and not path.name.startswith(".") and path.suffix.lower() in MEDIA_EXTENSIONS


def collect_export_groups(export_path):
    """
    Step 2 exports each photo into its own folder (export_temp/<uuid>/), holding the still
    plus its Live Photo video and RAW pair if any. Return one group (list of file paths) per
    folder that contains media, both sorted by name so the order is deterministic.
    """
    groups = []
    for folder in sorted(p for p in Path(export_path).iterdir() if p.is_dir()):
        files = sorted((f for f in folder.iterdir() if _is_media(f)), key=lambda f: f.name.lower())
        if files:
            groups.append([str(f) for f in files])
    return groups


def chunk_groups(groups, chunk_size):
    """
    Batch groups for import so that each batch holds at most chunk_size files, without ever
    splitting a group. Photos only pairs a Live Photo's still and video when they arrive in
    the same import call, so a group larger than chunk_size is still kept whole.
    """
    chunks = []
    current = []
    for group in groups:
        if current and len(current) + len(group) > chunk_size:
            chunks.append(current)
            current = []
        current.extend(group)
    if current:
        chunks.append(current)
    return chunks


def already_imported_keys(photos):
    """
    Identity of assets already in the target album, as (lowercase original filename, original
    file size). Filename alone is not enough: unrelated photos often share a name like
    IMG_0001.JPG, and size makes an accidental match effectively impossible.
    """
    return {
        (p.original_filename.lower(), p.original_filesize)
        for p in photos
        if p.original_filename
    }


def group_already_imported(files, already_imported, size_of=os.path.getsize):
    """
    A folder's files were imported by a previous run if any of them matches an asset in the
    album. Matching on any file (rather than all) is deliberate: Photos folds a Live Photo's
    video and a RAW pair into the still's asset, so only the still shows up with a filename.
    """
    return any((Path(f).name.lower(), size_of(f)) in already_imported for f in files)


def main():
    default_export_dir = Path(__file__).parent / "export_temp"

    parser = argparse.ArgumentParser(description="Import fixed photos back into Apple Photos.")
    parser.add_argument("--album", type=str, default="Mismatched_Metadata_Fixed", help="Name of the Photos album to import into.")
    parser.add_argument("--export-dir", type=str, default=str(default_export_dir), help="Directory containing the fixed photos.")
    args = parser.parse_args()

    export_path = Path(args.export_dir).resolve()
    if not export_path.exists() or not export_path.is_dir():
        print(f"Error: Directory {export_path} does not exist. Run Step 2 first.", file=sys.stderr)
        sys.exit(1)

    report = export_path / REPORT_FILENAME
    if report.exists():
        print(
            f"WARNING: Step 2 reported photos it could NOT bake (see {report.name}). Those are not in "
            "this folder and will not be imported; do not delete them from the source album.",
            file=sys.stderr,
        )

    stray_media = [p.name for p in export_path.iterdir() if _is_media(p)]
    if stray_media:
        print(
            f"WARNING: ignoring {len(stray_media)} media file(s) directly in {export_path} - the current "
            "Step 2 writes one folder per photo, so these are from an older run and were never baked. "
            "Re-run Step 2 and delete them.",
            file=sys.stderr,
        )

    ignored = [str(p.relative_to(export_path)) for p in export_path.rglob("*") if p.is_file() and not _is_media(p) and not p.name.startswith(".")]
    if ignored:
        print(f"Ignoring {len(ignored)} non-media file(s): {', '.join(ignored)}")

    groups = collect_export_groups(export_path)
    if not groups:
        print(f"No photo folders found in {export_path} to import.")
        sys.exit(0)

    # Avoid re-importing (and thus duplicating) photos already reimported by a previous run.
    try:
        photosdb = osxphotos.PhotosDB()
        already_imported = already_imported_keys(photosdb.photos(albums=[args.album]))
    except Exception as e:
        print(f"Warning: could not check for already-imported photos, proceeding without dedup: {e}", file=sys.stderr)
        already_imported = set()

    if already_imported:
        before = len(groups)
        groups = [g for g in groups if not group_already_imported(g, already_imported)]
        skipped_dupe = before - len(groups)
        if skipped_dupe:
            print(f"Skipping {skipped_dupe} photo(s) already present in '{args.album}' from a previous run.")

    if not groups:
        print("Nothing new to import - all photos already present in the target album.")
        sys.exit(0)

    total_files = sum(len(g) for g in groups)
    print(f"Found {len(groups)} fixed photo(s) ({total_files} file(s)) to import.")

    print("Connecting to Photos.app via AppleScript...")
    try:
        photoslib = photoscript.PhotosLibrary()
        photoslib.activate()

        # Check if the album exists, or create it
        album_names = [a.name for a in photoslib.albums()]
        if args.album in album_names:
            album = photoslib.album(args.album)
            print(f"Using existing album '{args.album}'.")
        else:
            album = photoslib.create_album(args.album)
            print(f"Created new album '{args.album}'.")

        print("Importing fixed photos into Photos.app...")
        # Import in chunks to prevent AppleScript timeouts and show progress, without ever
        # separating a Live Photo's still from its video.
        imported = 0
        for chunk in chunk_groups(groups, chunk_size=20):
            photoslib.import_photos(chunk, album=album)
            imported += len(chunk)
            print(f"Imported {imported}/{total_files} files...")

        print(f"\nSuccessfully imported all photos into album '{args.album}'!")

        # Display validation and cleanup instructions
        print("\n" + "="*60)
        print("VERIFICATION & CLEANUP INSTRUCTIONS")
        print("="*60)
        print("1. Open the Apple Photos application.")
        print(f"2. Inspect the '{args.album}' album.")
        print("   Verify that the dates, times, and locations are correctly preserved.")
        print("3. Once you confirm the imported photos look perfect:")
        print("   a. Open the 'Mismatched_Metadata' album in Apple Photos.")
        print("   b. Select all photos inside this album (Cmd+A).")
        print("   c. Press Command + Delete (⌘ + ⌫) to delete them from your Library.")
        print("      (Note: Just pressing 'Delete' only removes them from the album.)")
        print("   d. You can empty the 'Recently Deleted' album in Photos to erase them immediately.")
        print(f"4. Finally, you can delete the temporary export folder: {export_path}")
        print("="*60)

    except Exception as e:
        print(f"Error communicating with Photos.app: {e}", file=sys.stderr)
        sys.exit(1)

if __name__ == "__main__":
    main()
