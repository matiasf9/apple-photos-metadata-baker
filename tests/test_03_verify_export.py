import datetime
import unittest
from types import SimpleNamespace

from tests.helpers import load_script

verify = load_script("03_verify_export")

MINUS3 = datetime.timezone(datetime.timedelta(hours=-3))


def photo(**kw):
    base = dict(ismovie=False, date=datetime.datetime(2010, 1, 10, 7, 22, 45, tzinfo=MINUS3), latitude=-29.2471, longitude=-71.4677)
    base.update(kw)
    return SimpleNamespace(**base)


class ComparePhotoTests(unittest.TestCase):
    def test_matching_photo_has_no_problems(self):
        tags = {"DateTimeOriginal": "2010:01:10 07:22:45", "OffsetTimeOriginal": "-03:00", "GPSLatitude": -29.2471, "GPSLongitude": -71.4677}
        self.assertEqual(verify.compare(photo(), tags), [])

    def test_wrong_wall_clock_is_reported(self):
        tags = {"DateTimeOriginal": "2010:01:10 10:22:45", "OffsetTimeOriginal": "-03:00", "GPSLatitude": -29.2471, "GPSLongitude": -71.4677}
        self.assertTrue(any("DateTimeOriginal" in p for p in verify.compare(photo(), tags)))

    def test_wrong_offset_is_reported(self):
        tags = {"DateTimeOriginal": "2010:01:10 07:22:45", "OffsetTimeOriginal": "+00:00", "GPSLatitude": -29.2471, "GPSLongitude": -71.4677}
        self.assertTrue(any("OffsetTimeOriginal" in p for p in verify.compare(photo(), tags)))

    def test_missing_gps_is_reported_when_photos_has_a_location(self):
        tags = {"DateTimeOriginal": "2010:01:10 07:22:45", "OffsetTimeOriginal": "-03:00"}
        self.assertTrue(any("GPS" in p for p in verify.compare(photo(), tags)))

    def test_no_location_in_photos_and_none_in_file_is_fine(self):
        tags = {"DateTimeOriginal": "2010:01:10 07:22:45", "OffsetTimeOriginal": "-03:00"}
        self.assertEqual(verify.compare(photo(latitude=None, longitude=None), tags), [])

    def test_unparseable_date_is_reported(self):
        tags = {"DateTimeOriginal": "0000:00:00 00:00:00", "OffsetTimeOriginal": "-03:00", "GPSLatitude": -29.2471, "GPSLongitude": -71.4677}
        self.assertTrue(any("DateTimeOriginal" in p for p in verify.compare(photo(), tags)))


class CompetingXmpDateTests(unittest.TestCase):
    """A leftover XMP date outranks EXIF on import, so the file must carry only one date."""

    def test_xmp_date_alongside_correct_exif_is_a_problem(self):
        tags = {"DateTimeOriginal": "2010:01:10 07:22:45", "OffsetTimeOriginal": "-03:00",
                "GPSLatitude": -29.2471, "GPSLongitude": -71.4677,
                "XMP-exif:DateTimeOriginal": "2010:01:10 10:22:45Z"}
        problems = verify.compare(photo(), tags)
        self.assertTrue(any("XMP" in p for p in problems), problems)

    def test_every_competing_xmp_date_tag_is_detected(self):
        for tag in ("XMP-exif:DateTimeOriginal", "XMP-exif:DateTimeDigitized",
                    "XMP-xmp:CreateDate", "XMP-xmp:ModifyDate", "XMP-photoshop:DateCreated"):
            tags = {"DateTimeOriginal": "2010:01:10 07:22:45", "OffsetTimeOriginal": "-03:00",
                    "GPSLatitude": -29.2471, "GPSLongitude": -71.4677, tag: "2001:01:01 00:00:00"}
            self.assertTrue(any("XMP" in p for p in verify.compare(photo(), tags)), tag)

    def test_file_without_xmp_dates_is_fine(self):
        tags = {"DateTimeOriginal": "2010:01:10 07:22:45", "OffsetTimeOriginal": "-03:00",
                "GPSLatitude": -29.2471, "GPSLongitude": -71.4677}
        self.assertEqual(verify.compare(photo(), tags), [])


class CompareVideoTests(unittest.TestCase):
    def test_video_create_date_is_compared_in_utc(self):
        # 07:22:45 at -03:00 is 10:22:45 UTC, which is what QuickTime:CreateDate holds.
        tags = {"QuickTime:CreateDate": "2010:01:10 10:22:45", "Keys:CreationDate": "2010:01:10 07:22:45-03:00",
                "GPSLatitude": -29.2471, "GPSLongitude": -71.4677}
        self.assertEqual(verify.compare(photo(ismovie=True), tags), [])

    def test_video_with_local_time_in_create_date_is_reported(self):
        tags = {"QuickTime:CreateDate": "2010:01:10 07:22:45", "Keys:CreationDate": "2010:01:10 07:22:45-03:00",
                "GPSLatitude": -29.2471, "GPSLongitude": -71.4677}
        self.assertTrue(any("CreateDate" in p for p in verify.compare(photo(ismovie=True), tags)))

    def test_video_gps_can_come_from_keys_gpscoordinates(self):
        tags = {"QuickTime:CreateDate": "2010:01:10 10:22:45", "Keys:CreationDate": "2010:01:10 07:22:45-03:00",
                "GPSCoordinates": "-29.2471 -71.4677 0"}
        self.assertEqual(verify.compare(photo(ismovie=True), tags), [])


class MainFileTests(unittest.TestCase):
    def test_still_is_the_main_file_of_a_live_photo_folder(self):
        self.assertEqual(verify.main_file(["/e/IMG_1.JPG", "/e/IMG_1.mov"], is_video=False), "/e/IMG_1.JPG")

    def test_video_is_the_main_file_of_a_video_folder(self):
        self.assertEqual(verify.main_file(["/e/clip.mov"], is_video=True), "/e/clip.mov")

    def test_jpeg_is_the_main_file_of_a_raw_plus_jpeg_pair(self):
        # Step 2 exports RAW companions next to the JPEG (raw_photo=True); Photos treats the
        # JPEG as the primary, so that's the file whose tags are checked.
        self.assertEqual(verify.main_file(["/e/IMG_1.CR2", "/e/IMG_1.JPG"], is_video=False), "/e/IMG_1.JPG")
        self.assertEqual(verify.main_file(["/e/IMG_2.NEF", "/e/IMG_2.jpg", "/e/IMG_2.mov"], is_video=False), "/e/IMG_2.jpg")

    def test_raw_only_folder_uses_the_raw(self):
        self.assertEqual(verify.main_file(["/e/IMG_1.DNG"], is_video=False), "/e/IMG_1.DNG")

    def test_ambiguous_folder_is_none(self):
        self.assertIsNone(verify.main_file(["/e/a.JPG", "/e/b.JPG"], is_video=False))
        self.assertIsNone(verify.main_file([], is_video=False))


if __name__ == "__main__":
    unittest.main()


class VideoTimezoneTagTests(unittest.TestCase):
    """A video with no Keys:CreationDate imports showing the Mac's timezone, not its own."""

    def video(self):
        return photo(ismovie=True)

    def test_missing_keys_creationdate_is_a_problem(self):
        tags = {"QuickTime:CreateDate": "2010:01:10 10:22:45", "GPSLatitude": -29.2471, "GPSLongitude": -71.4677}
        self.assertTrue(any("CreationDate" in p for p in verify.compare(self.video(), tags)))

    def test_keys_creationdate_with_the_wrong_offset_is_a_problem(self):
        tags = {"QuickTime:CreateDate": "2010:01:10 10:22:45", "Keys:CreationDate": "2010:01:10 10:22:45+00:00",
                "GPSLatitude": -29.2471, "GPSLongitude": -71.4677}
        self.assertTrue(any("CreationDate" in p for p in verify.compare(self.video(), tags)))

    def test_matching_keys_creationdate_is_fine(self):
        tags = {"QuickTime:CreateDate": "2010:01:10 10:22:45", "Keys:CreationDate": "2010:01:10 07:22:45-03:00",
                "GPSLatitude": -29.2471, "GPSLongitude": -71.4677}
        self.assertEqual(verify.compare(self.video(), tags), [])

    def test_stills_are_not_asked_for_a_quicktime_tag(self):
        tags = {"DateTimeOriginal": "2010:01:10 07:22:45", "OffsetTimeOriginal": "-03:00",
                "GPSLatitude": -29.2471, "GPSLongitude": -71.4677}
        self.assertEqual(verify.compare(photo(), tags), [])


class NormalizeTagsTests(unittest.TestCase):
    """exiftool -j drops group prefixes, so group-qualified lookups silently saw None.
    The verifier now reads with -G1 and normalizes those keys."""

    def test_group_qualified_keys_are_kept_as_is(self):
        out = verify.normalize_tags({"Keys:CreationDate": "2011:07:10 17:00:04-04:00"})
        self.assertEqual(out["Keys:CreationDate"], "2011:07:10 17:00:04-04:00")

    def test_exif_group_names_are_mapped_to_bare_tag_names(self):
        out = verify.normalize_tags({"ExifIFD:DateTimeOriginal": "2010:01:10 07:22:45",
                                     "ExifIFD:OffsetTimeOriginal": "-03:00"})
        self.assertEqual(out["DateTimeOriginal"], "2010:01:10 07:22:45")
        self.assertEqual(out["OffsetTimeOriginal"], "-03:00")

    def test_an_xmp_date_does_not_overwrite_the_exif_one(self):
        out = verify.normalize_tags({"ExifIFD:DateTimeOriginal": "2010:01:10 07:22:45",
                                     "XMP-exif:DateTimeOriginal": "2001:01:01 00:00:00"})
        self.assertEqual(out["DateTimeOriginal"], "2010:01:10 07:22:45")
        self.assertEqual(out["XMP-exif:DateTimeOriginal"], "2001:01:01 00:00:00")

    def test_composite_gps_is_available_unqualified(self):
        out = verify.normalize_tags({"Composite:GPSLatitude": -29.2471, "Composite:GPSLongitude": -71.4677})
        self.assertEqual((out["GPSLatitude"], out["GPSLongitude"]), (-29.2471, -71.4677))

    def test_sourcefile_is_preserved(self):
        self.assertEqual(verify.normalize_tags({"SourceFile": "/e/a.jpg"})["SourceFile"], "/e/a.jpg")
