import unittest
from types import SimpleNamespace

from tests.helpers import load_script

step5 = load_script("08_stage_deletion")


def src(uuid, name, edited=False):
    return SimpleNamespace(uuid=uuid, original_filename=name, hasadjustments=edited)


class SplitTest(unittest.TestCase):
    def test_lossy_conversions_and_edits_go_to_review(self):
        delete, review = step5.split_sources([
            src("a", "IMG.JPG"), src("b", "clip.AVI"), src("c", "MOV1.3gp"), src("d", "x.MPG"),
            src("e", "s.bmp"), src("f", "g.GIF"), src("g", "IMG2.jpg", edited=True), src("h", "v.mov"),
        ])
        self.assertEqual(delete, ["a", "b", "h"])
        self.assertEqual(review, ["c", "d", "e", "f", "g"])


    def test_copies_that_passed_the_quality_check_are_staged_for_deletion(self):
        delete, review = step5.split_sources([src("a", "IMG.JPG"), src("c", "MOV1.3gp"), src("g", "x.jpg", edited=True)],
                                             quality_passed={"c"})
        self.assertEqual((delete, review), (["a", "c"], ["g"]))

    def test_passed_uuids_reads_the_report(self):
        report = {"items": {"c": {"pass": True}, "g": {"pass": False, "reasons": ["ssim"]}}}
        self.assertEqual(step5.passed_uuids(report), {"c"})

    def test_stale_copies_are_fixed_album_members_that_are_not_keepers(self):
        self.assertEqual(step5.stale_copies({"k1", "k2", "old", "d1"}, {"k1", "k2"}, {"d1"}), ["old"])


class CheckTest(unittest.TestCase):
    def ok(self, **kw):
        args = dict(delete=["s1"], review=["s2"], discards=["d1"], sources=["s1", "s2"],
                    keepers=["k1", "k2"], pairs={"s1": "k1", "s2": "k2"})
        args.update(kw)
        return step5.check_staging(**args)

    def test_clean_state_passes(self):
        self.assertEqual(self.ok(), [])

    def test_keeper_in_discards_fails(self):
        self.assertTrue(self.ok(discards=["d1", "k1"]))

    def test_original_in_discards_fails(self):
        self.assertTrue(self.ok(discards=["s1"]))

    def test_keeper_staged_for_deletion_fails(self):
        self.assertTrue(self.ok(delete=["s1", "k1"]))

    def test_must_cover_exactly_the_sources(self):
        self.assertTrue(self.ok(review=[]))

    def test_unpaired_original_fails(self):
        self.assertTrue(self.ok(pairs={"s2": "k2"}))


if __name__ == "__main__":
    unittest.main()
