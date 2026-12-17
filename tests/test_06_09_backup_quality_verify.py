import datetime
import unittest
from types import SimpleNamespace

from tests.helpers import load_script

backup = load_script("06_backup_originals")
quality = load_script("07_compare_quality")
after = load_script("09_verify_after_deletion")


def photo(name="IMG_1.JPG", size=100, edited=False, live=False):
    return SimpleNamespace(original_filename=name, original_filesize=size, hasadjustments=edited, live_photo=live)


class BackupProblemsTest(unittest.TestCase):
    def test_complete_backup_has_no_problems(self):
        files = {"IMG_1.JPG": 100, "IMG_1.JPG.json": 5}
        self.assertEqual(backup.backup_problems(photo(), files), [])

    def test_missing_original_and_sidecar(self):
        self.assertEqual(backup.backup_problems(photo(), {}), ["original missing", "no .json sidecar"])

    def test_wrong_size_is_reported(self):
        probs = backup.backup_problems(photo(), {"IMG_1.JPG": 99, "IMG_1.JPG.json": 5})
        self.assertEqual(len(probs), 1)
        self.assertIn("99 bytes", probs[0])

    def test_edited_photo_with_only_the_edit_misses_the_original(self):
        files = {"IMG_1_edited.jpeg": 80, "IMG_1_edited.jpeg.json": 5}
        self.assertIn("original missing", backup.backup_problems(photo(edited=True), files))

    def test_edited_rendering_and_live_video_are_expected(self):
        probs = backup.backup_problems(photo(edited=True, live=True), {"IMG_1.JPG": 100, "IMG_1.JPG.json": 5})
        self.assertEqual(probs, ["edited rendering missing", "Live Photo video missing"])

    def test_names_match_across_unicode_forms_and_case(self):
        p = photo(name="Café.jpg")
        self.assertEqual(backup.backup_problems(p, {"CAFÉ.JPG": 100, "x.json": 1}), [])


def media(frames=100, duration=4.0, audio=1, offset=0.0):
    return {"frames": frames, "duration": duration, "audio_streams": audio, "av_offset": offset}


class JudgeTest(unittest.TestCase):
    def test_good_reencode_passes(self):
        self.assertEqual(quality.judge("video", media(), media(101), 0.988, True, True), (True, []))

    def test_dropped_frames_fail(self):
        ok, reasons = quality.judge("video", media(422), media(418), 0.99, True, True)
        self.assertFalse(ok)
        self.assertIn("frame count 422 -> 418", reasons)

    def test_low_ssim_fails(self):
        ok, reasons = quality.judge("video", media(), media(), 0.46, True, True)
        self.assertFalse(ok)
        self.assertTrue(reasons[0].startswith("SSIM 0.4600"))

    def test_audio_sync_drift_fails(self):
        ok, reasons = quality.judge("video", media(offset=0.11), media(offset=0.0), 0.99, True, True)
        self.assertFalse(ok)

    def test_lost_audio_fails(self):
        self.assertFalse(quality.judge("video", media(), media(audio=0), 0.99, True, True)[0])

    def test_animated_gif_fails(self):
        ok, reasons = quality.judge("converted image", media(12, 0, 0), media(1, 0, 0), 0.999, True, False)
        self.assertFalse(ok)
        self.assertIn("animated", reasons[0])

    def test_edited_photo_needs_its_untouched_original_backed_up(self):
        ok, reasons = quality.judge("edited", media(1, 0, 0), media(1, 0, 0), 1.0, False, False)
        self.assertEqual((ok, reasons), (False, ["untouched original is not in the backup"]))

    def test_missing_ssim_fails(self):
        self.assertFalse(quality.judge("converted image", media(1, 0, 0), media(1, 0, 0), None, True, False)[0])


TZ = datetime.timezone(datetime.timedelta(hours=-4))


def asset(date=None, loc=(10.0, 20.0), albums=(), favorite=False, keywords=()):
    return SimpleNamespace(date=date or datetime.datetime(2009, 1, 1, 12, tzinfo=TZ), location=loc,
                           albums=list(albums), favorite=favorite, keywords=list(keywords))


class AfterDeletionTest(unittest.TestCase):
    def test_identical_copy_has_no_differences(self):
        self.assertEqual(after.copy_differences(asset(albums=["Trip"]), asset(albums=["Trip", "Mismatched_Metadata_Fixed"])), [])

    def test_pipeline_albums_are_ignored(self):
        self.assertEqual(after.copy_differences(asset(albums=["Mismatched_Metadata", "_DELETE_originals"]), asset()), [])

    def test_each_lost_field_is_reported(self):
        src = asset(albums=["Trip"], favorite=True, keywords=["k"])
        other_tz = datetime.datetime(2009, 1, 1, 13, tzinfo=datetime.timezone(datetime.timedelta(hours=-3)))
        copy = asset(date=other_tz, loc=(None, None))
        self.assertEqual(after.copy_differences(src, copy),
                         ["date/time zone", "location", "albums", "favorite", "keywords"])

    def test_check_flags_live_originals_and_trashed_keepers(self):
        by = {"s": asset(), "k": asset()}
        probs = after.check({"s"}, set(), {"k"}, {"k"}, {"s": "k"}, by)
        self.assertEqual(len(probs), 2)
        self.assertIn("still in the library", probs[0])
        self.assertIn("KEPT", probs[1])

    def test_check_passes_after_a_clean_deletion(self):
        by = {"s": asset(), "k": asset(), "d": asset()}
        self.assertEqual(after.check({"s"}, {"d"}, {"k"}, {"s", "d"}, {"s": "k"}, by), [])


if __name__ == "__main__":
    unittest.main()
