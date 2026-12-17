"""Constants and helpers shared by the pipeline steps (the numbered scripts can't import each other)."""
import re
import sys
import datetime
import shutil
from pathlib import Path

# Album names. The source/fixed names are what Steps 1 and 4 create; the three staging albums
# are created by Step 8 and are the only ones you delete photos from.
SOURCE_ALBUM = "Mismatched_Metadata"          # originals whose edited date/place lives only in the database
FIXED_ALBUM = "Mismatched_Metadata_Fixed"     # re-imported copies with the metadata baked into the file
DELETE_ALBUM = "_DELETE_originals"            # Step 8: originals that are safe to delete
REVIEW_ALBUM = "_REVIEW_quality"              # Step 8: originals whose copy isn't byte-for-byte lossless
DISCARD_ALBUM = "_DELETE_discarded_copies"    # superseded/test imports in the Fixed album
PIPELINE_ALBUMS = {SOURCE_ALBUM, FIXED_ALBUM, DELETE_ALBUM, REVIEW_ALBUM, DISCARD_ALBUM}


def is_pipeline_album(title):
    """Albums this pipeline creates (plus photoscript's temporary ones). Never carried over to
    the copies: copying DELETE_ALBUM membership would stage the keepers for deletion too."""
    return title in PIPELINE_ALBUMS or (title or "").startswith("photoscript_")


# Formats Step 2/2b cannot carry over byte-for-byte: BMP/GIF become JPEG, and MPEG-1 / 3GP
# video is re-encoded to H.264 (QuickTime can't hold MPEG-1, Photos won't import 3GP).
LOSSY_EXTENSIONS = {".3gp", ".3g2", ".mpg", ".mpeg", ".bmp", ".gif"}


def is_lossless_copy(src):
    """True when Step 2/2b put the original bytes in the copy and only rewrote metadata. An
    edited photo's copy is the flattened edit: the unedited original exists only in Photos."""
    if src.hasadjustments:
        return False
    return Path(src.original_filename).suffix.lower() not in LOSSY_EXTENSIONS


# Written by Step 2 at the root of the export directory when some photos could not be baked;
# Step 4 warns if it is present.
REPORT_FILENAME = "_NOT_EXPORTED_do_not_delete_from_Mismatched_Metadata.txt"


def export_destination(export_root, photo):
    """
    Each photo gets its own folder, named by its Photos UUID. Original filenames collide
    constantly in a Photos library (IMG_0001.JPG from several devices, WhatsApp, camera-roll
    rollovers), and a flat folder with overwrite=True would silently replace one photo's
    export with another's - which Step 4 would then never import while the cleanup step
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


def clear_export_folder(folder):
    """
    Remove a photo's export folder. Used before every export so a re-run rebuilds the folder
    from scratch (overwrite=True only replaces same-named files, so e.g. a BMP converted to
    JPEG on a later run would otherwise sit next to the stale BMP), and after a failure so
    export_temp/ only ever holds files whose metadata was actually baked: Step 4 imports
    everything in it and the cleanup step deletes the originals afterwards.
    """
    shutil.rmtree(folder, ignore_errors=True)


# --- Step 2's "not exported" report: written by Step 2, edited by Step 2b, checked by Step 4.
# Human-readable on purpose (the user reads it before deleting anything), so the writer and
# the parser live together here and are round-trip tested.

def format_report(album, skipped, failed):
    """
    Args:
        album: source album name
        skipped: photos not exported because their file isn't downloaded locally
        failed: list of (photo, [problem, ...]) for photos whose export/bake failed
    """
    lines = [
        "These photos from the source album were NOT successfully exported/baked.",
        f"Do not delete them from the '{album}' album until resolved,",
        "or you will lose their manually-edited metadata permanently.",
        "Their export folders were removed so Step 4 won't re-import un-baked files.",
        "",
        "Skipped (not downloaded from iCloud):",
    ]
    lines += [f"  {p.original_filename} (UUID: {p.uuid})" for p in skipped]
    lines += ["", "Failed during export/bake:"]
    for p, problems in failed:
        lines.append(f"  {p.original_filename} (UUID: {p.uuid})")
        lines += [f"      {problem}" for problem in problems]
    return "\n".join(lines) + "\n"


def remove_from_report(text, fixed_uuids):
    """
    Drop the entries for fixed_uuids from a Step 2 report (an entry is an indented
    "name (UUID: ...)" line plus its more-indented problem lines). Returns the new report
    text, or None when no entries are left and the file should be deleted.
    """
    out, skipping, remaining = [], False, 0
    for line in text.splitlines(keepends=True):
        m = re.match(r"^  (\S.*)\(UUID: ([0-9A-Za-z-]+)\)\s*$", line)
        if m:
            skipping = m.group(2) in fixed_uuids
            if not skipping:
                remaining += 1
        elif line.startswith("      "):
            pass  # problem line: belongs to the current entry
        else:
            skipping = False
        if not skipping:
            out.append(line)
    return "".join(out) if remaining else None


# --- Setup shared by the steps that read the library and run exiftool.

def video_creationdate_args(photo):
    """
    exiftool args writing Keys:CreationDate for a video, or [] for anything else.

    Photos reads a video's *timezone* from Keys:CreationDate; QuickTime:CreateDate is UTC and
    carries none. Videos whose original has no Keys atom (iPhone 4 era and older cameras)
    therefore imported showing the Mac's local timezone instead of the photo's, even though
    the instant was right. osxphotos only updates the tag when the file already has one, so
    the pipeline writes it explicitly.
    """
    if not getattr(photo, "ismovie", False) or not photo.date:
        return []
    offset = photo.date.utcoffset() or datetime.timedelta(0)
    total = int(offset.total_seconds())
    sign = "+" if total >= 0 else "-"
    total = abs(total)
    stamp = photo.date.strftime("%Y:%m:%d %H:%M:%S")
    return [f"-Keys:CreationDate={stamp}{sign}{total // 3600:02d}:{(total % 3600) // 60:02d}"]


def require_exiftool():
    from osxphotos.exiftool import get_exiftool_path
    try:
        get_exiftool_path()
    except FileNotFoundError:
        print("Error: exiftool is not installed or not in PATH (brew install exiftool).", file=sys.stderr)
        sys.exit(1)


def load_photosdb():
    import osxphotos
    try:
        return osxphotos.PhotosDB()
    except Exception as e:
        print(f"Error loading Photos database: {e}", file=sys.stderr)
        sys.exit(1)


def add_export_arguments(parser, default_export_dir):
    """The --album / --export-dir / --force-download / --download-timeout options Step 2 and 2b share."""
    parser.add_argument("--album", type=str, default=SOURCE_ALBUM, help="Name of the Photos album to export from.")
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
