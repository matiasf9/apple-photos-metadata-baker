#!/usr/bin/env python3
"""
Phase 0 preflight checks (read only).

Verifies that this machine has the OS, Python version, external tools, Python packages,
Full Disk Access, compatible osxphotos database schema, responsive Photos.app (not stuck
behind a "What's New" sheet), and disk space before running the metadata baking pipeline.

No files or Photos items are modified. Exit status is 0 when no check fails, 1 otherwise.
"""
import argparse
import dataclasses
import importlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

DEFAULT_LIBRARY_PATH = Path("~/Pictures/Photos Library.photoslibrary")
MIN_PYTHON = (3, 10)
BYTES_PER_GIB = 1024 ** 3


@dataclasses.dataclass(frozen=True)
class CheckResult:
    name: str
    status: str  # "ok", "warn", or "fail"
    detail: str
    hint: str = ""


def check_platform(platform_name=None):
    plat = sys.platform if platform_name is None else platform_name
    if plat == "darwin":
        return CheckResult("platform", "ok", f"macOS ({plat})")
    return CheckResult(
        "platform",
        "fail",
        f"Unsupported platform: {plat}",
        "This pipeline requires macOS with Apple Photos.",
    )


def check_python_version(version_info=None):
    ver = sys.version_info if version_info is None else version_info
    major, minor = ver[0], ver[1]
    patch = ver[2] if len(ver) > 2 else 0
    if (major, minor) >= MIN_PYTHON:
        return CheckResult("python", "ok", f"Python {major}.{minor}.{patch}")
    return CheckResult(
        "python",
        "fail",
        f"Python {major}.{minor}.{patch} is older than required {MIN_PYTHON[0]}.{MIN_PYTHON[1]}",
        "Install Python 3.10 or newer (e.g., brew install python@3.12).",
    )


def check_binary(name, required=True, note="", which_fn=shutil.which):
    path = which_fn(name)
    if path:
        return CheckResult(name, "ok", path)
    status = "fail" if required else "warn"
    suffix = f" ({note})" if note else ""
    install_pkg = "ffmpeg" if name in ("ffmpeg", "ffprobe") else name
    return CheckResult(
        name,
        status,
        f"{name} not found in PATH{suffix}",
        f"Install with: brew install {install_pkg}",
    )


def check_python_package(pkg_name, import_fn=importlib.import_module):
    try:
        mod = import_fn(pkg_name)
    except ImportError:
        return CheckResult(
            pkg_name,
            "fail",
            f"Python package '{pkg_name}' is not installed",
            "Install dependencies with: pip install -r requirements.txt",
        )
    except Exception as exc:
        return CheckResult(
            pkg_name,
            "fail",
            f"Failed to import '{pkg_name}': {exc}",
            "Reinstall dependencies with: pip install -r requirements.txt",
        )
    version = getattr(mod, "__version__", "unknown version")
    return CheckResult(pkg_name, "ok", f"{pkg_name} {version}")


def check_full_disk_access(library_path, listdir_fn=os.listdir):
    lib = Path(library_path).expanduser()
    db_dir = lib / "database"
    try:
        entries = listdir_fn(db_dir)
    except PermissionError:
        return CheckResult(
            "full_disk_access",
            "fail",
            f"Permission denied reading {db_dir}",
            "Grant Full Disk Access to your terminal or IDE in System Settings › Privacy & Security › Full Disk Access.",
        )
    except FileNotFoundError:
        return CheckResult(
            "full_disk_access",
            "fail",
            f"Photos database directory not found: {db_dir}",
            "Check the --library path or open Photos.app once to confirm the library location.",
        )
    except OSError as exc:
        return CheckResult(
            "full_disk_access",
            "fail",
            f"Could not read {db_dir}: {exc}",
        )
    return CheckResult("full_disk_access", "ok", f"Readable ({len(entries)} entries in database/)")


def _default_photos_db_factory(library_path=None):
    import osxphotos

    if library_path is None:
        return osxphotos.PhotosDB()
    return osxphotos.PhotosDB(dbfile=str(Path(library_path).expanduser()))


def check_photos_db(library_path=None, db_factory=None):
    use_default_lib = False
    if library_path is not None:
        use_default_lib = Path(library_path).expanduser() == DEFAULT_LIBRARY_PATH.expanduser()
    target = None if (library_path is None or use_default_lib) else library_path
    factory = _default_photos_db_factory if db_factory is None else db_factory
    try:
        db = factory(target)
        live = len(db.photos())
        deleted = len(db.photos(intrash=True))
    except Exception as exc:
        msg = str(exc)
        if "no such table" in msg.lower():
            return CheckResult(
                "photos_db",
                "fail",
                f"osxphotos cannot read this Photos database schema: {msg}",
                "Upgrade osxphotos and photoscript: pip install --upgrade osxphotos photoscript",
            )
        return CheckResult(
            "photos_db",
            "fail",
            f"Error loading Photos database: {msg}",
            "Confirm Full Disk Access is enabled and the library is not corrupted.",
        )
    return CheckResult("photos_db", "ok", f"live: {live}, recently deleted: {deleted}")


def check_photos_responsive(timeout=10, run_fn=subprocess.run):
    cmd = ["osascript", "-e", 'tell application "Photos" to count of albums']
    try:
        proc = run_fn(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return CheckResult(
            "photos_app",
            "fail",
            f"Photos.app did not respond to AppleScript within {timeout}s",
            'Open Photos.app and dismiss any "What\'s New" or welcome sheet (it blocks AppleScript silently). If it still hangs, quit and reopen Photos.',
        )
    except FileNotFoundError:
        return CheckResult(
            "photos_app",
            "fail",
            "osascript not found",
            "This check requires macOS.",
        )
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip() or f"exit code {proc.returncode}"
        return CheckResult(
            "photos_app",
            "fail",
            f"AppleScript check failed: {err}",
            "Grant Automation permission for Photos.app in System Settings › Privacy & Security › Automation.",
        )
    count = (proc.stdout or "").strip()
    detail = f"Responsive ({count} albums)" if count else "Responsive"
    return CheckResult("photos_app", "ok", detail)


def check_disk_space(path, min_gb=10.0, usage_fn=shutil.disk_usage):
    target = Path(path).expanduser()
    probe = target
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    try:
        usage = usage_fn(probe)
    except OSError as exc:
        return CheckResult("disk_space", "warn", f"Could not check free disk space for {probe}: {exc}")
    free_gb = usage.free / BYTES_PER_GIB
    if free_gb < min_gb:
        return CheckResult(
            "disk_space",
            "warn",
            f"{free_gb:.1f} GiB free at {probe} (recommended >= {min_gb:.1f} GiB)",
            "Plan for roughly 2x the size of the flagged photos (export_temp + backup zip).",
        )
    return CheckResult("disk_space", "ok", f"{free_gb:.1f} GiB free at {probe}")


def run_preflight(
    library_path=DEFAULT_LIBRARY_PATH,
    export_dir=".",
    min_free_gb=10.0,
    photos_timeout=10,
    skip_photos_ping=False,
    platform_name=None,
    version_info=None,
    which_fn=shutil.which,
    import_fn=importlib.import_module,
    listdir_fn=os.listdir,
    db_factory=None,
    run_fn=subprocess.run,
    usage_fn=shutil.disk_usage,
):
    results = []
    plat = check_platform(platform_name=platform_name)
    results.append(plat)
    results.append(check_python_version(version_info=version_info))
    results.append(check_binary("exiftool", required=True, note="required for Steps 2, 2b, 3", which_fn=which_fn))
    results.append(check_binary("ffmpeg", required=False, note="needed for Steps 2b and 7", which_fn=which_fn))
    results.append(check_binary("ffprobe", required=False, note="needed for Step 7", which_fn=which_fn))

    osx_pkg = check_python_package("osxphotos", import_fn=import_fn)
    results.append(osx_pkg)
    results.append(check_python_package("photoscript", import_fn=import_fn))

    fda = check_full_disk_access(library_path, listdir_fn=listdir_fn)
    results.append(fda)

    if osx_pkg.status == "ok" and fda.status == "ok":
        results.append(check_photos_db(library_path=library_path, db_factory=db_factory))
    else:
        reasons = []
        if osx_pkg.status != "ok":
            reasons.append("osxphotos unavailable")
        if fda.status != "ok":
            reasons.append("Full Disk Access check failed")
        results.append(
            CheckResult("photos_db", "warn", f"Skipped ({'; '.join(reasons)})")
        )

    if skip_photos_ping:
        results.append(CheckResult("photos_app", "warn", "Skipped (--skip-photos-ping)"))
    elif plat.status != "ok":
        results.append(CheckResult("photos_app", "warn", "Skipped (non-macOS platform)"))
    else:
        results.append(check_photos_responsive(timeout=photos_timeout, run_fn=run_fn))

    results.append(check_disk_space(export_dir, min_gb=min_free_gb, usage_fn=usage_fn))
    return results


def has_failures(results):
    return any(r.status == "fail" for r in results)


def format_human(results):
    labels = {"ok": "OK  ", "warn": "WARN", "fail": "FAIL"}
    lines = []
    for r in results:
        lines.append(f"[{labels.get(r.status, r.status.upper())}] {r.name}: {r.detail}")
        if r.hint and r.status != "ok":
            lines.append(f"       -> {r.hint}")
    ok_count = sum(1 for r in results if r.status == "ok")
    warn_count = sum(1 for r in results if r.status == "warn")
    fail_count = sum(1 for r in results if r.status == "fail")
    lines.append("")
    lines.append(f"Summary: {ok_count} ok, {warn_count} warning(s), {fail_count} failed.")
    return "\n".join(lines)


def format_json(results):
    payload = {
        "ok": not has_failures(results),
        "checks": [dataclasses.asdict(r) for r in results],
    }
    return json.dumps(payload, indent=2)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run read-only Phase 0 preflight checks for Apple Photos Metadata Baker.")
    parser.add_argument(
        "--library",
        type=Path,
        default=DEFAULT_LIBRARY_PATH,
        help="Path to the .photoslibrary bundle (default: ~/Pictures/Photos Library.photoslibrary).",
    )
    parser.add_argument(
        "--export-dir",
        type=Path,
        default=Path("."),
        help="Directory whose filesystem free space should be checked (default: current directory).",
    )
    parser.add_argument(
        "--min-free-gb",
        type=float,
        default=10.0,
        help="Warn if free disk space is below this many GiB (default: 10.0).",
    )
    parser.add_argument(
        "--photos-timeout",
        type=int,
        default=10,
        help="Seconds to wait for Photos.app AppleScript ping (default: 10).",
    )
    parser.add_argument(
        "--skip-photos-ping",
        action="store_true",
        help="Skip the AppleScript responsiveness check against Photos.app.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Print machine-readable JSON output.",
    )
    args = parser.parse_args(argv)

    results = run_preflight(
        library_path=args.library,
        export_dir=args.export_dir,
        min_free_gb=args.min_free_gb,
        photos_timeout=args.photos_timeout,
        skip_photos_ping=args.skip_photos_ping,
    )
    print(format_json(results) if args.as_json else format_human(results))
    return 1 if has_failures(results) else 0


if __name__ == "__main__":
    sys.exit(main())
