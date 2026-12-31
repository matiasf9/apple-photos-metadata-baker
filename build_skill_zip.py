#!/usr/bin/env python3
"""
Package the standalone `bake-photos-metadata` AI agent skill as a reproducible ZIP archive
suitable for Agensi.io or standalone skill installation.

Builds from the single source of truth in this repository without duplicating scripts in git.
Pure stdlib only (runs on Linux, macOS, and Windows).
"""
import argparse
import re
import sys
import zipfile
from pathlib import Path

SKILL_NAME = "bake-photos-metadata"
MAX_ARCHIVE_BYTES = 50 * 1024 * 1024  # 50 MB Agensi upload limit
FIXED_ZIP_TIME = (2026, 1, 1, 0, 0, 0)

DISALLOWED_NAMES = {".DS_Store", "Thumbs.db"}
DISALLOWED_SUFFIXES = {".pyc", ".pyo", ".zip", ".png", ".jpg", ".jpeg", ".gif", ".pdf", ".webp"}
REQUIRED_ARCHIVE_PATHS = [
    f"{SKILL_NAME}/SKILL.md",
    f"{SKILL_NAME}/LICENSE",
    f"{SKILL_NAME}/requirements.txt",
    f"{SKILL_NAME}/references/RUNBOOK.md",
    f"{SKILL_NAME}/references/LESSONS.md",
    f"{SKILL_NAME}/scripts/pipeline_common.py",
]


def parse_frontmatter(text):
    """Parse minimal key/value metadata from YAML frontmatter at the top of SKILL.md."""
    match = re.match(r"\A---\s*\n(.*?)\n---\s*(?:\n|\Z)", text, re.DOTALL)
    if not match:
        raise ValueError("SKILL.md is missing valid YAML frontmatter delimited by '---'.")
    data = {}
    for raw_line in match.group(1).splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or line.startswith("-"):
            continue
        if ":" not in line:
            continue
        key, val = line.split(":", 1)
        data[key.strip()] = val.strip().strip('"').strip("'")
    return data


def validate_skill_markdown(text):
    """Ensure SKILL.md has valid frontmatter with non-empty name and description."""
    fm = parse_frontmatter(text)
    missing = [k for k in ("name", "description") if not fm.get(k)]
    if missing:
        raise ValueError(f"SKILL.md frontmatter missing required field(s): {', '.join(missing)}")
    return fm


def collect_entries(repo_root):
    """Return sorted list of (archive_path, source_path) pairs from repo_root."""
    root = Path(repo_root).resolve()
    entries = [
        (f"{SKILL_NAME}/SKILL.md", root / "skills" / SKILL_NAME / "SKILL.md"),
        (f"{SKILL_NAME}/LICENSE", root / "LICENSE"),
        (f"{SKILL_NAME}/requirements.txt", root / "requirements.txt"),
        (f"{SKILL_NAME}/references/RUNBOOK.md", root / "AGENTS.md"),
        (f"{SKILL_NAME}/references/LESSONS.md", root / "docs" / "LESSONS.md"),
        (f"{SKILL_NAME}/scripts/pipeline_common.py", root / "pipeline_common.py"),
    ]
    scripts = sorted(p for p in root.iterdir() if p.is_file() and re.match(r"^0\d[a-z]?_.*\.py$", p.name))
    for script in scripts:
        entries.append((f"{SKILL_NAME}/scripts/{script.name}", script))

    entries.sort(key=lambda pair: pair[0])
    return entries


def build_zip(repo_root=None, output_path=None, version=None):
    """Build and verify the standalone skill ZIP archive. Returns (output_path, version)."""
    root = Path(__file__).resolve().parent if repo_root is None else Path(repo_root).resolve()
    skill_md_path = root / "skills" / SKILL_NAME / "SKILL.md"
    if not skill_md_path.is_file():
        raise FileNotFoundError(f"Missing standalone SKILL.md: {skill_md_path}")

    fm = validate_skill_markdown(skill_md_path.read_text(encoding="utf-8"))
    resolved_version = version or fm.get("version") or "0.0.0"

    entries = collect_entries(root)
    for arcname, src in entries:
        if not src.is_file():
            raise FileNotFoundError(f"Required source file missing for {arcname}: {src}")

    out = (
        root / "dist" / f"{SKILL_NAME}-{resolved_version}.zip"
        if output_path is None
        else Path(output_path)
    )
    out.parent.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(out, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for arcname, src in entries:
            info = zipfile.ZipInfo(filename=arcname, date_time=FIXED_ZIP_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            # Preserve executable bit for scripts while keeping deterministic mode bits.
            mode = 0o755 if src.suffix == ".py" and src.name != "pipeline_common.py" else 0o644
            info.external_attr = mode << 16
            zf.writestr(info, src.read_bytes())

    problems = verify_zip(out)
    if problems:
        raise ValueError("Built archive failed verification:\n- " + "\n- ".join(problems))
    return out, resolved_version


def verify_zip(zip_path):
    """Check archive structure, required entries, disallowed files, and size limit."""
    path = Path(zip_path)
    problems = []
    if not path.is_file():
        return [f"Archive not found: {path}"]
    size = path.stat().st_size
    if size > MAX_ARCHIVE_BYTES:
        problems.append(f"Archive exceeds 50 MB limit ({size} bytes)")

    with zipfile.ZipFile(path, mode="r") as zf:
        names = set(zf.namelist())
        for req in REQUIRED_ARCHIVE_PATHS:
            if req not in names:
                problems.append(f"Missing required entry: {req}")
        for name in sorted(names):
            parts = Path(name).parts
            if "__pycache__" in parts:
                problems.append(f"Disallowed __pycache__ entry: {name}")
            if Path(name).name in DISALLOWED_NAMES:
                problems.append(f"Disallowed file in archive: {name}")
            if Path(name).suffix.lower() in DISALLOWED_SUFFIXES:
                problems.append(f"Disallowed file extension in archive: {name}")
        skill_entry = f"{SKILL_NAME}/SKILL.md"
        if skill_entry in names:
            try:
                validate_skill_markdown(zf.read(skill_entry).decode("utf-8"))
            except ValueError as exc:
                problems.append(str(exc))
    return problems


def main(argv=None):
    parser = argparse.ArgumentParser(description="Build or verify the standalone bake-photos-metadata skill ZIP.")
    parser.add_argument("--output", type=Path, help="Output ZIP path (default: dist/bake-photos-metadata-<version>.zip).")
    parser.add_argument("--version", type=str, help="Override version in output filename.")
    parser.add_argument("--verify-only", type=Path, metavar="ZIP", help="Verify an existing ZIP instead of building.")
    args = parser.parse_args(argv)

    if args.verify_only:
        problems = verify_zip(args.verify_only)
        if problems:
            print("Verification failed:", file=sys.stderr)
            for p in problems:
                print(f"  - {p}", file=sys.stderr)
            return 1
        print(f"Verified OK: {args.verify_only}")
        return 0

    out, ver = build_zip(output_path=args.output, version=args.version)
    print(f"Built and verified: {out} (version {ver}, {out.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
