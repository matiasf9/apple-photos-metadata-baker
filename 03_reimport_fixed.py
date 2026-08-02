#!/usr/bin/env python3
import os
import sys
import argparse
from pathlib import Path
import photoscript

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

    # Gather file paths (exclude hidden files)
    import_files = [str(p) for p in export_path.iterdir() if p.is_file() and not p.name.startswith(".")]

    if not import_files:
        print(f"No files found in {export_path} to import.")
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
        # Import in chunks to prevent AppleScript timeouts and show progress
        chunk_size = 20
        for idx in range(0, len(import_files), chunk_size):
            chunk = import_files[idx : idx + chunk_size]
            photoslib.import_photos(chunk, album=album)
            print(f"Imported {idx + len(chunk)}/{len(import_files)} photos...")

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
