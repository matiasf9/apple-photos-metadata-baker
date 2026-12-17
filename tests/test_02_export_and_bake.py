import tempfile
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

    def test_edited_rendition_can_be_requested_per_photo(self):
        # A photo with crops/filters in Photos should reach Google with those edits, so its
        # export is the edited rendition rather than the untouched original.
        self.assertTrue(bake.build_export_options(force_download=False, timeout=120, edited=True).edited)
        self.assertFalse(bake.build_export_options(force_download=False, timeout=120).edited)

    def test_minor_exiftool_errors_do_not_block_the_bake(self):
        # Real library: Caro.jpg has corrupt Canon MakerNotes; exiftool refuses to write unless
        # told to ignore minor errors, and the date/GPS never got baked.
        self.assertIn("-m", bake.build_export_options(force_download=False, timeout=120).exiftool_flags)

    def test_stale_xmp_date_tags_are_deleted_so_photos_reads_the_baked_exif(self):
        # Real library: 228 photos carried a legacy XMP block (Picasa/Photoshop era) whose
        # date Photos prefers over EXIF on import - one was 19 years off. exiftool applies
        # these deletions in the same pass that writes the correct EXIF.
        flags = bake.build_export_options(force_download=False, timeout=120).exiftool_flags
        for tag in ("-XMP-exif:DateTimeOriginal=", "-XMP-exif:DateTimeDigitized=",
                    "-XMP-xmp:CreateDate=", "-XMP-xmp:ModifyDate=", "-XMP-photoshop:DateCreated="):
            self.assertIn(tag, flags)

    def test_jpeg_conversion_can_be_requested_per_photo(self):
        self.assertTrue(bake.build_export_options(force_download=False, timeout=120, convert_to_jpeg=True).convert_to_jpeg)
        self.assertFalse(bake.build_export_options(force_download=False, timeout=120).convert_to_jpeg)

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

    def test_unwritable_file_format_is_a_problem(self):
        # osxphotos only *warns* when exiftool can't write the format (.avi, .mpg, .bmp), but
        # an un-baked file must not be treated as done.
        results = ExportResults(exported=["/tmp/MVI_1.AVI"], exiftool_warning=[("/tmp/MVI_1.AVI", "Unsupported file type for exiftool, skipping exiftool for /tmp/MVI_1.AVI")])
        problems = bake.export_problems(results)
        self.assertEqual(len(problems), 1)
        self.assertIn("MVI_1.AVI", problems[0])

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


class FileToExportTests(unittest.TestCase):
    def photo(self, **kw):
        base = dict(hasadjustments=False, ismissing=False, path="/lib/IMG_1.JPG", path_edited=None)
        base.update(kw)
        return SimpleNamespace(**base)

    def test_unedited_photo_exports_its_original(self):
        self.assertEqual(bake.file_to_export(self.photo()), ("original", "/lib/IMG_1.JPG"))

    def test_edited_photo_exports_its_edited_rendition(self):
        photo = self.photo(hasadjustments=True, path_edited="/lib/IMG_1_1_201_a.jpeg")
        self.assertEqual(bake.file_to_export(photo), ("edited", "/lib/IMG_1_1_201_a.jpeg"))

    def test_missing_original_is_reported_as_not_on_disk(self):
        self.assertEqual(bake.file_to_export(self.photo(path=None)), ("original", None))
        self.assertEqual(bake.file_to_export(self.photo(ismissing=True)), ("original", None))

    def test_edited_photo_without_a_local_rendition_is_reported_as_not_on_disk(self):
        photo = self.photo(hasadjustments=True, path_edited=None)
        self.assertEqual(bake.file_to_export(photo), ("edited", None))


class NeedsJpegConversionTests(unittest.TestCase):
    def test_bmp_and_gif_are_converted_because_exiftool_cannot_bake_them(self):
        self.assertTrue(bake.needs_jpeg_conversion("/lib/x.BMP"))
        self.assertTrue(bake.needs_jpeg_conversion("/lib/x.gif"))

    def test_jpeg_png_heic_and_videos_are_left_alone(self):
        for name in ("x.jpg", "x.jpeg", "x.png", "x.heic", "x.mov", "x.mp4", "x.3gp"):
            self.assertFalse(bake.needs_jpeg_conversion(f"/lib/{name}"), name)

    def test_unknown_path_is_left_alone(self):
        self.assertFalse(bake.needs_jpeg_conversion(None))


class ClearExportFolderTests(unittest.TestCase):
    def test_removes_the_photo_folder_and_its_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "UUID-1"
            folder.mkdir()
            (folder / "MVI_1.AVI").write_bytes(b"x")
            bake.clear_export_folder(folder)
            self.assertFalse(folder.exists())

    def test_missing_folder_is_fine(self):
        with tempfile.TemporaryDirectory() as tmp:
            bake.clear_export_folder(Path(tmp) / "nope")


if __name__ == "__main__":
    unittest.main()
