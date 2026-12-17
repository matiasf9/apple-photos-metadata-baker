import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from tests.helpers import load_script

step4 = load_script("05_carry_over_library_info")


def photo(uuid, name="a.jpg", size=10, favorite=False, keywords=None, title=None, description=None):
    return SimpleNamespace(uuid=uuid, original_filename=name, original_filesize=size, favorite=favorite,
                           keywords=keywords or [], title=title, description=description)


class PairingTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def export(self, uuid, name, size):
        (self.root / uuid).mkdir()
        (self.root / uuid / name).write_bytes(b"x" * size)

    def test_pairs_by_filename_and_size_ignoring_case_and_unicode_form(self):
        self.export("S1", "Cafe\u0301.jpg", 5)  # NFD on disk
        pairs, problems = step4.pair_sources_with_copies(
            self.root, {"S1": photo("S1")}, [photo("K1", "CAF\u00c9.JPG", 5), photo("K2", "caf\u00e9.jpg", 6)])
        self.assertEqual(pairs, {"S1": "K1"})
        self.assertEqual(problems, [])

    def test_missing_folder_or_ambiguous_match_is_a_problem(self):
        self.export("S2", "b.jpg", 3)
        pairs, problems = step4.pair_sources_with_copies(
            self.root, {"S1": photo("S1"), "S2": photo("S2")}, [photo("K1", "b.jpg", 3), photo("K2", "b.jpg", 3)])
        self.assertEqual(pairs, {})
        self.assertEqual(len(problems), 2)

    def test_one_copy_matching_two_originals_is_a_problem(self):
        self.export("S1", "b.jpg", 3)
        self.export("S2", "b.jpg", 3)
        _, problems = step4.pair_sources_with_copies(
            self.root, {"S1": photo("S1"), "S2": photo("S2")}, [photo("K1", "b.jpg", 3)])
        self.assertTrue(any("matched 2" in p for p in problems))


class PipelineAlbumTest(unittest.TestCase):
    def test_staging_and_temp_albums_are_never_carried_over(self):
        for title in ("_DELETE_originals", "_REVIEW_quality", "_DELETE_discarded_copies", "Mismatched_Metadata",
                      "photoscript_20260921232634_RIUKwwlnka"):
            self.assertTrue(step4.is_pipeline_album(title), title)
        self.assertFalse(step4.is_pipeline_album("Summer 2009"))


class ChangesTest(unittest.TestCase):
    def test_nothing_to_do(self):
        self.assertEqual(step4.changes_needed(photo("S"), photo("K"), set(), set()), {})

    def test_adds_missing_albums_favorite_and_merges_keywords(self):
        c = step4.changes_needed(photo("S", favorite=True, keywords=["a", "b"]), photo("K", keywords=["c"]),
                                 {"A1", "A2"}, {"A2"})
        self.assertEqual(c, {"albums": ["A1"], "favorite": True, "keywords": ["a", "b", "c"]})

    def test_never_removes_favorite(self):
        self.assertEqual(step4.changes_needed(photo("S"), photo("K", favorite=True), set(), set()), {})

    def test_text_copied_only_when_original_has_real_text(self):
        self.assertEqual(step4.changes_needed(photo("S", description="   "), photo("K", description="OLYMPUS DIGITAL CAMERA"),
                                              set(), set()), {})
        self.assertEqual(step4.changes_needed(photo("S", description="  "), photo("K", description=" "), set(), set()), {})
        self.assertEqual(step4.changes_needed(photo("S", title="Playa", description="Con papá"), photo("K"), set(), set()),
                         {"title": "Playa", "description": "Con papá"})


if __name__ == "__main__":
    unittest.main()
