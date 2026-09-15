#!/usr/bin/env python3
import sys
import argparse
from pathlib import Path
import osxphotos
import photoscript

# Media types osxphotos/Photos can actually export - excludes the Step 2 report (.txt) or
# any other non-media files that might be left behind in export_temp/.
MEDIA_EXTENSIONS = {
    ".jpg", ".jpeg", ".heic", ".heif", ".png", ".tif", ".tiff", ".gif", ".bmp",
    ".mov", ".mp4", ".m4v", ".avi",
    ".cr2", ".cr3", ".nef", ".arw", ".dng", ".orf", ".raf", ".rw2",
}

def chunk_import_files(paths, chunk_size):
    """
    Split file paths into import batches of at most chunk_size, keeping files that share a
    stem (a Live Photo's IMG_1234.HEIC + IMG_1234.mov, or a RAW+JPEG pair) in the same batch.
    Photos only pairs a Live Photo's still and video when they arrive in the same import
    call, so splitting them across batches would import an unpaired photo + video.

    A stem group larger than chunk_size is still kept together (it just overflows that batch).
    Output order is deterministic (sorted by name) regardless of input order.
    """
    groups = {}
    for path in sorted(paths, key=lambda p: str(p).lower()):
        groups.setdefault(Path(path).stem.lower(), []).append(path)

    chunks = []
    current = []
    for group in groups.values():
        if current and len(current) + len(group) > chunk_size:
            chunks.append(current)
            current = []
        current.extend(group)
    if current:
        chunks.append(current)
    return chunks

def files_not_yet_imported(paths, already_imported):
    """
    Drop files already present in the target album from a previous run. Matching is by stem
    (case-insensitive) rather than full filename because Photos folds a Live Photo's video
    (and a RAW pair) into the still's asset: only "IMG_1234.HEIC" appears as an
    original_filename, but "IMG_1234.mov" must be treated as imported too or a re-run would
    import it as a stray standalone video.
    """
    imported_stems = {Path(name).stem.lower() for name in already_imported}
    return [p for p in paths if Path(p).stem.lower() not in imported_stems]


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

    report = export_path / "_NOT_EXPORTED_do_not_delete_from_Mismatched_Metadata.txt"
    if report.exists():
        print(
            f"WARNING: Step 2 reported photos it could NOT bake (see {report.name}). Those are not in "
            "this folder and will not be imported; do not delete them from the source album.",
            file=sys.stderr,
        )

    skipped_non_media = [
        p.name for p in export_path.iterdir()
        if p.is_file() and not p.name.startswith(".") and p.suffix.lower() not in MEDIA_EXTENSIONS
    ]
    if skipped_non_media:
        print(f"Ignoring {len(skipped_non_media)} non-media file(s) in {export_path}: {', '.join(skipped_non_media)}")

    import_files = [
        str(p) for p in export_path.iterdir()
        if p.is_file() and not p.name.startswith(".") and p.suffix.lower() in MEDIA_EXTENSIONS
    ]

    if not import_files:
        print(f"No files found in {export_path} to import.")
        sys.exit(0)

    # Avoid re-importing (and thus duplicating) photos already reimported by a previous run.
    try:
        photosdb = osxphotos.PhotosDB()
        already_imported = {p.original_filename for p in photosdb.photos(albums=[args.album])}
    except Exception as e:
        print(f"Warning: could not check for already-imported photos, proceeding without dedup: {e}", file=sys.stderr)
        already_imported = set()

    if already_imported:
        before = len(import_files)
        import_files = files_not_yet_imported(import_files, already_imported)
        skipped_dupe = before - len(import_files)
        if skipped_dupe:
            print(f"Skipping {skipped_dupe} file(s) already present in '{args.album}' from a previous run.")

    if not import_files:
        print("Nothing new to import - all files already present in the target album.")
        sys.exit(0)

    print(f"Found {len(import_files)} fixed photo(s) to import.")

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
        for chunk in chunk_import_files(import_files, chunk_size=20):
            photoslib.import_photos(chunk, album=album)
            imported += len(chunk)
            print(f"Imported {imported}/{len(import_files)} files...")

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
