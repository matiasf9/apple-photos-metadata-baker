#!/usr/bin/env python3
"""
Step 7: measure every copy that is NOT a byte-for-byte carry-over of its original, so deleting
the original is a decision backed by numbers instead of a guess.

Which copies: BMP/GIF converted to JPEG, MPEG-1/3GP video re-encoded to H.264, and photos edited
in Photos (their copy is the flattened edit). Everything else is the original file with only
its metadata rewritten and needs no comparison.

What is compared (with ffmpeg/ffprobe, against Step 6's backup):
  - edited photos/videos: copy vs Photos' current rendering of the edit; the untouched original
    must also be in the backup
  - converted/re-encoded: copy vs the original
  - SSIM (structural similarity, 1.0 = identical) averaged over every frame, frames matched by
    timestamp; for video also frame count, duration, and audio/video start offset (sync)
  - animated GIFs fail: the JPEG keeps only the first frame

Writes <export-dir>/_quality_report.json. Step 8 --quality-report stages the originals whose
copy passed for deletion; the rest stay in the review album.
"""
import re
import sys
import json
import argparse
import subprocess
import unicodedata
import importlib.util
from pathlib import Path

from pipeline_common import load_photosdb, is_lossless_copy

SSIM_MIN = 0.97
MAX_FRAME_DIFF = 1           # MPEG-1 streams can gain one frame when their start offset is normalized
MAX_DURATION_DIFF = 0.1      # seconds
MAX_SYNC_DRIFT = 0.05        # seconds between audio and video start, before vs after
REPORT_NAME = "_quality_report.json"


def _key(name):
    return unicodedata.normalize("NFC", name).lower()


def probe(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-show_entries",
                        "stream=codec_type,nb_read_frames,start_time:format=duration", "-of", "json", str(path)],
                       capture_output=True, text=True)
    j = json.loads(r.stdout or "{}")
    streams = j.get("streams", [])
    video = [s for s in streams if s.get("codec_type") == "video"]
    audio = [s for s in streams if s.get("codec_type") == "audio"]

    def num(v):
        try:
            return float(v)
        except (TypeError, ValueError):
            return 0.0
    return {
        "frames": int(num(video[0].get("nb_read_frames"))) if video else 0,
        "duration": num(j.get("format", {}).get("duration")),
        "audio_streams": len(audio),
        "av_offset": (num(audio[0].get("start_time")) - num(video[0].get("start_time"))) if audio and video else 0.0,
    }


def ssim(reference, copy):
    """Mean SSIM over all frames, frames paired by timestamp (both rebased to start at 0)."""
    graph = ("[0:v]settb=1/1000,setpts=PTS-STARTPTS[r];[1:v]settb=1/1000,setpts=PTS-STARTPTS[c];"
             "[c][r]scale2ref=flags=bicubic[c2][r2];[r2][c2]ssim")
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(reference), "-i", str(copy),
                        "-lavfi", graph, "-f", "null", "-"], capture_output=True, text=True)
    m = re.findall(r"All:([0-9.]+)", r.stderr)
    return float(m[-1]) if m else None


def judge(category, ref, copy, ssim_value, has_unedited_backup, is_video, ssim_min=SSIM_MIN):
    """Pure decision: (passed, [reasons it failed])."""
    reasons = []
    if ssim_value is None:
        reasons.append("could not compute SSIM")
    elif ssim_value < ssim_min:
        reasons.append(f"SSIM {ssim_value:.4f} < {ssim_min}")
    if category == "edited" and not has_unedited_backup:
        reasons.append("untouched original is not in the backup")
    if is_video:
        if abs(ref["frames"] - copy["frames"]) > MAX_FRAME_DIFF:
            reasons.append(f"frame count {ref['frames']} -> {copy['frames']}")
        if abs(ref["duration"] - copy["duration"]) > MAX_DURATION_DIFF:
            reasons.append(f"duration {ref['duration']:.2f}s -> {copy['duration']:.2f}s")
        if ref["audio_streams"] != copy["audio_streams"]:
            reasons.append(f"audio streams {ref['audio_streams']} -> {copy['audio_streams']}")
        elif abs(ref["av_offset"] - copy["av_offset"]) > MAX_SYNC_DRIFT:
            reasons.append(f"audio/video offset changed by {abs(ref['av_offset'] - copy['av_offset']):.3f}s")
    elif ref["frames"] > 1:
        reasons.append(f"animated ({ref['frames']} frames); the copy keeps one")
    return not reasons, reasons


def category_of(photo):
    if photo.hasadjustments:
        return "edited"
    return "video" if photo.ismovie else "converted image"


def media_files(folder):
    return [f for f in folder.iterdir() if f.is_file() and not f.name.startswith(".")
            and f.suffix.lower() not in {".json", ".xmp", ".aae", ".txt"}] if folder.is_dir() else []


def main():
    parser = argparse.ArgumentParser(description="Compare non-lossless copies with their originals (Step 7).")
    parser.add_argument("--backup-dir", required=True, help="Step 6's --dest folder (holds originals/).")
    parser.add_argument("--export-dir", default=str(Path(__file__).parent / "export_temp"))
    parser.add_argument("--ssim-min", type=float, default=SSIM_MIN)
    args = parser.parse_args()

    spec = importlib.util.spec_from_file_location("step5", Path(__file__).parent / "05_carry_over_library_info.py")
    step5 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(step5)

    print("Loading Photos database...")
    db = load_photosdb()
    sources, pairs, problems, _, _ = step5.plan(db, args.export_dir)
    if problems:
        print(f"ERROR: {len(problems)} pairing problem(s); run Steps 4-5 first.", file=sys.stderr)
        sys.exit(1)
    originals = Path(args.backup_dir).expanduser() / "originals"
    todo = [p for p in sources.values() if not is_lossless_copy(p)]
    print(f"{len(todo)} of {len(sources)} copies are not byte-for-byte carry-overs; comparing them...")

    items = {}
    for i, p in enumerate(todo, 1):
        backup = media_files(originals / p.uuid)
        untouched = [f for f in backup if _key(f.name) == _key(p.original_filename)]
        cat = category_of(p)
        ref = [f for f in backup if "_edited" in f.name] if cat == "edited" else untouched
        copies = media_files(Path(args.export_dir) / p.uuid)
        if p.live_photo:
            copies = [c for c in copies if c.suffix.lower() != ".mov"] or copies
        entry = {"name": p.original_filename, "category": cat}
        if not ref or len(copies) != 1:
            entry.update(**{"pass": False, "reasons": ["reference or copy file not found"]})
        else:
            r, c = probe(ref[0]), probe(copies[0])
            s = ssim(ref[0], copies[0])
            ok, reasons = judge(cat, r, c, s, bool(untouched), p.ismovie, args.ssim_min)
            entry.update(**{"pass": ok, "reasons": reasons, "ssim": s, "reference": r, "copy": c})
        items[p.uuid] = entry
        print(f"[{i}/{len(todo)}] {'PASS' if entry['pass'] else 'FAIL'} {p.original_filename} ({cat})"
              + (f": {'; '.join(entry['reasons'])}" if entry["reasons"] else f" SSIM {entry.get('ssim'):.4f}"))

    report = {"ssim_min": args.ssim_min, "items": items}
    out = Path(args.export_dir) / REPORT_NAME
    out.write_text(json.dumps(report, indent=1, ensure_ascii=False))
    failed = [e for e in items.values() if not e["pass"]]
    print(f"\n{len(items) - len(failed)}/{len(items)} passed. Report: {out}")
    if failed:
        print("Failed copies stay in the review album at Step 8. A video that lost frames or sync can be "
              "re-generated with 02b_remux_unbakeable_videos.py --uuid <uuid> and re-imported (Step 4).")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
