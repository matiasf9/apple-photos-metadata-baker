import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from tests.helpers import load_script

reimport = load_script("03_reimport_fixed")


class ChunkGroupsTests(unittest.TestCase):
    def test_a_group_is_never_split_across_chunks(self):
        groups = [["a.heic", "a.mov"], ["b.heic", "b.mov"], ["c.jpg"]]
        self.assertEqual(
            reimport.chunk_groups(groups, chunk_size=3),
            [["a.heic", "a.mov"], ["b.heic", "b.mov", "c.jpg"]],
        )

    def test_single_file_groups_fill_chunks_to_size(self):
        groups = [[f"{n}.jpg"] for n in "abcde"]
        self.assertEqual([len(c) for c in reimport.chunk_groups(groups, chunk_size=2)], [2, 2, 1])

    def test_group_larger_than_chunk_size_is_kept_whole(self):
        groups = [["a.jpg"], ["b.cr2", "b.jpg", "b.mov"], ["c.jpg"]]
        self.assertEqual(
            reimport.chunk_groups(groups, chunk_size=2),
            [["a.jpg"], ["b.cr2", "b.jpg", "b.mov"], ["c.jpg"]],
        )

    def test_empty_input_gives_no_chunks(self):
        self.assertEqual(reimport.chunk_groups([], chunk_size=20), [])


class CollectExportGroupsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def touch(self, *parts):
        path = self.root.joinpath(*parts)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")
        return str(path)

    def test_each_photo_folder_is_one_group_with_files_sorted(self):
        a_mov = self.touch("UUID-A", "IMG_1.mov")
        a_heic = self.touch("UUID-A", "IMG_1.HEIC")
        b_jpg = self.touch("UUID-B", "IMG_1.JPG")
        groups = reimport.collect_export_groups(self.root)
        self.assertEqual(groups, [[a_heic, a_mov], [b_jpg]])

    def test_non_media_files_are_ignored_and_reported(self):
        a = self.touch("UUID-A", "IMG_1.JPG")
        self.touch("UUID-A", "IMG_1.JPG.xmp")
        self.touch("_NOT_EXPORTED_do_not_delete_from_Mismatched_Metadata.txt")
        self.touch(".DS_Store")
        groups = reimport.collect_export_groups(self.root)
        self.assertEqual(groups, [[a]])

    def test_folder_without_media_is_not_a_group(self):
        self.touch("UUID-A", "notes.txt")
        self.assertEqual(reimport.collect_export_groups(self.root), [])

    def test_every_format_step_2_wrote_is_imported_including_old_phone_video(self):
        # Real library: 27 .3gp and 4 .mpg exports were silently dropped by an extension whitelist.
        a = self.touch("UUID-A", "video.3gp")
        b = self.touch("UUID-B", "clip.MPG")
        c = self.touch("UUID-C", "IMG_1.webp")
        self.assertEqual(reimport.collect_export_groups(self.root), [[a], [b], [c]])


class AlreadyImportedTests(unittest.TestCase):
    def test_keys_are_lowercase_name_and_size(self):
        photos = [SimpleNamespace(original_filename="IMG_1.JPG", original_filesize=123)]
        self.assertEqual(reimport.already_imported_keys(photos), {("img_1.jpg", 123)})

    def test_photos_without_a_filename_are_ignored(self):
        photos = [SimpleNamespace(original_filename=None, original_filesize=123)]
        self.assertEqual(reimport.already_imported_keys(photos), set())

    def test_group_is_imported_when_any_file_matches_name_and_size(self):
        sizes = {"/e/A/IMG_1.HEIC": 10, "/e/A/IMG_1.mov": 20}
        already = {("img_1.heic", 10)}
        self.assertTrue(
            reimport.group_already_imported(["/e/A/IMG_1.HEIC", "/e/A/IMG_1.mov"], already, size_of=sizes.get)
        )

    def test_same_name_but_different_size_is_a_different_photo(self):
        sizes = {"/e/B/IMG_1.JPG": 999}
        already = {("img_1.jpg", 10)}
        self.assertFalse(reimport.group_already_imported(["/e/B/IMG_1.JPG"], already, size_of=sizes.get))


if __name__ == "__main__":
    unittest.main()
