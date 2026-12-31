import tempfile
import unittest
import zipfile
from pathlib import Path

import build_skill_zip as bsz


def _create_fake_repo(root: Path, skill_md: str):
    (root / "skills" / bsz.SKILL_NAME).mkdir(parents=True)
    (root / "docs").mkdir(parents=True)
    (root / "skills" / bsz.SKILL_NAME / "SKILL.md").write_text(skill_md, encoding="utf-8")
    (root / "LICENSE").write_text("MIT License\n", encoding="utf-8")
    (root / "requirements.txt").write_text("osxphotos==0.78.3\n", encoding="utf-8")
    (root / "AGENTS.md").write_text("# Runbook\n", encoding="utf-8")
    (root / "docs" / "LESSONS.md").write_text("# Lessons\n", encoding="utf-8")
    (root / "pipeline_common.py").write_text("SOURCE_ALBUM = 'Mismatched_Metadata'\n", encoding="utf-8")
    (root / "00_preflight.py").write_text("print('ok')\n", encoding="utf-8")
    (root / "01_detect_mismatches.py").write_text("print('step1')\n", encoding="utf-8")
    (root / "02b_remux_unbakeable_videos.py").write_text("print('step2b')\n", encoding="utf-8")
    (root / "README.md").write_text("# Ignored\n", encoding="utf-8")


VALID_SKILL_MD = """---
name: bake-photos-metadata
description: Bake Apple Photos metadata edits into media files safely.
version: "1.2.3"
---

# Skill body
"""


class BuildSkillZipTests(unittest.TestCase):
    def test_validate_skill_markdown_accepts_valid_frontmatter(self):
        fm = bsz.validate_skill_markdown(VALID_SKILL_MD)
        self.assertEqual(fm["name"], "bake-photos-metadata")
        self.assertEqual(fm["version"], "1.2.3")

    def test_validate_skill_markdown_rejects_missing_frontmatter(self):
        with self.assertRaises(ValueError):
            bsz.validate_skill_markdown("# No frontmatter here\n")

    def test_validate_skill_markdown_rejects_missing_description(self):
        bad = "---\nname: bake-photos-metadata\n---\n# Body\n"
        with self.assertRaises(ValueError):
            bsz.validate_skill_markdown(bad)

    def test_build_zip_creates_expected_layout_and_uses_frontmatter_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            _create_fake_repo(repo, VALID_SKILL_MD)
            out, ver = bsz.build_zip(repo_root=repo)
            self.assertEqual(ver, "1.2.3")
            self.assertEqual(out, repo / "dist" / "bake-photos-metadata-1.2.3.zip")
            self.assertEqual(bsz.verify_zip(out), [])

            with zipfile.ZipFile(out) as zf:
                names = zf.namelist()
                self.assertIn("bake-photos-metadata/SKILL.md", names)
                self.assertIn("bake-photos-metadata/LICENSE", names)
                self.assertIn("bake-photos-metadata/requirements.txt", names)
                self.assertIn("bake-photos-metadata/references/RUNBOOK.md", names)
                self.assertIn("bake-photos-metadata/references/LESSONS.md", names)
                self.assertIn("bake-photos-metadata/scripts/pipeline_common.py", names)
                self.assertIn("bake-photos-metadata/scripts/00_preflight.py", names)
                self.assertIn("bake-photos-metadata/scripts/01_detect_mismatches.py", names)
                self.assertIn("bake-photos-metadata/scripts/02b_remux_unbakeable_videos.py", names)
                self.assertNotIn("bake-photos-metadata/README.md", names)

    def test_build_zip_fails_on_invalid_skill_md(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            _create_fake_repo(repo, "---\nname: only-name\n---\n")
            with self.assertRaises(ValueError):
                bsz.build_zip(repo_root=repo)

    def test_verify_zip_flags_disallowed_files_and_missing_entries(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad_zip = Path(tmp) / "bad.zip"
            with zipfile.ZipFile(bad_zip, "w") as zf:
                zf.writestr("bake-photos-metadata/SKILL.md", VALID_SKILL_MD)
                zf.writestr("bake-photos-metadata/.DS_Store", "x")
                zf.writestr("bake-photos-metadata/scripts/__pycache__/foo.pyc", "y")
                zf.writestr("bake-photos-metadata/icon.png", "z")
            problems = bsz.verify_zip(bad_zip)
            self.assertTrue(any("Missing required entry" in p for p in problems))
            self.assertTrue(any(".DS_Store" in p for p in problems))
            self.assertTrue(any("__pycache__" in p for p in problems))
            self.assertTrue(any("icon.png" in p for p in problems))

    def test_real_repo_package_builds_and_verifies(self):
        repo = Path(__file__).resolve().parent.parent
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "pkg.zip"
            built, _ = bsz.build_zip(repo_root=repo, output_path=out)
            self.assertEqual(bsz.verify_zip(built), [])


if __name__ == "__main__":
    unittest.main()
