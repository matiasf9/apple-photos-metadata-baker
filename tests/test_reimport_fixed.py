import unittest

from tests.helpers import load_script

reimport = load_script("03_reimport_fixed")


class ChunkImportFilesTests(unittest.TestCase):
    def test_live_photo_pair_is_never_split_across_chunks(self):
        files = ["/e/a.heic", "/e/a.mov", "/e/b.heic", "/e/b.mov", "/e/c.jpg"]
        chunks = reimport.chunk_import_files(files, chunk_size=3)
        self.assertEqual(
            chunks,
            [["/e/a.heic", "/e/a.mov"], ["/e/b.heic", "/e/b.mov", "/e/c.jpg"]],
        )

    def test_unrelated_files_fill_chunks_to_size(self):
        files = [f"/e/{n}.jpg" for n in "abcde"]
        chunks = reimport.chunk_import_files(files, chunk_size=2)
        self.assertEqual([len(c) for c in chunks], [2, 2, 1])

    def test_pairing_ignores_case_of_stem_and_extension(self):
        files = ["/e/Img_1.HEIC", "/e/IMG_1.mov", "/e/z.jpg"]
        chunks = reimport.chunk_import_files(files, chunk_size=2)
        self.assertEqual(chunks[0], ["/e/Img_1.HEIC", "/e/IMG_1.mov"])

    def test_order_is_deterministic_regardless_of_input_order(self):
        shuffled = ["/e/b.mov", "/e/c.jpg", "/e/a.mov", "/e/b.heic", "/e/a.heic"]
        chunks = reimport.chunk_import_files(shuffled, chunk_size=10)
        self.assertEqual(chunks, [["/e/a.heic", "/e/a.mov", "/e/b.heic", "/e/b.mov", "/e/c.jpg"]])

    def test_empty_input_gives_no_chunks(self):
        self.assertEqual(reimport.chunk_import_files([], chunk_size=20), [])




class FilesNotYetImportedTests(unittest.TestCase):
    def test_keeps_files_that_are_not_in_the_album_yet(self):
        result = reimport.files_not_yet_imported(["/e/a.jpg", "/e/b.jpg"], already_imported={"a.jpg"})
        self.assertEqual(result, ["/e/b.jpg"])

    def test_drops_live_photo_video_when_its_still_was_already_imported(self):
        # Photos folds the .mov into the still's asset, so only "a.heic" shows up as an
        # original_filename in the album; the .mov must still be treated as imported.
        result = reimport.files_not_yet_imported(["/e/a.heic", "/e/a.mov", "/e/b.heic"], already_imported={"a.heic"})
        self.assertEqual(result, ["/e/b.heic"])

    def test_matching_ignores_case(self):
        result = reimport.files_not_yet_imported(["/e/IMG_1.JPG"], already_imported={"img_1.jpg"})
        self.assertEqual(result, [])

if __name__ == "__main__":
    unittest.main()
