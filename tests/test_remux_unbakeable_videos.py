import unittest
from types import SimpleNamespace

from tests.helpers import load_script

remux = load_script("02b_remux_unbakeable_videos")


class NeedsRemuxTests(unittest.TestCase):
    def video(self, name, **kw):
        base = dict(ismovie=True, original_filename=name, hasadjustments=False, ismissing=False, path=f"/lib/{name}", path_edited=None)
        base.update(kw)
        return SimpleNamespace(**base)

    def test_avi_and_mpg_videos_need_remuxing(self):
        self.assertTrue(remux.needs_remux(self.video("MVI_1.AVI")))
        self.assertTrue(remux.needs_remux(self.video("clip.mpg")))

    def test_mov_mp4_and_3gp_can_be_tagged_in_place(self):
        for name in ("a.mov", "a.MP4", "a.3gp", "a.m4v"):
            self.assertFalse(remux.needs_remux(self.video(name)), name)

    def test_images_are_never_remuxed(self):
        self.assertFalse(remux.needs_remux(self.video("x.bmp", ismovie=False)))

    def test_an_edited_avi_uses_its_rendered_mov_and_needs_no_remux(self):
        # Photos renders edits of any video as a .mov, which exiftool can write.
        self.assertFalse(remux.needs_remux(self.video("MVI_1.AVI", hasadjustments=True, path_edited="/lib/render.mov")))


class FfmpegArgsTests(unittest.TestCase):
    def test_mov_compatible_streams_are_copied_without_reencoding(self):
        self.assertEqual(remux.ffmpeg_args("mjpeg", "pcm_s16le"), ["-c:v", "copy", "-c:a", "copy"])
        self.assertEqual(remux.ffmpeg_args("dvvideo", "pcm_s16le"), ["-c:v", "copy", "-c:a", "copy"])

    def test_incompatible_video_is_reencoded_to_h264(self):
        args = remux.ffmpeg_args("mpeg1video", "pcm_s16le")
        self.assertIn("libx264", args)
        self.assertEqual(args[-2:], ["-c:a", "copy"])

    def test_incompatible_audio_is_reencoded_to_aac(self):
        args = remux.ffmpeg_args("mjpeg", "mp2")
        self.assertEqual(args[:2], ["-c:v", "copy"])
        self.assertIn("aac", args)

    def test_silent_video_gets_no_audio_track(self):
        self.assertEqual(remux.ffmpeg_args("mjpeg", None), ["-c:v", "copy", "-an"])


REPORT = """These photos from the source album were NOT successfully exported/baked.
Do not delete them from the 'Mismatched_Metadata' album until resolved,
or you will lose their manually-edited metadata permanently.
Their export folders were removed so Step 3 won't re-import un-baked files.

Skipped (not downloaded from iCloud):
  IMG_9.HEIC (UUID: SKIP-1)

Failed during export/bake:
  MVI_1.AVI (UUID: AVI-1)
      metadata cannot be written into this file format - MVI_1.AVI: Unsupported file type
  Caro.jpg (UUID: JPG-1)
      exiftool error - Caro.jpg: Bad MakerNotes
  clip.mpg (UUID: MPG-1)
      metadata cannot be written into this file format - clip.mpg: Unsupported file type
"""


class RemoveFromReportTests(unittest.TestCase):
    def test_fixed_entries_are_dropped_and_everything_else_kept(self):
        out = remux.remove_from_report(REPORT, {"AVI-1", "MPG-1"})
        self.assertNotIn("AVI-1", out)
        self.assertNotIn("MPG-1", out)
        self.assertNotIn("Unsupported file type", out)
        self.assertIn("Caro.jpg (UUID: JPG-1)", out)
        self.assertIn("      exiftool error - Caro.jpg: Bad MakerNotes", out)
        self.assertIn("IMG_9.HEIC (UUID: SKIP-1)", out)
        self.assertTrue(out.startswith("These photos from the source album"))

    def test_report_with_nothing_left_is_none_so_it_gets_deleted(self):
        self.assertIsNone(remux.remove_from_report(REPORT, {"AVI-1", "MPG-1", "JPG-1", "SKIP-1"}))

    def test_unrelated_uuids_change_nothing(self):
        self.assertEqual(remux.remove_from_report(REPORT, {"NOPE"}), REPORT)


if __name__ == "__main__":
    unittest.main()
