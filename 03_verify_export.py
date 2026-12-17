#!/usr/bin/env python3
"""
Verify Step 2 (and 2b) output independently of the code that produced it: for every
export_temp/<uuid>/ folder, read the baked tags back out of the file with exiftool and compare
them to what Photos shows for that photo (date wall-clock, UTC offset, GPS; UTC creation date
and GPS for videos). Run it before Step 4 - if anything here is wrong, the cleanup step would
delete the only correct copy of that metadata.

Exit status is non-zero if any file mismatches or any album photo has no export folder.
"""
import os
import re
import sys
import csv
import json
import argparse
import datetime
import subprocess
import tempfile
from pathlib import Path
import osxphotos
from pipeline_common import REPORT_FILENAME, SOURCE_ALBUM

VIDEO_SUFFIXES = {".mov", ".mp4", ".m4v", ".3gp", ".3g2", ".avi", ".mpg", ".mpeg", ".mts", ".m2ts"}
# RAW companions Step 2 exports next to the JPEG (raw_photo=True). Photos treats the JPEG as
# the primary of a RAW+JPEG pair, so that's the file whose tags are checked.
RAW_SUFFIXES = {".cr2", ".cr3", ".nef", ".arw", ".dng", ".orf", ".raf", ".rw2", ".pef", ".srw", ".x3f"}
NON_MEDIA_SUFFIXES = {".xmp", ".json", ".txt", ".aae", ".md"}
DATE_TOLERANCE_SECONDS = 1
GPS_TOLERANCE_DEGREES = 1e-4
# XMP date tags that would outrank the baked EXIF date when the file is imported (Step 2
# deletes these; a file that still has one imports with the wrong date).
COMPETING_XMP_DATE_TAGS = ["XMP-exif:DateTimeOriginal", "XMP-exif:DateTimeDigitized",
                           "XMP-xmp:CreateDate", "XMP-xmp:ModifyDate", "XMP-photoshop:DateCreated"]
EXIFTOOL_TAGS = ["-DateTimeOriginal", "-OffsetTimeOriginal", "-QuickTime:CreateDate", "-Keys:CreationDate",
                 "-Composite:GPSLatitude", "-Composite:GPSLongitude", "-Keys:GPSCoordinates",
                 *(f"-{tag}" for tag in COMPETING_XMP_DATE_TAGS)]


def parse_exif_datetime(value):
    m = re.match(r"(\d{4}):(\d{2}):(\d{2}) (\d{2}):(\d{2}):(\d{2})", value or "")
    if not m:
        return None
    try:
        return datetime.datetime(*map(int, m.groups()))
    except ValueError:  # e.g. 0000:00:00 00:00:00
        return None


def offset_string(dt):
    total = int(dt.utcoffset().total_seconds())
    sign = "+" if total >= 0 else "-"
    total = abs(total)
    return f"{sign}{total // 3600:02d}:{(total % 3600) // 60:02d}"


def file_gps(tags):
    """(lat, lon) from the file, or (None, None). Videos may only carry Keys:GPSCoordinates."""
    lat, lon = tags.get("GPSLatitude"), tags.get("GPSLongitude")
    if lat is None and tags.get("GPSCoordinates"):
        try:
            lat, lon = (float(v) for v in str(tags["GPSCoordinates"]).split()[:2])
        except ValueError:
            return (None, None)
    return (lat, lon)


def compare(photo, tags):
    """Problems (list of strings) between what Photos shows for `photo` and the file's tags."""
    problems = []
    if photo.ismovie:
        got = parse_exif_datetime(tags.get("QuickTime:CreateDate") or tags.get("CreateDate"))
        want = photo.date.astimezone(datetime.timezone.utc).replace(tzinfo=None)
        if got is None or abs((got - want).total_seconds()) > DATE_TOLERANCE_SECONDS:
            problems.append(f"QuickTime:CreateDate {got} != {want} (UTC)")
        # Photos takes a video's timezone from Keys:CreationDate; without it the import shows
        # the importing Mac's timezone instead of the photo's.
        expected_keys = f"{photo.date.strftime('%Y:%m:%d %H:%M:%S')}{offset_string(photo.date)}"
        if str(tags.get("Keys:CreationDate") or "").strip() != expected_keys:
            problems.append(f"Keys:CreationDate {tags.get('Keys:CreationDate')!r} != {expected_keys!r}")
    else:
        got = parse_exif_datetime(tags.get("DateTimeOriginal"))
        want = photo.date.replace(tzinfo=None)
        if got is None or abs((got - want).total_seconds()) > DATE_TOLERANCE_SECONDS:
            problems.append(f"DateTimeOriginal {got} != {want}")
        if tags.get("OffsetTimeOriginal") != offset_string(photo.date):
            problems.append(f"OffsetTimeOriginal {tags.get('OffsetTimeOriginal')} != {offset_string(photo.date)}")
    competing = [tag for tag in COMPETING_XMP_DATE_TAGS if tags.get(tag)]
    if competing:
        problems.append(f"file still carries XMP date tag(s) that outrank EXIF on import: {', '.join(competing)}")
    lat, lon = file_gps(tags)
    if photo.latitude is not None:
        if lat is None or abs(lat - photo.latitude) > GPS_TOLERANCE_DEGREES or abs(lon - photo.longitude) > GPS_TOLERANCE_DEGREES:
            problems.append(f"GPS ({lat}, {lon}) != ({photo.latitude}, {photo.longitude})")
    elif lat is not None:
        problems.append(f"file has GPS ({lat}, {lon}) but Photos has no location")
    return problems


def main_file(files, is_video):
    """The file carrying the metadata: the video for a video asset, otherwise the still (a
    Live Photo folder also holds a .mov, a RAW+JPEG pair also holds the RAW). None if the
    folder doesn't hold exactly one such file."""
    def suffix(f):
        return Path(f).suffix.lower()
    candidates = [f for f in files if (suffix(f) in VIDEO_SUFFIXES) == is_video]
    if not is_video:
        non_raw = [f for f in candidates if suffix(f) not in RAW_SUFFIXES]
        candidates = non_raw or candidates  # RAW-only original: the RAW is the main file
    return candidates[0] if len(candidates) == 1 else None


# exiftool -G1 reports EXIF tags under their IFD group; the checks below use the bare names.
EXIF_GROUPS = ("ExifIFD", "IFD0", "IFD1", "Composite", "ItemList", "QuickTime")


def normalize_tags(entry):
    """
    Map one exiftool -G1 JSON record to the keys compare() uses.

    Group-qualified keys (Keys:CreationDate, XMP-exif:DateTimeOriginal, QuickTime:CreateDate)
    are kept verbatim so each authority can be checked separately; EXIF/Composite tags are
    also exposed under their bare name. Without -G1, exiftool collapses same-named tags from
    different groups into one key, which made these lookups silently return None.
    """
    tags = {}
    for key, value in entry.items():
        tags[key] = value
        if ":" in key:
            group, _, name = key.partition(":")
            if group in EXIF_GROUPS and name not in tags:
                tags[name] = value
    return tags


def read_tags(paths):
    if not paths:
        return {}
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as f:
        f.write("\n".join(str(p) for p in paths))
        argfile = f.name
    try:
        res = subprocess.run(["exiftool", "-j", "-G1", "-n", "-m", *EXIFTOOL_TAGS, "-@", argfile], capture_output=True, text=True)
    finally:
        os.unlink(argfile)
    return {os.path.abspath(e["SourceFile"]): normalize_tags(e) for e in json.loads(res.stdout or "[]")}


def main():
    default_export_dir = Path(__file__).parent / "export_temp"
    parser = argparse.ArgumentParser(description="Verify baked metadata in the export directory against the Photos database.")
    parser.add_argument("--album", type=str, default=SOURCE_ALBUM, help="Album the export was made from.")
    parser.add_argument("--export-dir", type=str, default=str(default_export_dir), help="Step 2's export directory.")
    parser.add_argument("--csv", type=str, help="Also write a per-file CSV of what was compared.")
    args = parser.parse_args()

    export_path = Path(args.export_dir).resolve()
    if not export_path.is_dir():
        print(f"Error: {export_path} does not exist. Run Step 2 first.", file=sys.stderr)
        sys.exit(1)

    print("Loading Apple Photos database...")
    photos = {p.uuid: p for p in osxphotos.PhotosDB().photos(albums=[args.album])}
    folders = {
        d.name: sorted(str(f) for f in d.iterdir() if f.is_file() and not f.name.startswith(".") and f.suffix.lower() not in NON_MEDIA_SUFFIXES)
        for d in export_path.iterdir() if d.is_dir()
    }
    unknown = set(folders) - set(photos)
    unexported = set(photos) - set(folders)
    print(f"album photos: {len(photos)}   export folders: {len(folders)}   folders not in album: {len(unknown)}   album photos without folder: {len(unexported)}")
    if (export_path / REPORT_FILENAME).exists():
        print(f"Note: Step 2's report is present ({REPORT_FILENAME}) - those photos are expected to have no folder.")

    layout_problems, targets = [], {}
    for uuid, files in folders.items():
        photo = photos.get(uuid)
        if not photo:
            continue
        chosen = main_file(files, photo.ismovie)
        if chosen is None:
            layout_problems.append((uuid, photo.original_filename, f"expected exactly one main file, found {[Path(f).name for f in files]}"))
            continue
        if photo.live_photo and not any(Path(f).suffix.lower() == ".mov" for f in files):
            layout_problems.append((uuid, photo.original_filename, "Live Photo without its .mov"))
        targets[uuid] = chosen

    print(f"Reading tags from {len(targets)} files with exiftool...")
    tags_by_path = read_tags(targets.values())

    rows, mismatches = [], []
    for uuid, path in targets.items():
        photo = photos[uuid]
        tags = tags_by_path.get(os.path.abspath(path), {})
        problems = compare(photo, tags)
        if problems:
            mismatches.append((uuid, photo.original_filename, "; ".join(problems)))
        rows.append([uuid, photo.original_filename, Path(path).name, "video" if photo.ismovie else "photo", photo.date,
                     tags.get("DateTimeOriginal") or tags.get("QuickTime:CreateDate") or tags.get("CreateDate"),
                     tags.get("OffsetTimeOriginal"), photo.latitude, photo.longitude, *file_gps(tags), "; ".join(problems)])

    if args.csv:
        with open(args.csv, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["uuid", "original_filename", "exported_file", "kind", "photos_date", "file_date", "file_offset",
                        "photos_lat", "photos_lon", "file_lat", "file_lon", "problems"])
            w.writerows(rows)
        print(f"Per-file rows written to {args.csv}")

    ok = len(targets) - len(mismatches)
    print(f"\nRESULT: {ok} OK, {len(mismatches)} mismatched, {len(layout_problems)} layout problem(s), {len(unexported)} album photo(s) without an export folder, {len(unknown)} folder(s) not in the album")
    findings = mismatches + layout_problems
    findings += [(u, photos[u].original_filename, "album photo has no export folder") for u in sorted(unexported)]
    findings += [(u, "?", "export folder for a photo that is not in the album") for u in sorted(unknown)]
    for uuid, name, why in findings[:40]:
        print(f"  {name} ({uuid}): {why}")
    if len(findings) > 40:
        print(f"  ... and {len(findings) - 40} more (use --csv for the full list)")
    if mismatches or layout_problems or unexported or unknown:
        sys.exit(1)
    print("Every exported file carries the date/offset/location Photos shows. Safe to run Step 4.")


if __name__ == "__main__":
    main()
