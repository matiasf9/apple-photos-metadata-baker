import io
import json
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace

from tests.helpers import load_script

preflight = load_script("00_preflight")


class PlatformAndPythonTests(unittest.TestCase):
    def test_platform_allows_darwin(self):
        self.assertEqual(preflight.check_platform("darwin").status, "ok")

    def test_platform_rejects_linux(self):
        res = preflight.check_platform("linux")
        self.assertEqual(res.status, "fail")
        self.assertIn("macOS", res.hint)

    def test_python_version_rejects_3_9(self):
        self.assertEqual(preflight.check_python_version((3, 9, 18)).status, "fail")

    def test_python_version_allows_3_10_and_newer(self):
        self.assertEqual(preflight.check_python_version((3, 10, 0)).status, "ok")
        self.assertEqual(preflight.check_python_version((3, 12, 4)).status, "ok")


class BinaryAndPackageTests(unittest.TestCase):
    def test_required_binary_missing_fails(self):
        res = preflight.check_binary("exiftool", required=True, which_fn=lambda _: None)
        self.assertEqual(res.status, "fail")
        self.assertIn("brew install exiftool", res.hint)

    def test_optional_binary_missing_warns(self):
        res = preflight.check_binary("ffmpeg", required=False, note="Steps 2b and 7", which_fn=lambda _: None)
        self.assertEqual(res.status, "warn")
        self.assertIn("brew install ffmpeg", res.hint)

    def test_binary_found_ok(self):
        res = preflight.check_binary("exiftool", which_fn=lambda _: "/opt/homebrew/bin/exiftool")
        self.assertEqual(res.status, "ok")
        self.assertEqual(res.detail, "/opt/homebrew/bin/exiftool")

    def test_package_missing_fails(self):
        def missing(name):
            raise ImportError(name)

        res = preflight.check_python_package("osxphotos", import_fn=missing)
        self.assertEqual(res.status, "fail")
        self.assertIn("requirements.txt", res.hint)

    def test_package_present_reports_version(self):
        res = preflight.check_python_package("osxphotos", import_fn=lambda _: SimpleNamespace(__version__="0.78.3"))
        self.assertEqual(res.status, "ok")
        self.assertIn("0.78.3", res.detail)


class FullDiskAccessAndDbTests(unittest.TestCase):
    def test_fda_permission_error_fails_with_hint(self):
        def deny(_):
            raise PermissionError("Operation not permitted")

        res = preflight.check_full_disk_access("/fake/Photos Library.photoslibrary", listdir_fn=deny)
        self.assertEqual(res.status, "fail")
        self.assertIn("Full Disk Access", res.hint)

    def test_fda_missing_library_fails(self):
        def missing(_):
            raise FileNotFoundError("No such file")

        res = preflight.check_full_disk_access("/fake/Photos Library.photoslibrary", listdir_fn=missing)
        self.assertEqual(res.status, "fail")
        self.assertIn("not found", res.detail)

    def test_fda_readable_directory_ok(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "database").mkdir()
            (Path(tmp) / "database" / "Photos.sqlite").write_text("")
            res = preflight.check_full_disk_access(tmp)
            self.assertEqual(res.status, "ok")

    def test_photos_db_no_such_table_gives_upgrade_hint(self):
        def broken(_):
            raise RuntimeError("sqlite3.OperationalError: no such table: ZASSET")

        res = preflight.check_photos_db(db_factory=broken)
        self.assertEqual(res.status, "fail")
        self.assertIn("pip install --upgrade osxphotos photoscript", res.hint)

    def test_photos_db_counts_ok(self):
        class FakeDB:
            def photos(self, intrash=False):
                return [1, 2] if intrash else [1, 2, 3, 4, 5]

        res = preflight.check_photos_db(db_factory=lambda _: FakeDB())
        self.assertEqual(res.status, "ok")
        self.assertEqual(res.detail, "live: 5, recently deleted: 2")


class PhotosAppAndDiskTests(unittest.TestCase):
    def test_photos_timeout_warns_about_whats_new_sheet(self):
        def slow(*args, **kwargs):
            raise subprocess.TimeoutExpired(cmd=args[0], timeout=kwargs["timeout"])

        res = preflight.check_photos_responsive(timeout=5, run_fn=slow)
        self.assertEqual(res.status, "fail")
        self.assertIn("What's New", res.hint)

    def test_photos_error_mentions_automation_permission(self):
        res = preflight.check_photos_responsive(
            run_fn=lambda *a, **k: SimpleNamespace(returncode=1, stdout="", stderr="Not authorized")
        )
        self.assertEqual(res.status, "fail")
        self.assertIn("Automation", res.hint)

    def test_photos_responsive_ok(self):
        res = preflight.check_photos_responsive(
            run_fn=lambda *a, **k: SimpleNamespace(returncode=0, stdout="42\n", stderr="")
        )
        self.assertEqual(res.status, "ok")
        self.assertIn("42 albums", res.detail)

    def test_disk_space_low_warns(self):
        usage = SimpleNamespace(free=int(3.5 * preflight.BYTES_PER_GIB))
        res = preflight.check_disk_space(".", min_gb=10.0, usage_fn=lambda _: usage)
        self.assertEqual(res.status, "warn")
        self.assertIn("3.5 GiB", res.detail)

    def test_disk_space_adequate_ok(self):
        usage = SimpleNamespace(free=int(50.0 * preflight.BYTES_PER_GIB))
        res = preflight.check_disk_space(".", min_gb=10.0, usage_fn=lambda _: usage)
        self.assertEqual(res.status, "ok")
        self.assertIn("50.0 GiB", res.detail)


class RunAndFormatTests(unittest.TestCase):
    def test_run_preflight_all_ok_and_json_schema(self):
        class FakeDB:
            def photos(self, intrash=False):
                return [1] if intrash else [1, 2, 3]

        results = preflight.run_preflight(
            library_path="/fake/Photos.photoslibrary",
            export_dir=".",
            min_free_gb=5.0,
            platform_name="darwin",
            version_info=(3, 12, 0),
            which_fn=lambda name: f"/opt/homebrew/bin/{name}",
            import_fn=lambda _: SimpleNamespace(__version__="1.0.0"),
            listdir_fn=lambda _: ["Photos.sqlite"],
            db_factory=lambda _: FakeDB(),
            run_fn=lambda *a, **k: SimpleNamespace(returncode=0, stdout="7\n", stderr=""),
            usage_fn=lambda _: SimpleNamespace(free=20 * preflight.BYTES_PER_GIB),
        )
        self.assertFalse(preflight.has_failures(results))
        data = json.loads(preflight.format_json(results))
        self.assertTrue(data["ok"])
        self.assertEqual(len(data["checks"]), 11)
        self.assertIn("name", data["checks"][0])
        self.assertIn("status", data["checks"][0])
        self.assertIn("detail", data["checks"][0])
        self.assertIn("hint", data["checks"][0])

    def test_cli_json_exits_nonzero_on_failure(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = preflight.main(["--library", "/nonexistent/Photos.photoslibrary", "--skip-photos-ping", "--json"])
        self.assertEqual(code, 1)
        data = json.loads(buf.getvalue())
        self.assertFalse(data["ok"])
        self.assertTrue(any(c["status"] == "fail" for c in data["checks"]))


if __name__ == "__main__":
    unittest.main()
