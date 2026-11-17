import unittest

from ytauto import formatting as fmt
from ytauto.config import DEFAULTS

TITLE_CFG = DEFAULTS["title"]


class TitleTests(unittest.TestCase):
    def test_with_location(self):
        self.assertEqual(
            fmt.build_title(TITLE_CFG, "SB 1.2.1", "happiness of soul", "St. Louis", "Oct 3 2026"),
            "SB 1.2.1 happiness of soul, St. Louis, Oct 3 2026",
        )

    def test_without_location(self):
        self.assertEqual(
            fmt.build_title(TITLE_CFG, "BG 2.13", "the eternal soul", None, "Oct 3 2026"),
            "BG 2.13 the eternal soul, Oct 3 2026",
        )

    def test_no_verse(self):
        self.assertEqual(fmt.build_title(TITLE_CFG, None, "Janmastami talk", "", "Aug 16 2026"), "Janmastami talk, Aug 16 2026")

    def test_too_long_shortens_topic_only(self):
        title = fmt.build_title(TITLE_CFG, "SB 1.2.1", "x" * 200, "St. Louis", "Oct 3 2026")
        self.assertLessEqual(len(title), 100)
        self.assertTrue(title.startswith("SB 1.2.1 x"))
        self.assertTrue(title.endswith(", St. Louis, Oct 3 2026"))

    def test_strips_angle_brackets(self):
        self.assertNotIn("<", fmt.build_title(TITLE_CFG, "SB 1.1.1", "<b>topic</b>", None, "Oct 3 2026"))


class ChapterTests(unittest.TestCase):
    def test_valid(self):
        ch = [{"start_seconds": 0, "title": "Kirtan"}, {"start_seconds": 1935, "title": "Verse"},
              {"start_seconds": 2400, "title": "Point"}]
        self.assertEqual(fmt.clean_chapters(ch, 5400), [(0, "Kirtan"), (1935, "Verse"), (2400, "Point")])

    def test_adds_zero_and_drops_close_and_out_of_range(self):
        ch = [{"start_seconds": 1935, "title": "Verse"}, {"start_seconds": 1940, "title": "Too close"},
              {"start_seconds": 2400, "title": "Point"}, {"start_seconds": 9999, "title": "Past end"}]
        self.assertEqual(fmt.clean_chapters(ch, 5400), [(0, "Kirtan"), (1935, "Verse"), (2400, "Point")])

    def test_fewer_than_three_gives_none(self):
        self.assertEqual(fmt.clean_chapters([{"start_seconds": 0, "title": "Kirtan"},
                                             {"start_seconds": 1900, "title": "Class"}], 5400), [])


class DescriptionTests(unittest.TestCase):
    def test_layout(self):
        d = fmt.build_description(title="T", chapters=[(0, "Kirtan"), (1935, "Verse"), (3725, "Q&A")],
                                  key_points=["One.", "Two."])
        self.assertEqual(d, "T\n\nChapters\n0:00 Kirtan\n32:15 Verse\n1:02:05 Q&A\n\nKey points\n• One.\n• Two.")

    def test_byte_limit_drops_original_first(self):
        d = fmt.build_description(title="T", chapters=[(0, "A"), (20, "B"), (40, "C")], key_points=["k"],
                                  original="ā" * 3000)  # 6000 bytes
        self.assertLessEqual(len(d.encode()), 5000)
        self.assertIn("Chapters", d)
        self.assertNotIn("ā", d)


class MiscTests(unittest.TestCase):
    def test_duration(self):
        self.assertEqual(fmt.parse_duration("PT1H32M10S"), 5530)
        self.assertEqual(fmt.parse_duration("PT45S"), 45)
        self.assertEqual(fmt.parse_duration("P0D"), 0)

    def test_transcript_blocks(self):
        segs = [{"start": 0, "end": 12, "text": "a"}, {"start": 12, "end": 31, "text": "b"},
                {"start": 31, "end": 40, "text": "c"}]
        self.assertEqual(fmt.transcript_for_prompt(segs), "[0s] a b\n[31s] c")


if __name__ == "__main__":
    unittest.main()
