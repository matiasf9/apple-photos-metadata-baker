import datetime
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


class VideoCreationDateArgsTests(unittest.TestCase):
    """Photos reads a video's timezone from Keys:CreationDate. Old QuickTime files (iPhone 4
    era) have no Keys atom at all, so Photos fell back to the Mac's timezone on import."""

    def video(self, dt):
        return SimpleNamespace(ismovie=True, date=dt)

    def test_writes_keys_creationdate_with_the_photos_offset(self):
        dt = datetime.datetime(2011, 7, 10, 17, 0, 4, tzinfo=datetime.timezone(datetime.timedelta(hours=-4)))
        self.assertEqual(
            common.video_creationdate_args(self.video(dt)),
            ["-Keys:CreationDate=2011:07:10 17:00:04-04:00"],
        )

    def test_positive_offset_is_formatted_with_a_plus(self):
        dt = datetime.datetime(2012, 3, 4, 9, 30, 0, tzinfo=datetime.timezone(datetime.timedelta(hours=2)))
        self.assertEqual(common.video_creationdate_args(self.video(dt)), ["-Keys:CreationDate=2012:03:04 09:30:00+02:00"])

    def test_stills_get_no_quicktime_tag(self):
        dt = datetime.datetime(2012, 3, 4, 9, 30, tzinfo=datetime.timezone.utc)
        self.assertEqual(common.video_creationdate_args(SimpleNamespace(ismovie=False, date=dt)), [])

    def test_video_without_a_date_gets_nothing(self):
        self.assertEqual(common.video_creationdate_args(self.video(None)), [])
