#!/usr/bin/env python3
"""
Step 4: copy what lives only in the Photos library (not in the file) from each original in
"Mismatched_Metadata" to its re-imported copy in "Mismatched_Metadata_Fixed", so deleting the
originals loses nothing that can be carried over: album membership, favorite, keywords, and
title/caption when they hold real text.

Named faces can't be set through AppleScript; Photos re-recognizes known people on its own.

Pairs are found the same way Step 3 dedupes: export_temp/<original uuid>/ holds the baked
files, and the copy is the asset in the Fixed album with the same (filename, size).
Assets also in "_pipeline_test" are superseded imports and never count as the copy.

Only adds; never removes anything. Re-running is safe. --dry-run prints the plan only.
"""
import sys
import argparse
import collections
import unicodedata
from pathlib import Path

SOURCE_ALBUM = "Mismatched_Metadata"
FIXED_ALBUM = "Mismatched_Metadata_Fixed"
DISCARD_ALBUM = "_pipeline_test"
# Albums this pipeline creates. Never carried over: copying "_DELETE_originals" membership to
# the copies would stage the keepers for deletion together with the originals.
PIPELINE_ALBUMS = {SOURCE_ALBUM, FIXED_ALBUM, DISCARD_ALBUM, "_DELETE_originals", "_REVIEW_quality"}


def is_pipeline_album(title):
    return title in PIPELINE_ALBUMS or (title or "").startswith("photoscript_")


def _key(name):
    return unicodedata.normalize("NFC", Path(name).name).lower()


def pair_sources_with_copies(export_root, sources, keepers):
    """
    Returns ({source_uuid: keeper_uuid}, [problem, ...]).

    sources: {uuid: photo}; keepers: list of photos (Fixed album minus discards).
    A source pairs only when exactly one keeper matches one of its exported files.
    """
    index = collections.defaultdict(set)
    for k in keepers:
        index[(_key(k.original_filename), k.original_filesize)].add(k.uuid)
    pairs, problems, used = {}, [], collections.Counter()
    for uuid, src in sources.items():
        folder = Path(export_root) / uuid
        if not folder.is_dir():
            problems.append(f"{src.original_filename} ({uuid}): no export folder")
            continue
        matches = set()
        for f in folder.iterdir():
            if f.is_file() and not f.name.startswith("."):
                matches |= index.get((_key(f.name), f.stat().st_size), set())
        if len(matches) != 1:
            problems.append(f"{src.original_filename} ({uuid}): {len(matches)} matching copies")
            continue
        k = matches.pop()
        pairs[uuid] = k
        used[k] += 1
    for k, n in used.items():
        if n > 1:
            problems.append(f"copy {k} matched {n} originals")
    return pairs, problems


def _text(value):
    return (value or "").strip()


def changes_needed(src, copy, src_album_uuids, copy_album_uuids):
    """
    What to apply to `copy` so it carries src's library-only info. Only additive.

    src_album_uuids / copy_album_uuids: album uuids each belongs to (pipeline albums excluded).
    Text fields are copied only when the original has real (non-blank) text that the copy lacks;
    camera boilerplate the copy picked up from EXIF is left alone.
    """
    change = {}
    missing_albums = set(src_album_uuids) - set(copy_album_uuids)
    if missing_albums:
        change["albums"] = sorted(missing_albums)
    if src.favorite and not copy.favorite:
        change["favorite"] = True
    missing_kw = [k for k in (src.keywords or []) if k not in (copy.keywords or [])]
    if missing_kw:
        change["keywords"] = sorted(set(copy.keywords or []) | set(src.keywords or []))
    if _text(src.title) and _text(src.title) != _text(copy.title):
        change["title"] = src.title
    if _text(src.description) and _text(src.description) != _text(copy.description):
        change["description"] = src.description
    return change


def plan(photosdb, export_root):
    sources = {p.uuid: p for p in photosdb.photos(albums=[SOURCE_ALBUM])}
    discards = {p.uuid for p in photosdb.photos(albums=[DISCARD_ALBUM])}
    keepers = [p for p in photosdb.photos(albums=[FIXED_ALBUM]) if p.uuid not in discards]
    pairs, problems = pair_sources_with_copies(export_root, sources, keepers)
    by_uuid = {p.uuid: p for p in keepers}

    def user_albums(p):
        return {a.uuid for a in p.album_info if not is_pipeline_album(a.title)}

    changes = {}
    for s, k in pairs.items():
        c = changes_needed(sources[s], by_uuid[k], user_albums(sources[s]), user_albums(by_uuid[k]))
        if c:
            changes[k] = c
    album_titles = {a.uuid: a.title for a in photosdb.album_info}
    return sources, pairs, problems, changes, album_titles


def summarize(changes):
    c = collections.Counter()
    for ch in changes.values():
        for field in ch:
            c[field] += 1
    return c


def main():
    parser = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    parser.add_argument("--export-dir", default=str(Path(__file__).parent / "export_temp"))
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    from pipeline_common import load_photosdb
    print("Loading Photos database...")
    db = load_photosdb()
    sources, pairs, problems, changes, album_titles = plan(db, args.export_dir)
    print(f"{len(pairs)}/{len(sources)} originals paired with their copy.")
    if problems:
        print(f"ERROR: {len(problems)} pairing problem(s); fix these before deleting anything:", file=sys.stderr)
        for p in problems:
            print("  " + p, file=sys.stderr)
        sys.exit(1)
    s = summarize(changes)
    print(f"Copies needing changes: {len(changes)}  ({dict(s)})")
    if args.dry_run or not changes:
        sys.exit(0)

    import photoscript
    lib = photoscript.PhotosLibrary()
    failures = []

    # Field changes, photo by photo.
    field_changes = {k: ch for k, ch in changes.items() if set(ch) - {"albums"}}
    for i, (k, ch) in enumerate(field_changes.items(), 1):
        try:
            photo = photoscript.Photo(k)
            if ch.get("favorite"):
                photo.favorite = True
            if "keywords" in ch:
                photo.keywords = ch["keywords"]
            if "title" in ch:
                photo.title = ch["title"]
            if "description" in ch:
                photo.description = ch["description"]
        except Exception as e:
            failures.append(f"{k}: {e}")
        if i % 25 == 0 or i == len(field_changes):
            print(f"  fields: {i}/{len(field_changes)}")

    # Album membership, one AppleScript add per album and chunk.
    by_album = collections.defaultdict(list)
    for k, ch in changes.items():
        for a in ch.get("albums", []):
            by_album[a].append(k)
    for n, (album_uuid, uuids) in enumerate(sorted(by_album.items()), 1):
        try:
            album = photoscript.Album(album_uuid)
            for i in range(0, len(uuids), 50):
                album.add([photoscript.Photo(u) for u in uuids[i:i + 50]])
        except Exception as e:
            failures.append(f"album {album_titles.get(album_uuid)}: {e}")
        print(f"  albums: {n}/{len(by_album)} ({album_titles.get(album_uuid)}: +{len(uuids)})")

    if failures:
        print(f"{len(failures)} error(s):", file=sys.stderr)
        for f in failures:
            print("  " + f, file=sys.stderr)
    print("Done. Re-run with --dry-run to verify: it should report 0 copies needing changes.")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
