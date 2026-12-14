import unittest

from tests import fakes
from videoflow import house_rules, settings
from videoflow.models.offline import OfflineLLM
from videoflow.models.ollama import Ollama
from videoflow.subtitles import srt
from videoflow.subtitles.checks import check, typography
from videoflow.subtitles.layout import blocks_from_words, split_to_width, wrap, wrap_lines
from videoflow.subtitles.srt import Cue
from videoflow.text import editorial, review, translate

R = house_rules.get()
MASTER = [Cue(0.5, 3.4, "How is Bukayo Saka?", "FFF000"),
          Cue(3.6, 7.8, "They pressed very high in the first half\nand we lost too many second balls."),
          Cue(8.2, 11.0, "At half-time we changed to a back three."),
          Cue(11.2, 15.0, "Jonas Keller played 90 minutes.")]


class SubtitleTests(unittest.TestCase):
    def test_srt_round_trip_keeps_colour(self):
        """spec::001::AC-004"""
        back = srt.parse(srt.dumps(MASTER))
        self.assertEqual(back, MASTER)
        self.assertIn('<font color="#FFF000">', srt.dumps(MASTER))

    def test_wrap_and_blocks(self):
        """spec::001::AC-004"""
        self.assertEqual(wrap_lines("short", 40), ["short"])
        two = wrap("They pressed very high in the first half and we lost too many second balls.", R)
        self.assertEqual(len(two.split("\n")), 2)
        self.assertTrue(all(len(l) <= R.max_chars for l in two.split("\n")))
        words = [(0.0, 0.3, " We"), (0.3, 0.6, " won"), (0.6, 0.9, " today."), (3.0, 3.3, " Next"), (3.3, 3.6, " week.")]
        blocks = blocks_from_words(words, R)
        self.assertEqual([b.flat for b in blocks], ["We won today.", "Next week."])   # pause > 0.8 s splits
        self.assertGreaterEqual(blocks[0].duration, R.min_cue)
        narrow = split_to_width([MASTER[1]], R.burn["vertical_chars"])
        self.assertGreater(len(narrow), 1)
        self.assertAlmostEqual(narrow[-1].end, MASTER[1].end)
        self.assertTrue(all(len(l) <= R.burn["vertical_chars"] for c in narrow for l in c.lines))

    def test_checks(self):
        """spec::001::AC-007"""
        bad = [Cue(0.5, 3.4, "Wie geht es Saka?", None), Cue(3.6, 7.8, "x" * 50), Cue(8.0, 8.5, "Sehr viel Text für so wenig Zeit hier"),
               Cue(11.2, 15.0, "Keller spielte neunzig Minuten.")]
        issues = check(bad, MASTER, ["Bukayo Saka", "Jonas Keller"], R)
        kinds = {(i.block, i.kind) for i in issues}
        self.assertIn((1, "colour"), kinds)
        self.assertIn((1, "name"), kinds)
        self.assertIn((2, "length"), kinds)
        self.assertIn((3, "timing"), kinds)
        self.assertIn((3, "speed"), kinds)
        self.assertIn((4, "number"), kinds)
        self.assertEqual(typography('Pourquoi? "Oui"', "fr"), "Pourquoi ? « Oui »")


class TranslateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv, cls.host = fakes.ollama()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def setUp(self):
        fakes.Handler.mode, fakes.Handler.seen = "ok", []

    def run_de(self, batch=10):
        return translate.translate(MASTER, "en-GB", "de", Ollama("gemma3:12b", self.host), R, ["Bukayo Saka"], "", batch)

    def test_rules_in_prompt_and_structure_from_master(self):
        """spec::005::AC-002"""
        d = self.run_de()
        self.assertEqual(len(fakes.Handler.seen), 1)              # one call for 4 blocks
        body = fakes.Handler.seen[0]
        system, user = body["messages"][0]["content"], body["messages"][1]["content"]
        self.assertIn("into German", system)
        self.assertIn("Länderspielpause", system)                 # glossary
        self.assertIn("Bukayo Saka", system)                      # names
        self.assertEqual(body["format"]["required"], ["translations"])
        self.assertRegex(user.split("\n")[0], r"^1 \(max \d+\): How is Bukayo Saka\?$")
        self.assertEqual([(c.start, c.end, c.color) for c in d.cues], [(c.start, c.end, c.color) for c in MASTER])
        self.assertTrue(all(c.flat.startswith("T ") for c in d.cues))
        self.assertEqual((d.untranslated, d.retried), ([], []))
        self.assertEqual(translate.budget(MASTER[0], R), int(min(R.max_lines * R.max_chars - 4, R.hard_cps * 2.9 * 0.95)))

    def test_skipped_block_asked_again_then_reported(self):
        """spec::005::AC-002"""
        fakes.Handler.mode = "skip"
        d = self.run_de()
        self.assertEqual(d.retried, [4])
        self.assertEqual(d.untranslated, [])
        self.assertEqual(d.cues[3].flat, "T Jonas Keller played 90 minutes.")
        self.assertIn("context: ", fakes.Handler.seen[1]["messages"][1]["content"])    # neighbours sent for meaning
        fakes.Handler.mode = "bad_json"
        d = self.run_de()
        self.assertEqual(d.untranslated, [1, 2, 3, 4])
        self.assertEqual(d.cues[0].flat, MASTER[0].flat)          # master text kept, reported as an error

    def test_same_language_and_offline(self):
        """spec::005::AC-002"""
        self.assertEqual(translate.translate(MASTER, "en-GB", "en-GB", None, R).cues, MASTER)
        d = translate.translate(MASTER, "en-GB", "it", OfflineLLM(), R)
        self.assertTrue(d.cues[0].flat.startswith("[Italian] "))
        self.assertEqual(d.untranslated, [])


class ReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv, cls.host = fakes.ollama()
        cls.llm = Ollama("gemma3:12b", cls.host)

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def setUp(self):
        fakes.Handler.mode, fakes.Handler.seen = "ok", []

    def test_master_review(self):
        """spec::001::AC-004"""
        raw = [Cue(0.5, 2.0, "How is Bukayo Sacca doing?"), Cue(2.6, 5.0, "They pressed very high today."),
               Cue(5.1, 7.0, "We will see.")]
        out, log = review.review_master(raw, "en-GB", self.llm, R, ["Bukayo Saka"], questions=True)
        self.assertEqual(out[0].flat, "How is Bukayo Saka doing?")
        self.assertEqual([c["block"] for c in log["corrections"]], [1])
        self.assertEqual([c["block"] for c in log["rejected"]], [2])          # rewrote too much
        self.assertEqual(out[1].flat, raw[1].flat)
        self.assertEqual(log["questions"], [1])
        self.assertEqual(out[0].color, R.question_color)
        system = fakes.Handler.seen[0]["messages"][0]["content"]
        self.assertIn("Reuters", system)
        _, log2 = review.review_master(raw, "en-GB", self.llm, R, [], questions=False)
        self.assertEqual(log2["questions"], [])

    def test_rule_fix_applied_only_when_it_fixes(self):
        """spec::001::AC-006"""
        long = "Jonas Keller hat heute Abend ganze neunzig Minuten durchgespielt nach langer, langer Pause"
        cues = [Cue(c.start, c.end, wrap(f"T {c.flat}", R), c.color) for c in MASTER[:3]] + [Cue(11.2, 15.0, wrap(long, R))]
        out, log = review.fix_rules(MASTER, cues, "en-GB", "de", self.llm, R, ["Jonas Keller"])
        self.assertEqual([f["block"] for f in log["fixed"]], [4])
        self.assertEqual(out[3].flat, "Jonas Keller spielte 90 Minuten.")
        self.assertEqual(out[:3], cues[:3])
        self.assertIn("Limit:", fakes.Handler.seen[0]["messages"][1]["content"])
        # a "fix" that drops a required name is not applied
        fakes.Handler.seen = []
        out2, log2 = review.fix_rules(MASTER, [Cue(0.5, 3.4, "Wie geht es?", "FFF000")] + cues[1:3],
                                      "en-GB", "de", self.llm, R, ["Bukayo Saka"])
        self.assertEqual(log2["fixed"], [])
        self.assertEqual(out2[0].flat, "Wie geht es?")
        self.assertIn("name 'Bukayo Saka' is missing", log2["unfixed"][0]["problems"][0])

    def test_translation_check_suggests_only(self):
        """spec::001::AC-007"""
        found = review.check_translation(MASTER, MASTER, "en-GB", "de", self.llm, R, [])
        self.assertEqual([f["block"] for f in found], [1])
        fakes.Handler.mode = "bad_json"
        found = review.check_translation(MASTER, MASTER, "en-GB", "de", self.llm, R, [])
        self.assertEqual(found[0]["block"], 0)

    def test_editorial_validated(self):
        """spec::001::AC-008"""
        e = editorial.write("Saka is fine.", "en-GB", self.llm, R, "Mikel Arteta")
        self.assertEqual(e["problems"], [])
        self.assertTrue(25 <= e["words"] <= 45)
        self.assertIn("full stop", editorial.problems("Title.", "word " * 30, False)[0])
        self.assertTrue(any("Liverpool FC" in p for p in editorial.problems("Liverpool win", "word " * 30, True)))
        e2 = editorial.write("x", "de", OfflineLLM(), R)
        self.assertTrue(e2["problems"])


if __name__ == "__main__":
    unittest.main()
