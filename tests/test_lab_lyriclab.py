"""Lyric lab (lab/lyriclab.py): syllables, rhyme keys and kinds, schemes with refrains, score note counts, hooks,
rhyme suggestions, and the <100 ms budget. Pure text: no model, no audio."""
import os, sys, time, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from lab import lyriclab as L  # noqa: E402

PARDESI = """[Intro]

[Verse]
saanjh dhali te deeva baleya, raah takdi meri akh
pardes gaya mera haaniyaan, chitthi aayi na ikk

[Chorus]
aaja ve pardesiya, aaja ve
kanak pakki khetan vich, aaja ve
aaja ve pardesiya, aaja ve
kanak pakki khetan vich, aaja ve
"""

ABC = """X:1
T:
M:4/4
L:1/16
Q:1/4=120
V: Vocal clef=treble name="Vocal"
V: Ins clef=treble name="Ins"
K:C
% intro
V: Vocal
z16|z16|
V: Ins
C4E4G4c4|C16|
% verse
V: Vocal
c2c2d2e2c2c2d2e2|c4z12|c2c2d2e2c2c2d2e2|c4z12|
V: Ins
Z4|
% chorus
V: Vocal
g4g4a4g4|z16|e2e2e2e2d4c4|z16|
V: Ins
Z4|
"""


class TestSyllables(unittest.TestCase):
    def test_romanised(self):
        cases = {"saanjh": 1, "dhali": 2, "deeva": 2, "baleya": 3, "pardesiya": 4, "aaja": 2, "kahaani": 3,
                 "naina": 2, "jaayega": 3, "mein": 1, "hai": 1, "gaon": 1, "aao": 2, "dil": 1, "mohabbat": 3}
        for w, n in cases.items():
            self.assertEqual(L.syl_indic(w), n, w)

    def test_english(self):
        cases = {"fire": 2, "tonight": 2, "love": 1, "beautiful": 3, "morning": 2, "window": 2, "everything": 3}
        for w, n in cases.items():
            self.assertEqual(L.syl_en(w), n, w)
        self.assertEqual(L.syl_en("glimmerously"), 4)             # not in the list: heuristic

    def test_script(self):
        self.assertEqual(L.syl_script("दिल"), 1)                  # final schwa dropped
        self.assertEqual(L.syl_script("धड़कन"), 2)                # dhad-kan
        self.assertEqual(L.syl_script("समझना"), 3)                # sa-majh-na
        self.assertEqual(L.syl_script("कहानी"), 3)
        self.assertEqual(L.syl_script("ਦਿਲ"), 1)
        self.assertEqual(L.syl_script("ਪਰਦੇਸੀ"), 3)

    def test_endpoint(self):
        r = L.get_syllables({"text": "aaja ve pardesiya"})
        self.assertEqual(r["count"], 2 + 1 + 4)


class TestRhymes(unittest.TestCase):
    def kind(self, a, b):
        return L.rhyme_kind(a, L.word_lang(a) or "in", b, L.word_lang(b) or "in")

    def test_kinds(self):
        self.assertEqual(self.kind("dil", "mil"), "perfect")
        self.assertEqual(self.kind("sapna", "apna"), "perfect")
        self.assertEqual(self.kind("sapna", "jaana"), "slant")       # only the final long vowel agrees
        self.assertEqual(self.kind("pardesiya", "rasiya"), "perfect")
        self.assertEqual(self.kind("khushiyaan", "galiyan"), "perfect")   # -iyaan / -iyan
        self.assertEqual(self.kind("raat", "baat"), "perfect")
        self.assertEqual(self.kind("akh", "ikk"), "slant")            # consonance
        self.assertEqual(self.kind("night", "light"), "perfect")
        self.assertEqual(self.kind("love", "above"), "perfect")
        self.assertEqual(self.kind("fire", "desire"), "perfect")
        self.assertIsNone(self.kind("dil", "raat"))
        self.assertEqual(self.kind("ve", "ve"), "identical")

    def test_radif(self):
        """Lines that share a trailing refrain are compared on the word before it."""
        a, b = L.tokens("saari raat jaage, aaja ve"), L.tokens("teri baat laage, aaja ve")
        kind, k = L.pair_rhyme(a, ["in"] * len(a), b, ["in"] * len(b))
        self.assertEqual((kind, k), ("perfect", 2))
        c = L.tokens("kanak pakki khetan vich, aaja ve")
        kind, _ = L.pair_rhyme(a, ["in"] * len(a), c, ["in"] * len(c))
        self.assertEqual(kind, "radif")

    def test_suggestions(self):
        L.warm()
        r = L.rhymes_for("raat")
        for w in ("baat", "saath", "barsaat"):
            self.assertIn(w, r["perfect"])
        r = L.rhymes_for("night")
        self.assertEqual(r["lang"], "en")
        for w in ("light", "tonight", "bright"):
            self.assertIn(w, r["perfect"])
        self.assertNotIn("night", r["perfect"])
        r = L.rhymes_for("pardesiya", limit=5)
        self.assertLessEqual(len(r["perfect"]), 5)
        with self.assertRaises(ValueError):
            L.rhymes_for("")

    def test_word_lists(self):
        hi = L._hi()
        self.assertGreaterEqual(len(hi), 2000)
        self.assertIn("pa", set(hi.values()))
        self.assertGreaterEqual(len(L._en()), 10000)


class TestAnalyze(unittest.TestCase):
    def test_pardesi(self):
        d = L.analyze(PARDESI, title="Pardesi Shaam")
        self.assertEqual(d["stats"]["lines"], 6)
        names = [s["name"] for s in d["sections"]]
        self.assertEqual(names, ["verse", "chorus"])
        self.assertEqual(d["sections"][0]["scheme"], "AA")             # akh / ikk: slant
        self.assertEqual(d["sections"][1]["scheme"], "ABAB")           # refrain looked past; repeats rhyme
        self.assertEqual(d["hooks"][0]["count"], 2)
        self.assertTrue(any("aaja ve" in h["phrase"] for h in d["hooks"]))
        self.assertEqual(d["title"]["count"], 0)
        self.assertGreater(d["title"]["words_count"], 0)              # pardesi inside pardesiya
        for ln in d["lines"]:
            self.assertGreater(ln["syllables"], 5)
            self.assertNotIn("_w", ln)

    def test_score_fit(self):
        lyr = "[Verse]\nla la la la la la la la la\nla la la la la la la la la la la la la la la la la la la la\n" \
              "[Chorus]\nhey hey hey hey\nho ho ho ho ho"
        d = L.analyze(lyr, abc=ABC)
        self.assertEqual(d["melody"]["source"], "score")
        self.assertEqual(d["melody"]["sections_matched"], 2)           # the intro has no vocal notes
        ln = d["lines"]
        self.assertEqual(ln[0]["notes"], 9)
        self.assertEqual(ln[0]["fit"], "ok")
        self.assertEqual(ln[1]["fit"], "long")                         # 20 syllables on 9 notes
        self.assertEqual(ln[2]["notes"], 4)
        self.assertAlmostEqual(ln[0]["t"], 4.0 - L.AUDIO_LEAD, places=2)   # two bars of rest at 120 BPM
        self.assertTrue(any(s["kind"] == "fit" and s["line"] == 1 for s in d["suggestions"]))

    def test_section_alignment(self):
        pairs = L.align_sections([{"name": "verse"}, {"name": "chorus"}, {"name": "verse"}, {"name": "chorus"}],
                                 [{"label": "intro"}, {"label": "verse"}, {"label": "chorus"}, {"label": "verse"},
                                  {"label": "chorus"}, {"label": "outro"}])
        self.assertEqual(pairs, [(0, 1), (1, 2), (2, 3), (3, 4)])

    def test_devanagari(self):
        d = L.analyze("[Verse]\nदिल की बात\nसारी रात")
        self.assertEqual(d["sections"][0]["scheme"], "AA")
        self.assertEqual(d["lines"][0]["syllables"], 3)

    def test_english_scheme(self):
        d = L.analyze("[Verse]\nI walk alone tonight\nThe city burns so bright\nI never knew your name\n"
                      "But I would feel the same")
        self.assertEqual(d["sections"][0]["scheme"], "AABB")
        self.assertEqual(d["default_lang"], "en")

    def test_speed(self):
        L.warm()
        text = PARDESI * 4
        t = time.time()
        for _ in range(5):
            L.analyze(text, title="Pardesi Shaam", abc=ABC)
        self.assertLess((time.time() - t) / 5, 0.1)

    def test_errors(self):
        with self.assertRaises(ValueError):
            L.run_analyze({})
        with self.assertRaises(ValueError):
            L.run_analyze({"lyrics": "x", "lang": "fr"})


if __name__ == "__main__":
    unittest.main()
