#!/usr/bin/env python3
import sys
import shutil
import argparse
from pathlib import Path
import osxphotos
from osxphotos import ExportOptions, PhotoExporter
from osxphotos.exiftool import get_exiftool_path
from pipeline_common import REPORT_FILENAME


# Image formats exiftool can't write date/GPS into; osxphotos converts them to JPEG on export
# (CoreImage, full quality) so the metadata can be baked. Videos have no such path.
CONVERT_TO_JPEG_SUFFIXES = {".bmp", ".gif"}


def needs_jpeg_conversion(path):
    return bool(path) and Path(path).suffix.lower() in CONVERT_TO_JPEG_SUFFIXES


def build_export_options(force_download, timeout, edited=False, convert_to_jpeg=False):
    """
    Export the photo's file (plus Live Photo video and RAW pair) and have osxphotos bake the
    database metadata straight into it with exiftool. `edited` selects the edited rendition
    Photos rendered (crops, filters, retouches, trims) instead of the untouched original, so
    a photo the user edited reaches Google Photos with its edits *and* the fixed metadata. osxphotos writes the adjusted date/time,
    UTC offset and GPS to the tags consumers actually read (EXIF:DateTimeOriginal,
    EXIF:OffsetTimeOriginal, EXIF:GPSLatitude/Longitude(+Ref), and QuickTime:CreateDate /
    GPSCoordinates for videos), so no sidecar round-trip is needed.

    overwrite=True keeps re-runs idempotent instead of producing "IMG_1234 (1).JPG" duplicates
    that Step 3 would import twice.

    download_missing only fetches originals that aren't on disk (via Photos.app); everything
    else is still a plain filesystem export.

    exiftool -m: ignore *minor* errors (e.g. corrupt MakerNotes in old camera JPEGs) instead
    of refusing to write the date/GPS at all.
    """
    return ExportOptions(
        exiftool=True,
        exiftool_flags=["-m"],
        convert_to_jpeg=convert_to_jpeg,
        edited=edited,
        live_photo=True,
        raw_photo=True,
        overwrite=True,
        download_missing=force_download,
        timeout=timeout,
    )


def export_destination(export_root, photo):
    """
    Each photo gets its own folder, named by its Photos UUID. Original filenames collide
    constantly in a Photos library (IMG_0001.JPG from several devices, WhatsApp, camera-roll
    rollovers), and a flat folder with overwrite=True would silently replace one photo's
    export with another's - which Step 3 would then never import while the cleanup step
    deletes the original. Per-photo folders keep the original filename intact and keep a Live
    Photo's still + video (and RAW pair) together.
    """
    return export_root / photo.uuid


def file_to_export(photo):
    """
    Which rendition Step 2 exports for this photo and where it lives on disk.

    Returns ("original" | "edited", path-or-None). None means the file isn't downloaded
    locally (iCloud "Optimize Mac Storage", or an edit Photos hasn't rendered locally), so a
    plain filesystem export can't work and the photo must be skipped or force-downloaded.
    """
    if photo.hasadjustments:
        return ("edited", photo.path_edited or None)
    if photo.ismissing:
        return ("original", None)
    return ("original", photo.path or None)


def _format_error_entry(entry):
    """ExportResults error lists hold (filename, message) tuples; be tolerant of plain strings."""
    if isinstance(entry, (tuple, list)) and len(entry) == 2:
        return f"{Path(str(entry[0])).name}: {entry[1]}"
    return str(entry)


def export_problems(results):
    """
    Return a list of human-readable problems from an osxphotos ExportResults that mean the
    photo can NOT be trusted as baked: export errors, exiftool errors, and originals that were
    missing. exiftool warnings are not included (they're informational).
    """
    problems = []
    problems += [f"export error - {_format_error_entry(e)}" for e in results.error]
    problems += [f"exiftool error - {_format_error_entry(e)}" for e in results.exiftool_error]
    problems += [f"original missing (not downloaded from iCloud) - {Path(str(m)).name}" for m in results.missing]
    # osxphotos only warns when exiftool can't write the file's format (.avi, .mpg, ...), but
    # a file whose metadata was never written is not baked.
    problems += [
        f"metadata cannot be written into this file format - {_format_error_entry(w)}"
        for w in results.exiftool_warning
        if "Unsupported file type for exiftool" in str(w)
    ]
    if not results.exported and not problems:
        problems.append("nothing was exported")
    return problems


def clear_export_folder(folder):
    """
    Remove a photo's export folder. Used before every export so a re-run rebuilds the folder
    from scratch (overwrite=True only replaces same-named files, so e.g. a BMP converted to
    JPEG on a later run would otherwise sit next to the stale BMP), and after a failure so
    export_temp/ only ever holds files whose metadata was actually baked: Step 3 imports
    everything in it and the cleanup step deletes the originals afterwards.
    """
    shutil.rmtree(folder, ignore_errors=True)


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
            "Slower (uses AppleScript per missing photo) and can stall if iCloud is slow/offline."
        ),
    )
    parser.add_argument(
        "--download-timeout",
        type=int,
        default=120,
        help="Timeout in seconds to wait for each iCloud download when --force-download is used.",
    )
    args = parser.parse_args()

    try:
        get_exiftool_path()
    except FileNotFoundError:
        print("Error: exiftool is not installed or not in PATH (brew install exiftool).", file=sys.stderr)
        sys.exit(1)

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

    print(f"Exporting {len(photos)} photos to {export_path} and baking metadata with exiftool...")
    skipped_missing = []
    failed = []  # (photo, [problem, ...])
    exported_count = 0
    edited_count = 0
    converted_count = 0
    for idx, photo in enumerate(photos):
        rendition, local_path = file_to_export(photo)
        # If the file hasn't been downloaded from iCloud yet (e.g. "Optimize Mac Storage"
        # evicted it, or Photos hasn't rendered the edit locally), a direct filesystem export
        # will just fail. Skip it explicitly (or force a download) rather than losing it silently.
        if not local_path:
            if not args.force_download:
                print(f"[{idx+1}/{len(photos)}] SKIPPING {photo.original_filename}: {rendition} not downloaded locally from iCloud (use --force-download to fetch it).", file=sys.stderr)
                skipped_missing.append(photo)
                continue
            print(f"[{idx+1}/{len(photos)}] {photo.original_filename}: {rendition} not downloaded locally; asking Photos.app to fetch it from iCloud...")

        if rendition == "edited":
            edited_count += 1
        convert = needs_jpeg_conversion(local_path or photo.original_filename)
        if convert:
            converted_count += 1
        options = build_export_options(
            force_download=args.force_download, timeout=args.download_timeout,
            edited=(rendition == "edited"), convert_to_jpeg=convert,
        )
        print(f"[{idx+1}/{len(photos)}] Exporting + baking {photo.original_filename} ({rendition}{', converted to JPEG' if convert else ''})...")
        dest = export_destination(export_path, photo)
        try:
            clear_export_folder(dest)
            dest.mkdir()
            results = PhotoExporter(photo).export(str(dest), options=options)
        except Exception as e:
            print(f"Error exporting photo {photo.filename}: {e}", file=sys.stderr)
            failed.append((photo, [f"export raised: {e}"]))
            clear_export_folder(dest)
            continue

        for entry in results.exiftool_warning:
            print(f"    exiftool warning - {_format_error_entry(entry)}")

        problems = export_problems(results)
        if problems:
            for problem in problems:
                print(f"    {problem}", file=sys.stderr)
            failed.append((photo, problems))
            clear_export_folder(dest)
            continue

        exported_count += 1

    report_path = export_path / REPORT_FILENAME
    if not (skipped_missing or failed) and report_path.exists():
        # A previous run's report is stale once everything has been baked successfully.
        report_path.unlink()

    if skipped_missing or failed:
        print(f"\nWarning: {len(skipped_missing)} photo(s) skipped (not downloaded locally) and {len(failed)} photo(s) failed to export/bake.", file=sys.stderr)
        with open(report_path, "w") as f:
            f.write("These photos from the source album were NOT successfully exported/baked.\n")
            f.write(f"Do not delete them from the '{args.album}' album until resolved,\n")
            f.write("or you will lose their manually-edited metadata permanently.\n")
            f.write("Their export folders were removed so Step 3 won't re-import un-baked files.\n\n")
            f.write("Skipped (not downloaded from iCloud):\n")
            for p in skipped_missing:
                f.write(f"  {p.filename} (UUID: {p.uuid})\n")
            f.write("\nFailed during export/bake:\n")
            for p, problems in failed:
                f.write(f"  {p.filename} (UUID: {p.uuid})\n")
                for problem in problems:
                    f.write(f"      {problem}\n")
        print(f"Details written to: {report_path}", file=sys.stderr)

    print(f"\n{exported_count}/{len(photos)} photo(s) exported and baked into per-photo folders under: {export_path}")
    if edited_count:
        print(f"{edited_count} of them had edits in Photos and were exported as their edited rendition (filename suffixed _edited).")
    if converted_count:
        print(f"{converted_count} BMP/GIF image(s) were converted to JPEG so the metadata could be written into them.")
    if skipped_missing or failed:
        print(
            f"IMPORTANT: {len(skipped_missing) + len(failed)} photo(s) were NOT baked - see the report above. "
            f"Do not bulk-delete '{args.album}' until those are handled.",
            file=sys.stderr,
        )
        sys.exit(1)

    print("Step 2 complete!")

if __name__ == "__main__":
    main()
