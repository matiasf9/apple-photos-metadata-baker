#!/usr/bin/env python3
import sys
import argparse
import subprocess
from pathlib import Path
from osxphotos import ExportOptions, PhotoExporter
from pipeline_common import (REPORT_FILENAME, export_destination, file_to_export, clear_export_folder,
                             format_report, require_exiftool, load_photosdb, add_export_arguments,
                             video_creationdate_args)


# Image formats exiftool can't write date/GPS into; osxphotos converts them to JPEG on export
# (CoreImage, full quality) so the metadata can be baked. Videos have no such path.
CONVERT_TO_JPEG_SUFFIXES = {".bmp", ".gif"}

# Legacy XMP blocks (Picasa/Photoshop era) carry their own date, which Photos and other
# consumers prefer over EXIF on import - on a real library 228 photos came back with the XMP
# date instead of the baked one, one of them 19 years off. exiftool applies these deletions in
# the same pass that writes the correct EXIF, so the file is left with one authoritative date.
STALE_XMP_DATE_TAGS = [
    "-XMP-exif:DateTimeOriginal=",
    "-XMP-exif:DateTimeDigitized=",
    "-XMP-xmp:CreateDate=",
    "-XMP-xmp:ModifyDate=",
    "-XMP-photoshop:DateCreated=",
]


def needs_jpeg_conversion(path):
    return bool(path) and Path(path).suffix.lower() in CONVERT_TO_JPEG_SUFFIXES


def build_export_options(force_download, timeout, edited=False, convert_to_jpeg=False):
    """
    Export the photo's file (plus Live Photo video and RAW pair) and have osxphotos bake the
    database metadata straight into it with exiftool. `edited` selects the edited rendition
    Photos rendered (crops, filters, retouches, trims) instead of the untouched original, so
    a photo the user edited reaches Google Photos with its edits *and* the fixed metadata.

    osxphotos writes the adjusted date/time,
    UTC offset and GPS to the tags consumers actually read (EXIF:DateTimeOriginal,
    EXIF:OffsetTimeOriginal, EXIF:GPSLatitude/Longitude(+Ref), and QuickTime:CreateDate /
    GPSCoordinates for videos), so no sidecar round-trip is needed.

    overwrite=True keeps re-runs idempotent instead of producing "IMG_1234 (1).JPG" duplicates
    that Step 4 would import twice.

    download_missing only fetches originals that aren't on disk (via Photos.app); everything
    else is still a plain filesystem export.

    exiftool -m: ignore *minor* errors (e.g. corrupt MakerNotes in old camera JPEGs) instead
    of refusing to write the date/GPS at all. The -XMP-...= flags delete stale XMP date tags
    in the same pass (see STALE_XMP_DATE_TAGS).
    """
    return ExportOptions(
        exiftool=True,
        exiftool_flags=["-m", *STALE_XMP_DATE_TAGS],
        convert_to_jpeg=convert_to_jpeg,
        edited=edited,
        live_photo=True,
        raw_photo=True,
        overwrite=True,
        download_missing=force_download,
        timeout=timeout,
    )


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


def main():
    default_export_dir = Path(__file__).parent / "export_temp"

    parser = argparse.ArgumentParser(description="Export mismatched photos and bake metadata using exiftool.")
    add_export_arguments(parser, default_export_dir)
    args = parser.parse_args()

    require_exiftool()

    export_path = Path(args.export_dir).resolve()
    export_path.mkdir(parents=True, exist_ok=True)

    print(f"Loading Apple Photos database to export from album '{args.album}'...")
    photosdb = load_photosdb()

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

        # Photos reads a video's timezone from Keys:CreationDate, which osxphotos only updates
        # when the file already has one; write it explicitly so old QuickTime files get it too.
        tz_args = video_creationdate_args(photo)
        if tz_args and results.exported:
            subprocess.run(["exiftool", "-m", "-overwrite_original", *tz_args, *results.exported],
                           capture_output=True, text=True)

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
        report_path.write_text(format_report(args.album, skipped_missing, failed))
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
