#!/usr/bin/env python3
"""
Step 2b (only needed if Step 2 reported "metadata cannot be written into this file format").

Some video containers - AVI and MPEG-1/2 program streams from 2000s cameras and phones -
can't carry a creation date or GPS in any form exiftool can write, so Step 2 has to give up
on them. This step remuxes each such video into a QuickTime .mov (stream copy when the
codecs allow it, otherwise re-encoded to H.264/AAC), writes the same date/UTC-offset/GPS tags
Step 2 writes for videos via osxphotos' ExifWriter, and drops the result into the photo's
export_temp/<uuid>/ folder so Step 3 imports it like any other baked file.
"""
import re
import sys
import json
import shutil
import argparse
import subprocess
import tempfile
from pathlib import Path
import osxphotos
from osxphotos import ExportOptions, PhotoExporter
from osxphotos.exiftool import exiftool_can_write, get_exiftool_path
from osxphotos.exifwriter import ExifWriter, ExifOptions
from pipeline_common import REPORT_FILENAME, export_destination, file_to_export, clear_export_folder

# Codecs a QuickTime container can hold as-is and that Photos / Google Photos play back.
# Anything else (MPEG-1, MPEG-4 part 2 / DivX, MP2 audio, ...) is re-encoded.
MOV_SAFE_VIDEO = {"mjpeg", "dvvideo", "h264", "hevc", "prores"}
MOV_SAFE_AUDIO = {"aac", "alac", "pcm_s16le", "pcm_s16be", "pcm_s24le", "pcm_s24be", "pcm_u8", "pcm_s8"}


def needs_remux(photo):
    """A video whose exported file (original or rendered edit) exiftool can't write into."""
    if not photo.ismovie:
        return False
    _, local_path = file_to_export(photo)
    suffix = Path(local_path or photo.original_filename).suffix
    return not exiftool_can_write(suffix)


def ffmpeg_args(video_codec, audio_codec):
    """Codec arguments for ffmpeg: copy what QuickTime can hold, re-encode the rest."""
    if video_codec in MOV_SAFE_VIDEO:
        args = ["-c:v", "copy"]
    else:
        # crf 18 is visually lossless for these low-resolution sources; even dimensions are
        # required by yuv420p, which is what every player expects.
        args = ["-c:v", "libx264", "-crf", "18", "-preset", "medium", "-pix_fmt", "yuv420p",
                "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2"]
    if audio_codec is None:
        args += ["-an"]
    elif audio_codec in MOV_SAFE_AUDIO:
        args += ["-c:a", "copy"]
    else:
        args += ["-c:a", "aac", "-b:a", "192k"]
    return args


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


def probe_codecs(path):
    """(video_codec, audio_codec or None) via ffprobe."""
    res = subprocess.run(
        ["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(path)],
        capture_output=True, text=True, check=True,
    )
    streams = json.loads(res.stdout).get("streams", [])
    video = next((s["codec_name"] for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s["codec_name"] for s in streams if s.get("codec_type") == "audio"), None)
    if video is None:
        raise RuntimeError("no video stream found")
    return video, audio


def remux_to_mov(src, dst, args):
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-i", str(src), *args, "-movflags", "+faststart", str(dst)],
        capture_output=True, text=True, check=True,
    )


def export_original(photo, tmpdir, force_download, timeout):
    """Export the untouched source video (no exiftool) so ffmpeg can read it."""
    options = ExportOptions(edited=False, overwrite=True, download_missing=force_download, timeout=timeout)
    results = PhotoExporter(photo).export(str(tmpdir), options=options)
    if results.error or results.missing or not results.exported:
        raise RuntimeError(f"export failed: {results.error or results.missing or 'nothing exported'}")
    return Path(results.exported[0])


def main():
    default_export_dir = Path(__file__).parent / "export_temp"
    parser = argparse.ArgumentParser(description="Remux AVI/MPG videos to .mov and bake their metadata (Step 2b).")
    parser.add_argument("--album", type=str, default="Mismatched_Metadata", help="Name of the Photos album to read from.")
    parser.add_argument("--export-dir", type=str, default=str(default_export_dir), help="Step 2's export directory.")
    parser.add_argument("--force-download", action="store_true", help="Ask Photos.app to download originals that aren't on disk.")
    parser.add_argument("--download-timeout", type=int, default=120, help="Seconds to wait for each iCloud download.")
    args = parser.parse_args()

    for tool in ("ffmpeg", "ffprobe"):
        if not shutil.which(tool):
            print(f"Error: {tool} is not installed or not in PATH (brew install ffmpeg).", file=sys.stderr)
            sys.exit(1)
    try:
        get_exiftool_path()
    except FileNotFoundError:
        print("Error: exiftool is not installed or not in PATH (brew install exiftool).", file=sys.stderr)
        sys.exit(1)

    export_path = Path(args.export_dir).resolve()
    if not export_path.is_dir():
        print(f"Error: {export_path} does not exist. Run Step 2 first.", file=sys.stderr)
        sys.exit(1)

    print(f"Loading Apple Photos database to find videos in album '{args.album}' that Step 2 could not bake...")
    try:
        photosdb = osxphotos.PhotosDB()
    except Exception as e:
        print(f"Error loading Photos database: {e}", file=sys.stderr)
        sys.exit(1)

    videos = [p for p in photosdb.photos(albums=[args.album]) if needs_remux(p)]
    if not videos:
        print("No AVI/MPG videos to remux. Nothing to do!")
        return

    print(f"Remuxing {len(videos)} video(s) to .mov and baking metadata...")
    fixed, failed, copied, reencoded = [], [], 0, 0
    for idx, photo in enumerate(videos):
        rendition, local_path = file_to_export(photo)
        if not local_path and not args.force_download:
            print(f"[{idx+1}/{len(videos)}] SKIPPING {photo.original_filename}: not downloaded locally from iCloud (use --force-download).", file=sys.stderr)
            failed.append((photo, "not downloaded locally"))
            continue

        dest = export_destination(export_path, photo)
        target = dest / f"{Path(photo.original_filename).stem}.mov"
        try:
            with tempfile.TemporaryDirectory(prefix="remux_") as tmp:
                src = export_original(photo, tmp, args.force_download, args.download_timeout)
                video_codec, audio_codec = probe_codecs(src)
                codec_args = ffmpeg_args(video_codec, audio_codec)
                how = "stream copy" if codec_args[1] == "copy" else "re-encode to H.264"
                print(f"[{idx+1}/{len(videos)}] {photo.original_filename}: {video_codec}/{audio_codec or 'no audio'} -> {how}")
                clear_export_folder(dest)
                dest.mkdir()
                remux_to_mov(src, target, codec_args)
            warnings, errors = ExifWriter(photo).write_exif_data(target, ExifOptions(exiftool_flags=["-m"]))
            if errors:
                raise RuntimeError(f"exiftool: {errors}")
            if warnings:
                print(f"    exiftool warning - {warnings}")
            check = subprocess.run(["exiftool", "-m", "-s3", "-QuickTime:CreateDate", str(target)], capture_output=True, text=True)
            if not check.stdout.strip():
                raise RuntimeError("QuickTime:CreateDate not present after write")
        except Exception as e:
            print(f"    FAILED: {e}", file=sys.stderr)
            clear_export_folder(dest)
            failed.append((photo, str(e)))
            continue
        fixed.append(photo)
        if codec_args[1] == "copy":
            copied += 1
        else:
            reencoded += 1

    report_path = export_path / REPORT_FILENAME
    if fixed and report_path.exists():
        remaining = remove_from_report(report_path.read_text(), {p.uuid for p in fixed})
        if remaining is None:
            report_path.unlink()
            print(f"\nStep 2's report is now empty and was removed.")
        else:
            report_path.write_text(remaining)
            print(f"\nStep 2's report updated: {len(fixed)} entr(y/ies) resolved.")

    print(f"\n{len(fixed)}/{len(videos)} video(s) remuxed to .mov and baked ({copied} stream-copied, {reencoded} re-encoded) into per-photo folders under: {export_path}")
    if failed:
        print(f"IMPORTANT: {len(failed)} video(s) could NOT be handled and remain listed in the report:", file=sys.stderr)
        for p, why in failed:
            print(f"  {p.original_filename} (UUID: {p.uuid}): {why}", file=sys.stderr)
        sys.exit(1)
    print("Step 2b complete!")


if __name__ == "__main__":
    main()
