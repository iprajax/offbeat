"""Backend unit tests (stdlib unittest + ffmpeg). Run: python3 -m unittest discover -s tests -v"""
import json, os, subprocess, sys, tempfile, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import audiolab, qc, rights  # noqa: E402

LYRICS = """[Intro]
ha u ha u ha u

[Verse]
aham asmi prathamaja ritasya
purvam devebhyo amritasya nabhayi

[Chorus]
aham annam aham annam aham annam
aham annado aham annado aham annadah"""


def tone(path, seconds=8, db=-14):
    subprocess.run([audiolab.FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i",
                    "sine=frequency=110:duration=%d,volume=%sdB" % (seconds, db), "-f", "lavfi", "-i",
                    "sine=frequency=2200:duration=%d,volume=%sdB" % (seconds, db - 10),
                    "-filter_complex", "[0:a][1:a]amix=inputs=2:normalize=0,aformat=channel_layouts=stereo",
                    "-ar", "48000", path], check=True)


class QC(unittest.TestCase):
    def test_phonetic_is_spelling_tolerant(self):
        self.assertEqual(qc.phonetic("Shloka"), qc.phonetic("sloka"))
        self.assertEqual(qc.phonetic("annam"), qc.phonetic("anam"))

    def test_lyric_match(self):
        self.assertGreater(qc.lyric_match(LYRICS, "aham asmi pratamaja ritasya purvam devebyo amritasya"), 40)
        self.assertEqual(qc.lyric_match(LYRICS, ""), 0.0)

    def test_devanagari_matches_romanised(self):
        self.assertGreater(qc.lyric_match("[Verse]\nphir se dhadkan phir se raat\ndil ki dhun pe naache",
                                          "फिर से धड़कन फिर से रात दिल की धुन पे नाचे"), 70)

    def test_romanised_the_way_people_type_it(self):
        for text, latin in (("सपने में धड़कन नहीं लगती है।", "sapne mein dhadkan nahin lagti hai."), ("नए लिए चलिए", "naye liye chaliye"),
                            ("कृष्ण चन्द्र ज्ञान संबंध रंग", "krishna chandra gyaan sambandh rang"), ("यह पहले रहता", "yeh pehle rehta"),
                            ("ਅੱਖ ਦੀ ਚਾਨਣੀ ਸੱਜਣਾ", "akkh di chaanni sajjana"), ("[Verse]\nHello मुंबई é 2026", "[Verse]\nHello mumbai é 2026")):
            self.assertEqual(qc.romanise(text), latin)

    def test_a_word_placed_in_the_break_does_not_start_the_line(self):
        words = [{"word": w, "t0": t, "t1": t + 0.3} for w, t in zip("carry me home tonight".split(), (5.1, 16.8, 17.2, 17.9))]
        self.assertEqual(qc.line_timings("[Verse]\ncarry me home tonight", words)[0]["t"], 16.8)

    def test_written_repetition_is_not_a_loop(self):
        words = [{"word": w, "t0": 12 + i * 0.5, "t1": 12.4 + i * 0.5} for i, w in enumerate("ha u ha u ha u ha u".split())]
        self.assertEqual(qc.find_loops(words, allowed=qc.lyric_repeats(LYRICS), after=10), [])

    def test_humming_through_an_interlude_is_not_a_loop(self):
        words = [{"word": "Mmm", "t0": t, "t1": t + 0.4} for t in (170.4, 170.5, 174.2, 174.8, 180.6, 188.3, 188.4, 211.0, 223.2, 225.9)]
        self.assertEqual(qc.find_loops(words), [])
        self.assertEqual(len(qc.find_loops([dict(w, t0=10 + i, t1=10.4 + i) for i, w in enumerate(words)])), 1)

    def test_real_loop_found(self):
        words = [{"word": "hreem", "t0": 60 + i * 0.6, "t1": 60.5 + i * 0.6} for i in range(12)]
        loops = qc.find_loops(words, allowed=qc.lyric_repeats(LYRICS), after=10)
        self.assertEqual(len(loops), 1)
        self.assertAlmostEqual(loops[0]["t0"], 60.0)

    def test_hallucination_runs_removed(self):
        words = [{"word": "oh", "t0": i * 0.08, "t1": i * 0.08 + 0.08} for i in range(40)]
        words.append({"word": "aham", "t0": 5.0, "t1": 5.4})
        self.assertEqual([w["word"] for w in qc.clean_words(words)], ["aham"])

    def test_line_timings(self):
        words = [{"word": w, "t0": 10 + i, "t1": 10.5 + i} for i, w in enumerate("aham asmi prathamaja ritasya purvam".split())]
        lines = qc.line_timings(LYRICS, words)
        verse = [l for l in lines if l["line"].startswith("aham asmi")][0]
        self.assertEqual(verse["t"], 10)


class Audio(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.src = os.path.join(self.d, "src.wav")
        tone(self.src)

    def test_meters(self):
        m = audiolab.analyze(self.src)
        for k in ("lufs", "lra", "true_peak", "bands", "corr_mean"):
            self.assertIn(k, m)
        self.assertEqual(len(m["bands"]), 7)

    def test_master_hits_target_true_peak_safe(self):
        for preset in ("streaming", "loud"):
            out = os.path.join(self.d, preset + ".wav")
            r = audiolab.master(self.src, out, preset)
            self.assertLess(abs(r["meters"]["lufs"] - r["target"]), 0.6, r["passes"])
            self.assertLessEqual(r["meters"]["true_peak"], -1.0)

    def test_exports(self):
        for fmt in audiolab.EXPORTS:
            out = os.path.join(self.d, "x." + audiolab.EXPORTS[fmt]["ext"])
            audiolab.export(self.src, out, fmt, {"title": "Test", "comment": "AI-assisted"})
            self.assertGreater(os.path.getsize(out), 1000)

    def test_remix_and_residual_null(self):
        a = os.path.join(self.d, "a.wav")
        tone(a, db=-20)
        res = os.path.join(self.d, "res.wav")
        self.assertTrue(audiolab.residual(self.src, [("a", a)], res))
        mix = os.path.join(self.d, "mix.wav")
        audiolab.remix([("a", a), ("residual", res)], {}, mix)
        diff = os.path.join(self.d, "diff.wav")
        audiolab.residual(self.src, [("mix", mix)], diff)
        self.assertLess(audiolab.stats(diff)["rms"] or -200, -60)


class Rights(unittest.TestCase):
    def test_yue2_is_amber_for_individuals(self):
        r = rights.commercial({"engine": "yue2"})
        self.assertEqual(r["light"], "amber")

    def test_ace_is_green(self):
        self.assertEqual(rights.commercial({"engine": "ace_step"})["light"], "green")

    def test_cover_is_red(self):
        self.assertEqual(rights.commercial({"engine": "ace_step", "rights_flags": ["cover"]})["light"], "red")

    def test_provenance_shape(self):
        p = rights.provenance({"id": "x", "engine": "yue2", "lyrics": "la", "seed": 3})
        self.assertEqual(p["schema"], "songstudio.provenance.v1")
        json.dumps(p)


class Score(unittest.TestCase):
    def test_score_check(self):
        import songstudio
        abc = "X:1\nM:4/4\nL:1/8\nQ:1/4=75\nK:Em\n% intro\nV: Vocal\nz8|z8|\n% verse\nV: Vocal\nE2F2G2A2|B8|\n"
        r = songstudio.score_check(abc, LYRICS, bpm=150, key="C# minor")
        msgs = " ".join(i["msg"] for i in r["issues"])
        self.assertIn("key", msgs)
        self.assertNotIn("tempo", msgs.lower().replace("tempo and", ""))  # 75 qpm == 150 half-time: accepted


class Emotion(unittest.TestCase):
    def test_words_on_the_circumplex(self):
        import emotion
        self.assertIn("happy", emotion.word(0.8, 0.3))
        self.assertIn("sad", emotion.word(-0.8, 0.0))
        self.assertIn("calm", emotion.word(0.6, -0.6))
        self.assertIn("tense", emotion.word(-0.3, 0.7))

    def test_chords_from_abc_times(self):
        import emotion
        abc = 'X:1\nM:4/4\nL:1/8\nQ:1/4=120\nK:Bm\n% verse\nV: Vocal\n"Bm"z8|"G"z8|"Em"z4"F#"z4|\nV: Ins\nZ3|\n'
        ch, secs, qpm = emotion.chords_from_abc(abc)
        self.assertEqual(qpm, 120)
        self.assertEqual([c for _, _, c in ch], ["Bm", "G", "Em", "F#"])
        self.assertAlmostEqual(ch[1][0], 2.0)      # one 4/4 bar at 120 BPM = 2 s
        self.assertAlmostEqual(ch[3][0], 5.0)
        self.assertLess(emotion.chord_valence("Bm"), 0)
        self.assertGreater(emotion.chord_valence("G"), 0)

    def test_louder_busier_is_more_aroused(self):
        import emotion
        d = tempfile.mkdtemp()
        quiet, loud = os.path.join(d, "q.wav"), os.path.join(d, "l.wav")
        subprocess.run([audiolab.FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", "sine=f=220:d=12,volume=-30dB",
                        "-ac", "2", quiet], check=True)
        subprocess.run([audiolab.FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i",
                        "anoisesrc=d=12:a=0.4,apulsator=hz=4,highpass=f=300", "-ac", "2", loud], check=True)
        aq = emotion.path_stats(emotion.trajectory(emotion.envelopes(quiet), [], 100))["a_mean"]
        al = emotion.path_stats(emotion.trajectory(emotion.envelopes(loud), [], 100))["a_mean"]
        self.assertGreater(al, aq + 0.3)


class Groove(unittest.TestCase):
    def test_swing_positions_and_bass_roots(self):
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        import groove_beat
        self.assertEqual(groove_beat.step_pos(0, 0.593), 0.0)
        self.assertAlmostEqual(groove_beat.step_pos(2, 0.593), 0.593)      # 8th off-beat lands where measured
        self.assertAlmostEqual(groove_beat.step_pos(2, 0.5), 0.5)          # straight
        self.assertAlmostEqual(groove_beat.root_hz("A", 1), 55.0, places=2)
        self.assertAlmostEqual(groove_beat.root_hz("Bm7", 1), 61.74, places=1)
        self.assertIsNone(groove_beat.root_hz("N.C."))

    def test_match_is_100_against_itself(self):
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        import groove_match
        ref = os.path.join(ROOT, "outputs", "analysis", "saanjh", "analysis.json")
        if not os.path.exists(ref):
            self.skipTest("no reference analysis")
        a = json.load(open(ref))
        self.assertEqual(groove_match.match(a, a)["score"], 100.0)


if __name__ == "__main__":
    unittest.main()
