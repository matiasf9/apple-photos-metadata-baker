import unittest
from pathlib import Path
from types import SimpleNamespace

from osxphotos.exportoptions import ExportResults

from tests.helpers import load_script

bake = load_script("02_export_and_bake")


class BuildExportOptionsTests(unittest.TestCase):
    def test_bakes_metadata_with_exiftool_instead_of_sidecars(self):
        options = bake.build_export_options(force_download=False, timeout=120)
        self.assertTrue(options.exiftool)
        self.assertEqual(options.sidecar, 0)

    def test_exports_original_with_live_video_and_raw_pair(self):
        options = bake.build_export_options(force_download=False, timeout=120)
        self.assertFalse(options.edited)
        self.assertTrue(options.live_photo)
        self.assertTrue(options.raw_photo)

    def test_reruns_overwrite_instead_of_creating_numbered_duplicates(self):
        options = bake.build_export_options(force_download=False, timeout=120)
        self.assertTrue(options.overwrite)

    def test_force_download_only_fetches_missing_originals(self):
        options = bake.build_export_options(force_download=True, timeout=45)
        self.assertTrue(options.download_missing)
        self.assertFalse(options.use_photos_export)
        self.assertEqual(options.timeout, 45)

    def test_without_force_download_nothing_is_fetched(self):
        options = bake.build_export_options(force_download=False, timeout=120)
        self.assertFalse(options.download_missing)


class ExportProblemsTests(unittest.TestCase):
    def test_clean_export_has_no_problems(self):
        results = ExportResults(exported=["/tmp/IMG_1.jpg"], exif_updated=["/tmp/IMG_1.jpg"])
        self.assertEqual(bake.export_problems(results), [])

    def test_exiftool_error_is_a_problem(self):
        results = ExportResults(exported=["/tmp/IMG_1.jpg"], exiftool_error=[("/tmp/IMG_1.jpg", "Not a valid JPG")])
        problems = bake.export_problems(results)
        self.assertEqual(len(problems), 1)
        self.assertIn("IMG_1.jpg", problems[0])
        self.assertIn("Not a valid JPG", problems[0])

    def test_missing_file_is_a_problem(self):
        results = ExportResults(missing=["/tmp/IMG_2.heic"])
        problems = bake.export_problems(results)
        self.assertEqual(len(problems), 1)
        self.assertIn("IMG_2.heic", problems[0])

    def test_export_error_is_a_problem(self):
        results = ExportResults(error=[("/tmp/IMG_3.mov", "disk full")])
        problems = bake.export_problems(results)
        self.assertEqual(len(problems), 1)
        self.assertIn("disk full", problems[0])

    def test_nothing_exported_is_a_problem(self):
        self.assertEqual(len(bake.export_problems(ExportResults())), 1)

    def test_exiftool_warning_is_not_a_problem(self):
        results = ExportResults(exported=["/tmp/IMG_4.jpg"], exiftool_warning=[("/tmp/IMG_4.jpg", "minor")])
        self.assertEqual(bake.export_problems(results), [])


class ExportDestinationTests(unittest.TestCase):
    def test_photos_with_the_same_filename_get_different_folders(self):
        root = Path("/e")
        a = SimpleNamespace(uuid="AAAA-1", original_filename="IMG_0001.JPG")
        b = SimpleNamespace(uuid="BBBB-2", original_filename="IMG_0001.JPG")
        self.assertNotEqual(bake.export_destination(root, a), bake.export_destination(root, b))

    def test_destination_is_inside_the_export_root(self):
        photo = SimpleNamespace(uuid="AAAA-1", original_filename="IMG_0001.JPG")
        dest = bake.export_destination(Path("/e"), photo)
        self.assertEqual(dest.parent, Path("/e"))


if __name__ == "__main__":
    unittest.main()
