#!/usr/bin/env python3
"""
Step 9: after you deleted the staging albums' photos in Photos (Step 8), prove nothing else
was lost, then optionally remove the pipeline's now-empty albums.

Checks, reading the Photos database (Recently Deleted included):
  - every original from the source album is in Recently Deleted, none is still live
  - every photo in the discard album is in Recently Deleted
  - every kept copy is live (none was deleted by mistake)
  - every original still pairs with exactly one kept copy, and the copy shows the same
    date/time and UTC offset, the same location, and carries the original's albums,
    favorite and keywords
  - how many other items are in Recently Deleted (compare with what you noted before Step 8)

--delete-empty-albums then deletes the pipeline albums that hold no live photo (the source,
delete, review and discard albums, and photoscript's temporary "photoscript_*" albums).
Deleting an album never deletes photos. The Fixed album is kept: it lists what was corrected.
--rename-fixed-album NAME gives it a friendlier name.

Until Recently Deleted is emptied (Photos does it after 30 days), everything is recoverable.
"""
import sys
import argparse
import collections
import importlib.util
from pathlib import Path

from pipeline_common import SOURCE_ALBUM, FIXED_ALBUM, DISCARD_ALBUM, is_pipeline_album, load_photosdb

DATE_TOLERANCE_SECONDS = 0.01
GPS_TOLERANCE_DEGREES = 1e-4


def copy_differences(src, copy):
    """Fields where the kept copy lost what the original had. Pure; used by the tests."""
    bad = []
    if abs((src.date - copy.date).total_seconds()) > DATE_TOLERANCE_SECONDS or \
            src.date.utcoffset() != copy.date.utcoffset():
        bad.append("date/time zone")
    (slat, slon), (klat, klon) = src.location, copy.location
    if (slat is None) != (klat is None) or (slat is not None and (
            abs(slat - klat) > GPS_TOLERANCE_DEGREES or abs(slon - klon) > GPS_TOLERANCE_DEGREES)):
        bad.append("location")
    if {a for a in src.albums if not is_pipeline_album(a)} - set(copy.albums):
        bad.append("albums")
    if src.favorite and not copy.favorite:
        bad.append("favorite")
    if set(src.keywords or []) - set(copy.keywords or []):
        bad.append("keywords")
    return bad


def check(sources, discards, keepers, trashed, pairs, by_uuid):
    """Returns a list of problems (empty = all good)."""
    problems = []
    live_originals = sources - trashed
    if live_originals:
        problems.append(f"{len(live_originals)} original(s) are still in the library (not deleted)")
    if discards - trashed:
        problems.append(f"{len(discards - trashed)} discarded copy(ies) are still in the library")
    if keepers & trashed:
        problems.append(f"{len(keepers & trashed)} KEPT copy(ies) are in Recently Deleted - restore them!")
    unpaired = sources - set(pairs)
    if unpaired:
        problems.append(f"{len(unpaired)} original(s) no longer pair with a kept copy")
    diffs = collections.Counter()
    for s, k in pairs.items():
        for field in copy_differences(by_uuid[s], by_uuid[k]):
            diffs[field] += 1
    if diffs:
        problems.append(f"copies differ from their originals: {dict(diffs)}")
    return problems


def main():
    parser = argparse.ArgumentParser(description="Verify the deletion and clean up empty pipeline albums (Step 9).")
    parser.add_argument("--export-dir", default=str(Path(__file__).parent / "export_temp"))
    parser.add_argument("--delete-empty-albums", action="store_true")
    parser.add_argument("--rename-fixed-album", metavar="NAME")
    parser.add_argument("--fixed-album", default=FIXED_ALBUM, help="If you already renamed it.")
    parser.add_argument("--discard-album", default=DISCARD_ALBUM)
    args = parser.parse_args()

    spec = importlib.util.spec_from_file_location("step5", Path(__file__).parent / "05_carry_over_library_info.py")
    step5 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(step5)

    print("Loading Photos database (including Recently Deleted)...")
    db = load_photosdb()
    live, trash = db.photos(), db.photos(intrash=True)
    by_uuid = {p.uuid: p for p in live + trash}
    trashed = {p.uuid for p in trash}

    def album(name):
        # Membership is still recorded for photos in Recently Deleted and for albums you
        # already deleted, so this works after the cleanup too.
        return {p.uuid for p in db.photos(albums=[name]) + db.photos(albums=[name], intrash=True)}

    sources, discards = album(SOURCE_ALBUM), album(args.discard_album)
    keepers = album(args.fixed_album) - discards
    if not sources:
        print(f"ERROR: no photos found in '{SOURCE_ALBUM}' (live or deleted).", file=sys.stderr)
        sys.exit(1)
    pairs, pair_problems = step5.pair_sources_with_copies(
        args.export_dir, {u: by_uuid[u] for u in sources}, [by_uuid[u] for u in keepers])

    print(f"Library: {len(live)} items, Recently Deleted: {len(trash)}")
    print(f"Originals: {len(sources)} ({len(sources & trashed)} in Recently Deleted)")
    print(f"Discarded copies: {len(discards)} ({len(discards & trashed)} in Recently Deleted)")
    print(f"Kept copies: {len(keepers)} ({len(keepers - trashed)} in the library)")
    print(f"Other items in Recently Deleted: {len(trashed - sources - discards)} "
          "(should match what was there before Step 8)")
    problems = pair_problems + check(sources, discards, keepers, trashed, pairs, by_uuid)
    if problems:
        print("PROBLEMS - do not empty Recently Deleted:", file=sys.stderr)
        for p in problems:
            print("  " + p, file=sys.stderr)
        sys.exit(1)
    print(f"All {len(pairs)} originals have a kept copy with the same date, time zone, location, "
          "albums, favorite and keywords.")

    if args.delete_empty_albums or args.rename_fixed_album:
        import photoscript
        lib = photoscript.PhotosLibrary()
        if args.delete_empty_albums:
            for a in db.album_info:  # live albums only
                if a.title in (FIXED_ALBUM, args.fixed_album) or not is_pipeline_album(a.title):
                    continue
                if any(not p.intrash for p in a.photos):
                    print(f"  kept '{a.title}': it still holds photos")
                    continue
                target = photoscript.Album(a.uuid)
                if len(target) == 0:
                    lib.delete_album(target)
                    print(f"  deleted empty album '{a.title}'")
        if args.rename_fixed_album:
            fixed = lib.album(args.fixed_album)
            if fixed:
                fixed.name = args.rename_fixed_album
                print(f"  renamed '{args.fixed_album}' to '{args.rename_fixed_album}' ({len(fixed)} photos)")
    print("Step 9 complete. Keep the backup zip; don't empty Recently Deleted early.")


if __name__ == "__main__":
    main()
