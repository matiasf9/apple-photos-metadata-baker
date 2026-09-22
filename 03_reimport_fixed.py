#!/usr/bin/env python3
import os
import sys
import time
import argparse
import subprocess
import unicodedata
from pathlib import Path
import osxphotos
import photoscript
from pipeline_common import REPORT_FILENAME

# Step 2 only ever writes media into the per-photo folders, so anything there is importable
# except sidecars/reports. A whitelist of "known" media extensions silently dropped real
# exports (.3gp and .mpg phone videos) on a real library.
NON_MEDIA_EXTENSIONS = {".xmp", ".json", ".txt", ".aae", ".md"}


def _is_media(path):
    return path.is_file() and not path.name.startswith(".") and path.suffix.lower() not in NON_MEDIA_EXTENSIONS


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


def _key(name):
    """Filename comparison key. Photos stores imported filenames in NFD (decomposed accents)
    while the export on disk is NFC, and case can differ; without normalizing, every accented
    filename looked "not yet imported" on a re-run and got imported twice."""
    return unicodedata.normalize("NFC", Path(name).name).lower()


def already_imported_keys(photos):
    """
    Identity of assets already in the target album, as (normalized lowercase original
    filename, original file size). Filename alone is not enough: unrelated photos often share
    a name like IMG_0001.JPG, and size makes an accidental match effectively impossible.
    """
    return {
        (_key(p.original_filename), p.original_filesize)
        for p in photos
        if p.original_filename
    }


def group_already_imported(files, already_imported, size_of=os.path.getsize):
    """
    A folder's files were imported by a previous run if any of them matches an asset in the
    album. Matching on any file (rather than all) is deliberate: Photos folds a Live Photo's
    video and a RAW pair into the still's asset, so only the still shows up with a filename.
    """
    return any((_key(f), size_of(f)) in already_imported for f in files)


def import_verified(groups, import_batch, chunk_size=20, sleep=time.sleep, log=print, retry_pauses=(10, 30, 60, 120),
                    batch_pause=1, restart_photos=None, restart_every=1000):
    """
    Import photo folders and make sure each one actually arrived.

    Photos.app's AppleScript `import` reports what it imported as its return value and
    otherwise fails quietly: a batch it dislikes comes back empty ("Cannot Import N Items -
    Unknown error" in the UI) and photoscript never raises. On a real library, three runs in
    a row Photos began refusing every import once ~1,760 files had been imported into the
    same Photos process, and the same files imported fine right after a relaunch - so a
    rejected batch triggers a Photos restart (restart_photos) before its groups are retried
    one at a time with escalating pauses, and Photos is restarted proactively every
    restart_every files. Batches are paced, every batch is checked against the returned
    filenames, and whatever Photos still refuses is returned instead of being reported as
    success.

    A group counts as imported when any of its files comes back: Photos folds a Live Photo's
    .mov (and a RAW pair) into the still's asset and never lists them separately.

    Args:
        groups: list of file-path lists, one per photo folder
        import_batch: callable(list_of_paths) -> list of filenames Photos reports as imported

    Returns: list of groups that could not be imported.
    """
    def landed(group, returned):
        return any(_key(f) in returned for f in group)

    not_imported = []
    done = 0
    since_restart = 0
    for chunk in chunk_groups(groups, chunk_size):
        if restart_photos and since_restart >= restart_every:
            log(f"    Restarting Photos after {since_restart} files (it starts refusing imports after a while)...")
            restart_photos()
            since_restart = 0
        chunk_groups_ = [g for g in groups if g and g[0] in chunk]
        returned = {_key(n) for n in import_batch(chunk)}
        missing = [g for g in chunk_groups_ if not landed(g, returned)]
        if missing:
            log(f"    Photos rejected {len(missing)}/{len(chunk_groups_)} photo(s) in a batch; "
                f"{'restarting Photos and ' if restart_photos else ''}retrying them one by one with pauses...")
            if restart_photos:
                restart_photos()
                since_restart = 0
        for pause in retry_pauses:
            if not missing:
                break
            sleep(pause)
            still = []
            for group in missing:
                returned = {_key(n) for n in import_batch(group)}
                if not landed(group, returned):
                    still.append(group)
            missing = still
        not_imported += missing
        done += len(chunk)
        since_restart += len(chunk)
        log(f"Imported {done - sum(len(g) for g in not_imported)}/{sum(len(g) for g in groups)} files...")
        if batch_pause:
            sleep(batch_pause)
    return not_imported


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

        def import_batch(paths):
            # skip_duplicate_check=True is essential: every baked file is pixel-identical to
            # the original it replaces, so Photos' content-based duplicate check would either
            # block on a "duplicate item" sheet (hanging the run) or reject the batch.
            # Re-run safety is handled above by the (filename, size) dedupe instead.
            imported = photoslib.import_photos(paths, album=album, skip_duplicate_check=True)
            return [p.filename for p in imported]

        def restart_photos():
            # Photos refuses a scripted quit while one of its "Cannot Import" alerts is open
            # ("User canceled"), so fall back to SIGTERM (what photoscript itself does) if it
            # is still running after a grace period.
            def running():
                return subprocess.run(["pgrep", "-x", "Photos"], capture_output=True).returncode == 0
            try:
                photoslib.quit()
            except Exception:
                pass
            deadline = time.time() + 30
            while running() and time.time() < deadline:
                time.sleep(1)
            if running():
                subprocess.run(["killall", "Photos"], capture_output=True)
                deadline = time.time() + 30
                while running() and time.time() < deadline:
                    time.sleep(1)
            time.sleep(3)
            photoslib.activate()
            time.sleep(8)

        not_imported = import_verified(groups, import_batch, restart_photos=restart_photos)
    except Exception as e:
        print(f"Error communicating with Photos.app: {e}", file=sys.stderr)
        sys.exit(1)

    imported_groups = len(groups) - len(not_imported)
    print(f"\nImported {imported_groups}/{len(groups)} photo(s) into album '{args.album}'.")
    if not_imported:
        print(f"\nERROR: Photos refused to import {len(not_imported)} photo(s) even individually:", file=sys.stderr)
        for group in not_imported:
            print(f"  {Path(group[0]).parent.name}/{', '.join(Path(f).name for f in group)}", file=sys.stderr)
        print("Re-run this step to try again; the ones already imported will be skipped.", file=sys.stderr)
        sys.exit(1)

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

if __name__ == "__main__":
    main()
