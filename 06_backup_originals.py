#!/usr/bin/env python3
"""
Step 6: back up every original in the source album to disk BEFORE anything is deleted.

    <dest>/originals/<uuid>/   the untouched original (+ Photos' edited rendering if the photo was
                               edited, + the Live Photo video), each with an osxphotos .json sidecar
                               holding what Photos knows: dates, place, albums, favorite, keywords,
                               people. <uuid> is the same folder name Step 2 used in export_temp/.

Then it checks every photo independently: the original is there with exactly the size Photos
recorded, plus the sidecar, the edited rendering and the Live Photo video where expected.
Originals osxphotos could not fetch from iCloud are retried through Photos itself.

--zip also writes <dest>.zip (uncompressed, ZIP64, UTF-8 names) with a README, optionally the
baked copies from export_temp/ (--zip-include-export), and tests it. Copy that zip to an external
drive: it's the only copy of the originals once Step 8's album is deleted.
"""
import os
import sys
import json
import zipfile
import argparse
import subprocess
import unicodedata
from pathlib import Path

from pipeline_common import SOURCE_ALBUM, load_photosdb

ZIP_README = """Backup made before deleting the originals of the "{album}" album in Apple Photos.

originals/<UUID>/      The originals exactly as they were in Photos: untouched file, Photos' edited
                       rendering (if edited), Live Photo video. Each file has a .json next to it with
                       what Photos knew: date/time, place, albums, favorite, keywords, people.
baked_copies/<UUID>/   (if included) The same photos with the date/time/place written into the file:
                       these are the copies that stay in Photos.
The <UUID> folder name is the same in both, so they pair up.
"""


def _key(name):
    return unicodedata.normalize("NFC", name).lower()


def backup_problems(photo, files):
    """
    What is missing from one photo's backup folder.

    photo: needs original_filename, original_filesize, hasadjustments, live_photo
    files: {filename: size} of the folder's contents
    """
    by_key = {_key(n): s for n, s in files.items()}
    problems = []
    size = by_key.get(_key(photo.original_filename))
    if size is None:
        problems.append("original missing")
    elif photo.original_filesize and size != photo.original_filesize:
        problems.append(f"original is {size} bytes, Photos recorded {photo.original_filesize}")
    if not any(n.endswith(".json") for n in by_key):
        problems.append("no .json sidecar")
    media = [n for n in by_key if not n.endswith(".json")]
    if photo.hasadjustments and not any("_edited" in n for n in media):
        problems.append("edited rendering missing")
    if photo.live_photo and not any(n.endswith(".mov") for n in media):
        problems.append("Live Photo video missing")
    return problems


def folder_files(folder):
    if not folder.is_dir():
        return {}
    return {f.name: f.stat().st_size for f in folder.iterdir() if f.is_file() and not f.name.startswith(".")}


def check_all(photos, originals_dir):
    return {p.uuid: probs for p in photos if (probs := backup_problems(p, folder_files(originals_dir / p.uuid)))}


def osxphotos_export(originals_dir, album):
    cli = Path(sys.executable).with_name("osxphotos")
    cmd = [str(cli), "export", str(originals_dir), "--album", album, "--directory", "{uuid}",
           "--sidecar", "json", "--download-missing", "--retry", "3", "--update"]
    print("Running: " + " ".join(cmd))
    return subprocess.run(cmd).returncode


def fetch_originals_via_photos(uuids, originals_dir):
    """osxphotos' --download-missing sometimes brings only the edited rendering of an edited
    photo that isn't stored locally. Ask Photos itself for the untouched original."""
    import photoscript
    for u in uuids:
        try:
            photoscript.Photo(u).export(str((originals_dir / u).resolve()), original=True, timeout=300)
        except Exception as e:
            print(f"  {u}: Photos could not export the original: {e}", file=sys.stderr)


def write_zip(dest, zip_path, album, export_dir=None):
    top = dest.name
    count = 0
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_STORED, allowZip64=True) as z:
        z.writestr(f"{top}/README.txt", ZIP_README.format(album=album))
        sources = [(dest / "originals", f"{top}/originals")]
        if export_dir:
            sources.append((Path(export_dir), f"{top}/baked_copies"))
        for root, arc in sources:
            for path in sorted(root.rglob("*")):
                if path.is_file() and not path.name.startswith("."):
                    z.write(path, f"{arc}/{path.relative_to(root).as_posix()}")
                    count += 1
                    if count % 2000 == 0:
                        print(f"  zipped {count} files...")
    print(f"Testing {zip_path} ...")
    with zipfile.ZipFile(zip_path) as z:
        bad = z.testzip()
        listed = sum(1 for i in z.infolist() if not i.is_dir()) - 1  # minus README
    if bad or listed != count:
        raise RuntimeError(f"zip check failed: first bad entry {bad!r}, {listed} entries vs {count} files")
    return count


def main():
    parser = argparse.ArgumentParser(description="Back up the source album's originals (Step 6).")
    parser.add_argument("--dest", required=True, help="Backup folder to create/update, e.g. ~/Pictures/PhotosBackup_2026-01-01")
    parser.add_argument("--album", default=SOURCE_ALBUM)
    parser.add_argument("--zip", action="store_true", help="Also write <dest>.zip and test it.")
    parser.add_argument("--zip-include-export", metavar="EXPORT_DIR",
                        help="Put the baked copies from this export dir in the zip too (e.g. export_temp).")
    parser.add_argument("--verify-only", action="store_true", help="Skip the export, only check the backup.")
    args = parser.parse_args()

    dest = Path(os.path.expanduser(args.dest)).resolve()
    originals = dest / "originals"
    originals.mkdir(parents=True, exist_ok=True)

    if not args.verify_only:
        code = osxphotos_export(originals, args.album)
        if code != 0:
            print(f"osxphotos export exited with {code}; checking what made it anyway.", file=sys.stderr)

    print("Loading Photos database to check the backup...")
    photos = load_photosdb().photos(albums=[args.album])
    problems = check_all(photos, originals)
    missing = [u for u, probs in problems.items() if "original missing" in probs]
    if missing and not args.verify_only:
        print(f"{len(missing)} original(s) missing; asking Photos for them directly...")
        fetch_originals_via_photos(missing, originals)
        problems = check_all(photos, originals)

    print(f"Backup check: {len(photos) - len(problems)}/{len(photos)} photos complete in {originals}")
    if problems:
        print(f"PROBLEMS ({len(problems)}):", file=sys.stderr)
        for u, probs in sorted(problems.items()):
            print(f"  {u}: {'; '.join(probs)}", file=sys.stderr)
        print("Fix these (re-run; if Photos seems stuck, open it and dismiss any sheet such as "
              "'What's New') before deleting anything.", file=sys.stderr)
        sys.exit(1)

    (dest / "README.txt").write_text(ZIP_README.format(album=args.album))
    (dest / "manifest.json").write_text(json.dumps(
        {p.uuid: {"original_filename": p.original_filename, "original_filesize": p.original_filesize}
         for p in photos}, indent=1, ensure_ascii=False))

    if args.zip or args.zip_include_export:
        zip_path = dest.with_suffix(".zip")
        n = write_zip(dest, zip_path, args.album, args.zip_include_export)
        print(f"Wrote and tested {zip_path} ({n} files, {zip_path.stat().st_size / 1e9:.1f} GB).")
        print("Copy it to an external drive before Step 8's deletion.")
    print("Step 6 complete.")


if __name__ == "__main__":
    main()
