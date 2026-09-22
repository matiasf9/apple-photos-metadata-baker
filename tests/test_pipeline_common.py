import unittest
from types import SimpleNamespace

import pipeline_common as common


def photo(name, uuid):
    return SimpleNamespace(original_filename=name, uuid=uuid)


class ReportRoundTripTests(unittest.TestCase):
    def test_writer_and_parser_agree(self):
        text = common.format_report(
            album="Mismatched_Metadata",
            skipped=[photo("IMG_9.HEIC", "SKIP-1")],
            failed=[(photo("MVI_1.AVI", "AVI-1"), ["metadata cannot be written into this file format - x"]),
                    (photo("Caro.jpg", "JPG-1"), ["exiftool error - Bad MakerNotes", "second problem"])],
        )
        self.assertIn("'Mismatched_Metadata'", text)
        after = common.remove_from_report(text, {"AVI-1"})
        self.assertNotIn("AVI-1", after)
        self.assertIn("IMG_9.HEIC (UUID: SKIP-1)", after)
        self.assertIn("Caro.jpg (UUID: JPG-1)", after)
        self.assertIn("      second problem", after)
        self.assertIsNone(common.remove_from_report(after, {"JPG-1", "SKIP-1"}))

    def test_report_lists_every_problem_under_its_photo(self):
        text = common.format_report(album="A", skipped=[], failed=[(photo("a.jpg", "U1"), ["p1", "p2"])])
        self.assertIn("  a.jpg (UUID: U1)\n      p1\n      p2\n", text)


if __name__ == "__main__":
    unittest.main()
