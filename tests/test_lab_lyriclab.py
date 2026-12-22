"""Lyric lab (lab/lyriclab.py): syllables, rhyme keys and kinds, schemes with refrains, score note counts, hooks,
rhyme suggestions, and the <100 ms budget. Pure text: no model, no audio."""
import os, shutil, sys, tempfile, time, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import songstudio as S  # noqa: E402
from lab import lyriclab as L  # noqa: E402

L.S = S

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

    def test_script_nasals(self):
        """A nasal or visarga after a short vowel closes its syllable, so the next vowel is sung, not dropped."""
        for w, n in (("ज़िंदगी", 3), ("हिंदुस्तान", 3), ("गोविंदं", 3), ("नमः", 2), ("अहं", 2), ("स्वयं", 2), ("ॐ", 1),
                     ("पसंद", 2), ("संसार", 2), ("कंठ", 1), ("में", 1), ("नहीं", 2), ("ਰੰਗ", 1), ("ਪੰਜਾਬ", 2)):
            self.assertEqual(L.syllables(w, L.word_lang(w)), n, w)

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
        self.assertAlmostEqual(ln[0]["t"], 4.0 - S.score_lead(ABC), places=2)   # two bars of rest at 120 BPM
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

    def test_line_without_words(self):
        """'...', a number or an emoji before the last line made the whole panel fail with 'word is required'."""
        for line in ("...", "1 2 3 4", "\U0001f3b5"):
            d = L.analyze("[Verse]\n%s\nhello there" % line)
            self.assertEqual(d["sections"][0]["scheme"], "AB")
            self.assertNotIn("rhyme", [x["kind"] for x in d["suggestions"]])

    def test_script_rhymes(self):
        """The same couplets rhyme however they are written, also with a nasal or a doubled consonant at the end."""
        for a, b in (("rang", "sang"), ("रंग", "संग"), ("ਰੰਗ", "ਸੰਗ"), ("ਅੱਖ", "ਵੱਖ")):
            self.assertEqual(L.analyze("[Verse]\n%s\n%s" % (a, b))["sections"][0]["scheme"], "AA", a)
        self.assertEqual(L.canon("ਮਾਹੀ", "gur"), L.canon("maahi", "in"))              # the h was lost
        self.assertIsNone(L.rhyme_kind("पहा\u095c", "dev", "सदा", "dev"))              # one-piece letter = letter + dot
        self.assertEqual(L.rhymes_for("आवा\u095b")["perfect"], L.rhymes_for("आवा\u091c\u093c")["perfect"])
        self.assertIn("baat", L.rhymes_for("रात", "en")["perfect"])

    def test_scripts_it_cannot_read(self):
        """Urdu, Chinese, ... lines used to all rhyme with each other (AA, 100%) and share hooks."""
        for text in ("دل کی بات\nساری رات", "你好世界\n再见朋友"):
            d = L.analyze("[Verse]\n" + text, abc=ABC)
            self.assertEqual((d["sections"][0]["scheme"], d["stats"]["rhymed_pct"], d["hooks"]), ("AB", 0, []))
            self.assertEqual([x for x in d["suggestions"] if x["kind"] in ("rhyme", "fit")], [])
        d = L.analyze("[Verse]\nدل کی بات\nدل کی بات")
        self.assertEqual(d["sections"][0]["scheme"], "AA")

    def test_long_lyric_speed(self):
        """Every keystroke re-analyses the text: 80 unrhymed lines looked up rhymes for all 20 verses, then kept 6."""
        text, calls = "[Verse]\ntere bina raat\nmera dil\ntera pyaar\nmeri zindagi\n" * 20, []
        find = L.rhymes_for
        self.addCleanup(setattr, L, "rhymes_for", find)
        L.rhymes_for = lambda *a, **k: calls.append(a) or find(*a, **k)
        self.assertEqual(len(L.analyze(text)["suggestions"]), 6)
        self.assertLessEqual(len(calls), 6)

    def test_score_that_is_not_utf8(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        self.addCleanup(setattr, S, "SONGS", S.SONGS)
        S.SONGS = d
        os.makedirs(os.path.join(d, "a"))
        S.write_json(os.path.join(d, "a", "meta.json"), {"id": "a", "title": "t", "lyrics": "[Verse]\nla la"})
        with open(os.path.join(d, "a", "score.abc"), "wb") as f:
            f.write(ABC.replace("T:", "T:caf\u00e9").encode("latin-1"))
        self.assertEqual(L.run_analyze({"song": "a"})["melody"]["source"], "score")

    def test_errors(self):
        with self.assertRaises(ValueError):
            L.run_analyze({})
        with self.assertRaises(ValueError):
            L.run_analyze({"lyrics": "x", "lang": "fr"})


if __name__ == "__main__":
    unittest.main()
