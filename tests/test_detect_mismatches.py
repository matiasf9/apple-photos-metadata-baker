import datetime
import unittest
from types import SimpleNamespace

from tests.helpers import load_script

detect = load_script("01_detect_mismatches")

UTC = datetime.timezone.utc
MINUS3 = datetime.timezone(datetime.timedelta(hours=-3))


def dt(hour, minute=0, second=0, tz=UTC):
    return datetime.datetime(2024, 6, 1, hour, minute, second, tzinfo=tz)


class ClassifyDateChangeTests(unittest.TestCase):
    def test_identical_dates_are_not_a_change(self):
        self.assertIsNone(detect.classify_date_change(dt(12), dt(12)))

    def test_missing_either_date_is_not_a_change(self):
        self.assertIsNone(detect.classify_date_change(None, dt(12)))
        self.assertIsNone(detect.classify_date_change(dt(12), None))

    def test_displayed_time_moved_more_than_threshold_is_a_mismatch(self):
        self.assertEqual(detect.classify_date_change(dt(15), dt(12)), "mismatch")

    def test_displayed_time_within_threshold_is_not_a_change(self):
        self.assertIsNone(detect.classify_date_change(dt(12, 0, 30), dt(12)))

    def test_same_instant_with_different_displayed_time_is_a_reinterpretation(self):
        # Photos stored the identical moment but with a +00:00 offset, so it *displays* 15:00
        # while the original file says 12:00 -03:00. Not a manual edit (seen on a real library
        # as a UTC fallback), so it must not be treated as a date change.
        self.assertEqual(
            detect.classify_date_change(dt(15, tz=UTC), dt(12, tz=MINUS3)), "same_instant"
        )

    def test_same_wall_clock_with_different_offset_is_timezone_only(self):
        # Same displayed 12:00, but Photos recorded UTC-3 while the original EXIF said UTC.
        self.assertEqual(
            detect.classify_date_change(dt(12, tz=MINUS3), dt(12, tz=UTC)), "tz_only"
        )


class OriginalGpsTests(unittest.TestCase):
    def test_reads_original_coordinates_from_exif_info(self):
        photo = SimpleNamespace(exif_info=SimpleNamespace(latitude=40.4168, longitude=-3.7038))
        self.assertEqual(detect.original_gps(photo), (40.4168, -3.7038))

    def test_no_exif_snapshot_means_unknown_not_no_location(self):
        # Without a ZEXTENDEDATTRIBUTES row we can't tell "no GPS" from "not recorded", so the
        # caller must skip the comparison instead of flagging a location as manually added.
        photo = SimpleNamespace(exif_info=None)
        self.assertIsNone(detect.original_gps(photo))

    def test_null_coordinates_in_snapshot_mean_original_had_no_location(self):
        photo = SimpleNamespace(exif_info=SimpleNamespace(latitude=None, longitude=None))
        self.assertEqual(detect.original_gps(photo), (None, None))

    def test_photos_minus_180_sentinel_means_no_location(self):
        photo = SimpleNamespace(exif_info=SimpleNamespace(latitude=-180.0, longitude=-180.0))
        self.assertEqual(detect.original_gps(photo), (None, None))

    def test_partial_coordinates_mean_no_location(self):
        photo = SimpleNamespace(exif_info=SimpleNamespace(latitude=40.4168, longitude=None))
        self.assertEqual(detect.original_gps(photo), (None, None))


class LocationMismatchTests(unittest.TestCase):
    def test_no_location_anywhere_is_not_a_mismatch(self):
        self.assertFalse(detect.is_location_mismatch(None, None, None, None))

    def test_location_added_in_photos_is_a_mismatch(self):
        self.assertTrue(detect.is_location_mismatch(40.0, -3.0, None, None))

    def test_location_moved_beyond_tolerance_is_a_mismatch(self):
        self.assertTrue(detect.is_location_mismatch(40.0, -3.0, 40.0, -3.01))

    def test_location_within_tolerance_is_not_a_mismatch(self):
        self.assertFalse(detect.is_location_mismatch(40.00001, -3.0, 40.0, -3.0))

    def test_location_precision_noise_of_about_100m_is_not_a_mismatch(self):
        # Real library: 16 photos whose DB location sat 66-128 m from the file's GPS, all
        # rounding/precision differences rather than someone dragging a pin.
        self.assertFalse(detect.is_location_mismatch(40.001, -3.0, 40.0, -3.0))

    def test_location_moved_half_a_kilometre_is_a_mismatch(self):
        self.assertTrue(detect.is_location_mismatch(40.005, -3.0, 40.0, -3.0))

    def test_longitude_tolerance_scales_with_latitude(self):
        # 0.003 deg of longitude is ~333 m at the equator (a move) but only ~167 m at 60 N
        # (precision noise): the tolerance is a distance, not a raw degree count.
        self.assertTrue(detect.is_location_mismatch(0.0, 10.003, 0.0, 10.0))
        self.assertFalse(detect.is_location_mismatch(60.0, 10.003, 60.0, 10.0))


if __name__ == "__main__":
    unittest.main()
