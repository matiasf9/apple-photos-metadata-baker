"""Constants and helpers shared by the pipeline steps (the numbered scripts can't import each other)."""
import shutil
from pathlib import Path

# Written by Step 2 at the root of the export directory when some photos could not be baked;
# Step 3 warns if it is present.
REPORT_FILENAME = "_NOT_EXPORTED_do_not_delete_from_Mismatched_Metadata.txt"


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


def clear_export_folder(folder):
    """
    Remove a photo's export folder. Used before every export so a re-run rebuilds the folder
    from scratch (overwrite=True only replaces same-named files, so e.g. a BMP converted to
    JPEG on a later run would otherwise sit next to the stale BMP), and after a failure so
    export_temp/ only ever holds files whose metadata was actually baked: Step 3 imports
    everything in it and the cleanup step deletes the originals afterwards.
    """
    shutil.rmtree(folder, ignore_errors=True)
