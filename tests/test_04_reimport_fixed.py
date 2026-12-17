import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from tests.helpers import load_script

reimport = load_script("04_reimport_fixed")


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

    def test_keys_normalize_unicode_so_nfd_and_nfc_spellings_match(self):
        # Photos stores imported filenames in NFD; the export on disk is NFC. Without this,
        # every accented filename was re-imported on a re-run (58 duplicates on a real library).
        import unicodedata
        nfd = unicodedata.normalize("NFD", "avión (14).jpg")
        photos = [SimpleNamespace(original_filename=nfd, original_filesize=5)]
        self.assertEqual(reimport.already_imported_keys(photos), {("avión (14).jpg", 5)})
        self.assertTrue(reimport.group_already_imported(["/e/A/avión (14).jpg"], {("avión (14).jpg", 5)}, size_of=lambda p: 5))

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




class FakePhotos:
    """Mimics Photos.app's AppleScript import: returns the filenames it actually imported,
    which may silently be fewer than asked. A Live Photo's .mov never comes back on its own -
    Photos folds it into the still's asset."""
    def __init__(self, reject_always=(), reject_first_batch_containing=()):
        self.reject_always = set(reject_always)
        self.reject_once = set(reject_first_batch_containing)
        self.calls = []
        self.imported = []

    def import_batch(self, paths):
        names = [Path(p).name for p in paths]
        self.calls.append(names)
        if self.reject_once.intersection(names):
            self.reject_once -= set(names)
            return []  # whole batch rejected, "Unknown error"
        ok = [n for n in names if n not in self.reject_always and not n.lower().endswith(".mov")]
        self.imported += ok
        return ok


class ImportVerifiedTests(unittest.TestCase):
    def test_everything_imports_in_batches(self):
        photos = FakePhotos()
        groups = [["/e/A/a.jpg"], ["/e/B/b.jpg"], ["/e/C/c.jpg"]]
        not_imported = reimport.import_verified(groups, photos.import_batch, chunk_size=2, sleep=lambda s: None, log=lambda m: None)
        self.assertEqual(not_imported, [])
        self.assertEqual(photos.imported, ["a.jpg", "b.jpg", "c.jpg"])
        self.assertEqual([len(c) for c in photos.calls], [2, 1])

    def test_a_rejected_batch_is_retried_one_group_at_a_time(self):
        photos = FakePhotos(reject_first_batch_containing={"a.jpg"})
        groups = [["/e/A/a.jpg"], ["/e/B/b.jpg"]]
        not_imported = reimport.import_verified(groups, photos.import_batch, chunk_size=2, sleep=lambda s: None, log=lambda m: None)
        self.assertEqual(not_imported, [])
        self.assertEqual(sorted(photos.imported), ["a.jpg", "b.jpg"])

    def test_a_group_photos_keeps_refusing_is_reported(self):
        photos = FakePhotos(reject_always={"bad.jpg"})
        groups = [["/e/A/a.jpg"], ["/e/B/bad.jpg"]]
        not_imported = reimport.import_verified(groups, photos.import_batch, chunk_size=5, sleep=lambda s: None, log=lambda m: None)
        self.assertEqual(not_imported, [["/e/B/bad.jpg"]])
        self.assertEqual(photos.imported, ["a.jpg"])

    def test_live_photo_counts_as_imported_when_only_its_still_comes_back(self):
        photos = FakePhotos()
        groups = [["/e/A/IMG_1.HEIC", "/e/A/IMG_1.mov"]]
        not_imported = reimport.import_verified(groups, photos.import_batch, chunk_size=5, sleep=lambda s: None, log=lambda m: None)
        self.assertEqual(not_imported, [])
        self.assertEqual(len(photos.calls), 1)

    def test_filename_match_ignores_unicode_normalization_and_case(self):
        import unicodedata
        nfd = unicodedata.normalize("NFD", "Señal.JPG")
        photos = FakePhotos()
        photos.import_batch = lambda paths: [unicodedata.normalize("NFC", "señal.jpg")]
        not_imported = reimport.import_verified([[f"/e/A/{nfd}"]], photos.import_batch, chunk_size=5, sleep=lambda s: None, log=lambda m: None)
        self.assertEqual(not_imported, [])

    def test_pauses_before_retrying_a_failed_batch(self):
        photos = FakePhotos(reject_first_batch_containing={"a.jpg"})
        slept = []
        reimport.import_verified([["/e/A/a.jpg"]], photos.import_batch, chunk_size=5, sleep=slept.append, log=lambda m: None)
        self.assertTrue(slept and slept[0] > 0)

    def test_retries_escalate_when_photos_keeps_rejecting_under_load(self):
        # Real library: ~9% of batches came back empty while Photos was busy; a single 10s
        # retry was not always enough, but the same files imported fine once Photos was idle.
        class Flaky(FakePhotos):
            def __init__(self): super().__init__(); self.failures_left = 2
            def import_batch(self, paths):
                if self.failures_left: self.failures_left -= 1; self.calls.append([Path(p).name for p in paths]); return []
                return super().import_batch(paths)
        photos = Flaky(); slept = []
        not_imported = reimport.import_verified([["/e/A/a.jpg"]], photos.import_batch, chunk_size=5, sleep=slept.append, log=lambda m: None, retry_pauses=(1, 5, 20), batch_pause=0)
        self.assertEqual(not_imported, [])
        self.assertEqual(slept, [1, 5])

    def test_gives_up_after_the_last_retry_pause(self):
        photos = FakePhotos(reject_always={"bad.jpg"}); slept = []
        not_imported = reimport.import_verified([["/e/A/bad.jpg"]], photos.import_batch, chunk_size=5, sleep=slept.append, log=lambda m: None, retry_pauses=(1, 5), batch_pause=0)
        self.assertEqual(not_imported, [["/e/A/bad.jpg"]])
        self.assertEqual(slept, [1, 5])

    def test_photos_is_restarted_when_a_batch_is_rejected_before_retrying(self):
        # Real library: three runs in a row, Photos started refusing every import at ~1,760
        # imports into its process lifetime; the same files imported fine right after a
        # relaunch. So a rejection triggers a restart before the one-by-one retries.
        class DeadUntilRestarted(FakePhotos):
            def __init__(self): super().__init__(); self.dead = True; self.restarts = 0
            def import_batch(self, paths):
                self.calls.append([Path(p).name for p in paths])
                return [] if self.dead else super().import_batch(paths)
            def restart(self): self.dead = False; self.restarts += 1
        photos = DeadUntilRestarted()
        not_imported = reimport.import_verified([["/e/A/a.jpg"], ["/e/B/b.jpg"]], photos.import_batch, chunk_size=5,
                                                sleep=lambda s: None, log=lambda m: None, restart_photos=photos.restart, batch_pause=0)
        self.assertEqual(not_imported, [])
        self.assertEqual(photos.restarts, 1)
        self.assertEqual(sorted(photos.imported), ["a.jpg", "b.jpg"])

    def test_photos_is_restarted_proactively_every_n_files(self):
        photos = FakePhotos(); restarts = []
        groups = [[f"/e/{n}/{n}.jpg"] for n in "abcdefg"]
        reimport.import_verified(groups, photos.import_batch, chunk_size=2, sleep=lambda s: None, log=lambda m: None,
                                 restart_photos=lambda: restarts.append(1), restart_every=4, batch_pause=0)
        self.assertEqual(len(restarts), 1)  # after 4 files, not again before the end
        self.assertEqual(len(photos.imported), 7)

    def test_pauses_briefly_between_successful_batches_to_let_photos_keep_up(self):
        photos = FakePhotos(); slept = []
        reimport.import_verified([["/e/A/a.jpg"], ["/e/B/b.jpg"]], photos.import_batch, chunk_size=1, sleep=slept.append, log=lambda m: None, batch_pause=2)
        self.assertEqual(slept, [2, 2])

if __name__ == "__main__":
    unittest.main()
