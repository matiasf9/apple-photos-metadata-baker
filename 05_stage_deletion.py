#!/usr/bin/env python3
"""
Step 5: stage the cleanup without deleting anything. Fills two albums for you to review and
delete by hand in Photos (⌘A, ⌘⌫ → Recently Deleted, recoverable for 30 days):

  _DELETE_originals  originals whose re-imported copy is lossless (same file, metadata baked)
  _REVIEW_quality    originals whose copy is NOT lossless (re-encoded 3GP/MPG video, BMP/GIF
                      converted to JPEG, or an edited photo exported flattened) - keep these
                      unless you decide otherwise

Superseded copies and test imports are already in "_pipeline_test"; this step checks that
album holds no keeper and no original, so it can be deleted whole.

Refuses to stage anything unless Step 4 left nothing to carry over and every original pairs
with exactly one copy. Re-running is safe (adds are verified and idempotent).
"""
import sys
import argparse
from pathlib import Path

DELETE_ALBUM = "_DELETE_originals"
REVIEW_ALBUM = "_REVIEW_quality"
LOSSY_EXTENSIONS = {".3gp", ".mpg", ".mpeg", ".bmp", ".gif"}


def is_lossless_copy(src):
    """True when Step 2/2b put the original bytes in the copy and only rewrote metadata."""
    if src.hasadjustments:
        return False  # the copy is the flattened edit; the unedited original exists only here
    return Path(src.original_filename).suffix.lower() not in LOSSY_EXTENSIONS


def split_sources(sources, quality_verified=False):
    """quality_verified: the non-lossless copies were checked against their originals and accepted."""
    delete, review = [], []
    for p in sources:
        (delete if quality_verified or is_lossless_copy(p) else review).append(p.uuid)
    return sorted(delete), sorted(review)


def stale_copies(fixed_uuids, keeper_uuids, discard_uuids):
    """Copies in the Fixed album that are neither a current keeper nor already discarded:
    earlier imports a re-generated file has since replaced."""
    return sorted(set(fixed_uuids) - set(keeper_uuids) - set(discard_uuids))


def check_staging(delete, review, discards, sources, keepers, pairs):
    """Every invariant that must hold before you delete anything. Returns a list of problems."""
    problems = []
    delete, review, discards = set(delete), set(review), set(discards)
    sources, keepers = set(sources), set(keepers)
    if delete & keepers or review & keepers:
        problems.append("a re-imported copy is staged as an original")
    if discards & keepers:
        problems.append(f"{len(discards & keepers)} keeper(s) are in the discard album")
    if discards & sources:
        problems.append(f"{len(discards & sources)} original(s) are in the discard album")
    if delete & review:
        problems.append("a photo is in both the delete and the review album")
    if (delete | review) != sources:
        problems.append("delete + review albums do not cover exactly the source album")
    unpaired = [u for u in delete if u not in pairs]
    if unpaired:
        problems.append(f"{len(unpaired)} original(s) staged for deletion have no copy")
    return problems


def main():
    parser = argparse.ArgumentParser(description="Stage originals for deletion (nothing is deleted).")
    parser.add_argument("--export-dir", default=str(Path(__file__).parent / "export_temp"))
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--quality-verified", action="store_true",
                        help="Stage the non-lossless originals for deletion too (only after comparing their copies).")
    args = parser.parse_args()

    import importlib.util
    spec = importlib.util.spec_from_file_location("step4", Path(__file__).parent / "04_carry_over_library_info.py")
    step4 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(step4)
    from pipeline_common import load_photosdb

    def state():
        db = load_photosdb()
        sources, pairs, problems, changes, _ = step4.plan(db, args.export_dir)
        discards = {p.uuid for p in db.photos(albums=[step4.DISCARD_ALBUM])}
        fixed = {p.uuid for p in db.photos(albums=[step4.FIXED_ALBUM])}
        # album_info lists only live albums; photos(albums=...) also matches albums you deleted.
        staged = {name: {p.uuid for a in db.album_info if a.title == name for p in a.photos}
                  for name in (DELETE_ALBUM, REVIEW_ALBUM)}
        return sources, pairs, problems, changes, discards, fixed, staged

    print("Loading Photos database...")
    sources, pairs, problems, changes, discards, fixed, staged = state()
    if problems or changes:
        print(f"ERROR: run Step 4 first ({len(problems)} pairing problem(s), {len(changes)} copies still missing info).",
              file=sys.stderr)
        sys.exit(1)
    delete, review = split_sources(sources.values(), args.quality_verified)
    stale = stale_copies(fixed, pairs.values(), discards)
    problems = check_staging(delete, review, discards | set(stale), sources, pairs.values(), pairs)
    for name, want in ((DELETE_ALBUM, delete), (REVIEW_ALBUM, review)):
        extra = staged[name] - set(want)
        if extra:
            problems.append(f"{name} holds {len(extra)} photo(s) it should not (delete the album and re-run)")
    print(f"To delete: {len(delete)}  To review: {len(review)}  Discards in {step4.DISCARD_ALBUM}: "
          f"{len(discards)} + {len(stale)} superseded copies to add")
    if problems:
        print("ERROR: " + "; ".join(problems), file=sys.stderr)
        sys.exit(1)
    if args.dry_run:
        sys.exit(0)

    import photoscript
    lib = photoscript.PhotosLibrary()
    staged[step4.DISCARD_ALBUM] = discards
    for name, uuids in ((DELETE_ALBUM, delete), (REVIEW_ALBUM, review), (step4.DISCARD_ALBUM, stale)):
        if not uuids:
            continue
        album = lib.album(name) or lib.create_album(name)
        todo = [u for u in uuids if u not in staged[name]]
        for i in range(0, len(todo), 50):
            album.add([photoscript.Photo(u) for u in todo[i:i + 50]])
            print(f"  {name}: {min(i + 50, len(todo))}/{len(todo)}")

    print("Re-reading the library to verify...")
    sources, pairs, _, _, discards, fixed, staged = state()
    bad = []
    if staged[DELETE_ALBUM] != set(delete):
        bad.append(f"{DELETE_ALBUM} has {len(staged[DELETE_ALBUM])} photos, expected {len(delete)}")
    if staged[REVIEW_ALBUM] != set(review):
        bad.append(f"{REVIEW_ALBUM} has {len(staged[REVIEW_ALBUM])} photos, expected {len(review)}")
    if stale_copies(fixed, pairs.values(), discards):
        bad.append("some superseded copies are not in the discard album")
    bad += check_staging(staged[DELETE_ALBUM], staged[REVIEW_ALBUM], discards, sources, pairs.values(), pairs)
    if bad:
        print("ERROR: " + "; ".join(bad), file=sys.stderr)
        sys.exit(1)
    print("Staging verified. Nothing was deleted.")


if __name__ == "__main__":
    main()
