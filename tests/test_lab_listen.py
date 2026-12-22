"""Listening notes (lab/listen.py). Fast tests cover the parsing and the cross-checks; set LAB_SLOW=1 to run the model.
Run: python3 -m unittest tests.test_lab_listen -v"""
import json, os, shutil, subprocess, sys, tempfile, threading, unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import songstudio as S  # noqa: E402
from lab import listen as L  # noqa: E402

SLOW = os.environ.get("LAB_SLOW") == "1"

ANALYSIS = {"key": "Bbm", "meter": "4/4", "score_tempo": 122.0, "groove": {"bpm": 122.5, "meter": "4/4"},
            "meters": {"lufs": -13.5, "plr": 13.5, "corr_mean": 0.59, "bands": [-23.0, -21.1, -27.4, -24.4, -34.9, -38.2, -49.8]},
            "stem_levels": {"vocals": -21.5, "drums": -18.7, "bass": -21.4, "guitar": -57.6, "piano": -43.8, "other": -27.1},
            "tags": [{"t": 0, "tags": [{"label": "Music", "score": 0.88}, {"label": "House music", "score": 0.26}]},
                     {"t": 10, "tags": [{"label": "Sitar", "score": 0.36}, {"label": "Synthesizer", "score": 0.05}]}]}
RAW = {
    "summary": "This is a deep house track with warm Hindi vocals at around 122 BPM. It feels hypnotic and uplif",
    "genre": "Primary genre: Deep House\nSub-genres: Indo house, Bollywood dance\nFusion elements: Hindustani classical vocals",
    "mood": "Hypnotic, warm, uplifting, devotional.",
    "instruments": "Male vocals, kick drum, claps, synth bass, acoustic guitar, sitar (sampled), flute, warm synth pads.",
    "tempo_key": "Tempo: 61 BPM\nTime signature: 4/4\nKey: D♭ major\nRhythmic feel: straight four-on-the-floor",
    "vocals": "A male singer performs in Punjabi with long melismatic runs. The voice is doubled and wet with reverb.",
    "structure": "0:00 Intro - filtered pads\n0:32 Verse - vocal enters\n0:50 Chorus - full drums",
    "production": "The low end is round and controlled. The vocal sits slightly behind the pads. The top end is dull.",
    "strengths": "- Memorable vocal hook\n- Solid, steady groove\n- Warm pads",
    "weaknesses": "1. The top end lacks air. 2. The vocal is a little buried. 3. The ending is abrupt.",
    "suggestions": "Add a riser before the chorus. Brighten the hats. Automate the pad filter",
}


REAL_SUMMARY = (u"This track is an energetic Indian Pop / Bollywood Dance song that blends contemporary electronic dance "
                u"production with traditional Indian melodic elements.  It moves at a steady 120\u202fBPM in a 4/4 feel "
                u"(time\u2011signature not specified) and is rooted in B\u266d\u202fminor, giving it a bright yet slightly moody "
                u"tonal center. The duration of the piece is 59.99 seconds.\nInstrumentation & production: The arrangement is built")
REAL_STRUCTURE = ("0:00 Intro - sparse plucked melody.\n0:31 Breakdown - atmospheric pads.\n1:04 Vocal section - male lead vocals "
                  "enter.\n1:26 Main groove - climax.\n1:34 Breakdown - reduction.\n1:58 Outro - gradual fade.")


class Parsing(unittest.TestCase):
    def test_summary_is_two_whole_sentences_without_the_recited_length(self):
        sm = L.first_sentences(REAL_SUMMARY)
        self.assertTrue(sm.startswith("This track is an energetic Indian Pop"))
        self.assertTrue(sm.endswith("tonal center."))
        self.assertNotIn("59.99", sm)
        self.assertNotIn("Instrumentation", sm)
        self.assertNotIn(u"\u202f", sm)
        self.assertEqual(L.first_sentences("One. Two. Three."), "One. Two.")
        self.assertEqual(L.first_sentences(""), "")

    def test_no_break_characters_do_not_hide_claims(self):
        self.assertEqual(L.find_bpms(L.tidy(REAL_SUMMARY)), [120.0])
        self.assertEqual(L.parse_key(REAL_SUMMARY), (10, "minor"))
        tk = L.parse_tempo_key(u"Tempo: 120\u202fBPM\nTime signature: 4/4\nKey: B\u266d\u00a0minor\nRhythmic feel: straight")
        self.assertEqual((tk["bpm"], tk["key"]), (120.0, (10, "minor")))

    def test_recited_length_and_invented_timeline(self):
        self.assertAlmostEqual(L.find_duration(REAL_SUMMARY), 59.99)
        self.assertEqual(L.find_duration("The track is 3:25 long."), 205.0)
        self.assertEqual(L.find_duration("It runs for about 2 minutes."), 120.0)
        self.assertIsNone(L.find_duration("120 BPM in 4/4"))
        text, dropped, latest = L.clean_structure(REAL_STRUCTURE, 90.0)
        self.assertEqual((dropped, latest), (2, 118))
        self.assertEqual(len(text.split("\n")), 4)
        self.assertEqual(L.clean_structure(REAL_STRUCTURE, None)[1], 0)
        self.assertEqual(L.spoken_length(90.0), "1 minute 30 seconds")
        self.assertEqual(L.spoken_length(169.5), "2 minutes 49 seconds")
        self.assertEqual(L.spoken_length(42), "42 seconds")

    def test_genre_labelled_markdown_and_prose(self):
        g = L.parse_genre(RAW["genre"])
        self.assertEqual(g, {"primary": "Deep House", "sub": ["Indo house", "Bollywood dance"], "fusion": ["Hindustani classical vocals"]})
        g = L.parse_genre("**Primary genre:** Electronic Dance Music (EDM)\n**Sub-genres:** House, Progressive House\n**Fusion elements:** None")
        self.assertEqual(g, {"primary": "Electronic Dance Music", "sub": ["House", "Progressive House"], "fusion": []})
        g = L.parse_genre("This is an Afro house track with Punjabi folk vocals and amapiano log drums.")
        self.assertEqual(g["primary"], "Afro house")
        g = L.parse_genre("Deep house, Indian pop, electronic")
        self.assertEqual((g["primary"], g["sub"]), ("Deep house", ["Indian pop", "electronic"]))
        self.assertEqual(L.parse_genre(""), {"primary": "", "sub": [], "fusion": []})
        g = L.parse_genre("Primary genre: Progressive House\nSub-genres: Deep House, Melodic House\n"
                          "Fusion elements: Indian melodic and vocal influences")
        self.assertEqual(g["fusion"], ["Indian melodic and vocal influences"])      # a phrase, not two items

    def test_lists(self):
        self.assertEqual(L.parse_mood(RAW["mood"]), ["hypnotic", "warm", "uplifting", "devotional"])
        self.assertEqual(L.parse_mood("Mood: Energetic and Uplifting; Romantic"), ["energetic", "uplifting", "romantic"])
        ins = L.parse_instruments(RAW["instruments"])
        self.assertEqual(ins[:4], ["male vocals", "kick drum", "claps", "synth bass"])
        self.assertIn("sitar", ins)                       # the parenthesis is dropped
        self.assertEqual(L.parse_instruments("The track features: - Kick drum\n- Synth bass\n- Electric piano - warm chords\n- Vocals"),
                         ["kick drum", "synth bass", "electric piano", "vocals"])
        self.assertEqual(L.parse_instruments("None."), [])

    def test_points(self):
        self.assertEqual(L.split_points(RAW["strengths"]), ["Memorable vocal hook", "Solid, steady groove", "Warm pads"])
        self.assertEqual(len(L.split_points(RAW["weaknesses"])), 3)
        self.assertEqual(L.split_points(RAW["suggestions"]), ["Add a riser before the chorus.", "Brighten the hats."])   # cut-off third dropped
        self.assertEqual(len(L.split_points("- a full point.\n- another one.\n- third.\n- fourth.\n- fifth.\n- sixth.")), 4)

    def test_tidy_drops_a_cut_off_sentence(self):
        self.assertEqual(L.tidy(RAW["summary"]), "This is a deep house track with warm Hindi vocals at around 122 BPM.")
        self.assertEqual(L.tidy("One whole sentence without an end"), "One whole sentence without an end")
        self.assertEqual(L.tidy("Fine.<|im_end|>"), "Fine.")

    def test_tempo_key_shapes(self):
        tk = L.parse_tempo_key(RAW["tempo_key"])
        self.assertEqual((tk["bpm"], tk["meter"], tk["key"], tk["feel"]), (61.0, "4/4", (1, "major"), "straight four-on-the-floor"))
        tk = L.parse_tempo_key("The tempo is around 120-124 beats per minute in 4/4, in the key of F# major.")
        self.assertEqual((tk["bpm"], tk["meter"], tk["key"]), (122.0, "4/4", (6, "major")))
        tk = L.parse_tempo_key("Tempo: approximately 92\nTime signature: 6/8\nKey: Bm\nRhythmic feel: swung")
        self.assertEqual((tk["bpm"], tk["meter"], tk["key"]), (92.0, "6/8", (11, "minor")))
        tk = L.parse_tempo_key("It is in a minor key at a brisk tempo.")       # no claim: no invention
        self.assertEqual((tk["bpm"], tk["meter"], tk["key"]), (None, None, None))
        self.assertEqual(L.parse_key("B-flat minor"), (10, "minor"))
        self.assertEqual(L.parse_key("E flat major"), (3, "major"))
        self.assertIsNone(L.parse_key("a minor detail"))
        self.assertEqual(L.find_bpms("between 90 and 95 BPM, later 128 bpm"), [95.0, 128.0])
        self.assertEqual(L.find_bpms("recorded in 1998 at 44100 Hz"), [])

    def test_engine_log_is_split_per_question(self):
        log = ("family=audio_flamingo\nrequest_index=0\nrequest_id=summary\n[TIMING] request.summary.wall_ms 123\n"
               "text_output=Line one.\nLine two.\nmetrics[summary].wall_ms=1\nrequest_index=1\nrequest_id=genre\n"
               "text_output=Primary genre: X\n[TIMING] session.wall_ms 5\n")
        self.assertEqual(L.parse_answers(log, {"summary", "genre"}), {"summary": "Line one.\nLine two.", "genre": "Primary genre: X"})


class Checks(unittest.TestCase):
    def test_tempo(self):
        self.assertTrue(L.check_tempo(122, 122.5)["agrees"])
        self.assertTrue(L.check_tempo(120, 122.5)["agrees"])
        half, dbl, off = L.check_tempo(61, 122.5), L.check_tempo(184, 92.25), L.check_tempo(100, 122.5)
        self.assertFalse(half["agrees"])
        self.assertIn("Half-time", half["note"])
        self.assertIn("Double-time", dbl["note"])
        self.assertFalse(off["agrees"])
        self.assertIsNone(L.check_tempo(None, 122.5))
        self.assertIsNone(L.check_tempo(120, None))

    def test_key(self):
        m = L.measured_key(ANALYSIS)
        self.assertEqual(m, (10, "minor"))
        self.assertTrue(L.check_key((10, "minor"), m)["agrees"])
        self.assertTrue(L.check_key(L.parse_key("A# minor"), m)["agrees"])          # enharmonic spelling
        rel = L.check_key((1, "major"), m)
        self.assertFalse(rel["agrees"])
        self.assertIn("Relative major", rel["note"])
        self.assertIn("major against minor", L.check_key((10, "major"), m)["note"])
        self.assertIn("Different key", L.check_key((0, "major"), m)["note"])

    def test_a_sharp_major_key_is_compared(self):
        self.assertEqual([L.parse_key(k, loose=True) for k in ("F#", "C♯", "F#m", "Bb", "Am", "C")],
                         [(6, None), (1, None), (6, "minor"), (10, None), (9, "minor"), (0, None)])
        self.assertIsNone(L.parse_key("Apple", loose=True))
        self.assertIsNone(L.parse_key("C##", loose=True))
        c = L.build_notes({"tempo_key": "Key: F# major"}, dict(ANALYSIS, key="F#"))["checks"]
        self.assertEqual([x["agrees"] for x in c if x["topic"] == "key"], [True])

    def test_an_instrument_is_checked_against_its_own_stem(self):
        for name, stem in (("trap drums", "drums"), ("trap hi-hats", "drums"), ("rapid synth arps", None), ("custom synth", None), ("bassoon", None),
                           ("enchanting pads", None), ("primary lead", None), ("rap vocals", "vocals"), ("rapping", "vocals"), ("rapper", "vocals"),
                           ("chants", "vocals"), ("rimshots", "drums"), ("rim clicks", "drums"), ("floor tom", "drums"), ("tom-toms", "drums"),
                           ("bass drum", "drums"), ("synth bass", "bass"), ("contrabass", "bass"), ("808", "bass"), ("keys", "piano")):
            self.assertEqual(L.stem_for(name), stem, name)

    def test_meter(self):
        self.assertTrue(L.check_meter("4/4", "4/4")["agrees"])
        self.assertTrue(L.check_meter("4/4", "2/4")["agrees"])
        self.assertFalse(L.check_meter("6/8", "4/4")["agrees"])

    def test_instruments_against_stems_and_tags(self):
        checks, unchecked = L.check_instruments(["male vocals", "kick drum", "bass guitar", "acoustic guitar", "piano", "sitar", "flute"], ANALYSIS)
        by = dict((c["claim"], c) for c in checks)
        self.assertTrue(by["male vocals"]["agrees"])
        self.assertIn("drums stem", by["kick drum"]["measured"])
        self.assertIn("bass stem", by["bass guitar"]["measured"])              # not the guitar stem
        self.assertFalse(by["acoustic guitar"]["agrees"])                      # guitar stem is at -57.6 dB
        self.assertIn("tagger heard Sitar", by["sitar"]["measured"])
        self.assertEqual(sorted(u["claim"] for u in unchecked), ["flute", "piano"])   # faint stem / nothing to check with
        checks, unchecked = L.check_instruments(["synth pads"], dict(ANALYSIS, stem_levels=dict(ANALYSIS["stem_levels"], other=-70.0)))
        self.assertFalse(checks[0]["agrees"])                                  # nothing at all in the 'other' stem
        checks, _ = L.check_instruments(["warm synth pads"], ANALYSIS)
        self.assertIn("Synthesizer", checks[0]["measured"]) if checks else None

    def test_production_claims_against_the_meters(self):
        self.assertEqual(L.check_production(["Bright, melodic synth lines over a dark, intense atmosphere."], ANALYSIS), [])
        lacks = L.check_production(["It feels flat and lacks the dynamic energy of the genre."], ANALYSIS)
        self.assertEqual([(c["claim"], c["agrees"]) for c in lacks], [("heavily compressed", False)])
        cs = L.check_production(["A clean, bright mix with a wide stereo image.", "It feels very compressed, with little dynamic range."], ANALYSIS)
        by = dict((c["claim"], c) for c in cs)
        self.assertFalse(by["bright top end"]["agrees"])          # highs are 13.8 dB under the mids
        self.assertTrue(by["wide stereo image"]["agrees"])        # 0.59 is moderate: not a contradiction
        self.assertFalse(by["heavily compressed"]["agrees"])      # 13.5 dB of peak-to-loudness is dynamic
        self.assertEqual(L.check_production(["The top end is dull."], ANALYSIS)[0]["agrees"], True)
        self.assertEqual(L.check_production(["Nice song."], ANALYSIS), [])
        self.assertEqual(L.check_production(["bright and wide"], {}), [])

    def test_what_the_notes_missed(self):
        an = dict(ANALYSIS, stem_levels=dict(ANALYSIS["stem_levels"], guitar=-24.0),
                  tags=[{"t": 0, "tags": [{"label": "Sitar", "score": 0.36}, {"label": "Music", "score": 0.9}]},
                        {"t": 10, "tags": [{"label": "Synthesizer", "score": 0.3}, {"label": "Flute", "score": 0.1}]}])
        cs = L.check_missed(["electronic drums", "synth bass", "synth pads"], "A male singer in Hindi.", an)
        self.assertEqual(sorted(c["claim"] for c in cs), ["nothing about guitar", "nothing about sitar"])
        self.assertTrue(all(c["agrees"] is False and c["topic"] == "missed" for c in cs))
        self.assertIn("0.36 at 0:00", [c for c in cs if "sitar" in c["claim"]][0]["measured"])
        self.assertEqual(L.check_missed(["sitar", "acoustic guitar", "drums", "bass", "synths"], "A singer.", an), [])
        self.assertEqual(L.check_missed([], "", an), [])                      # quick notes list no instruments: nothing to miss
        vs = L.check_missed(["drums", "bass", "guitar", "sitar", "synthesizer"], "No vocals.", an)
        self.assertEqual([c["claim"] for c in vs], ["nothing about vocals"])

    def test_keys_a_fifth_apart_get_their_own_note(self):
        c = L.check_key((4, "minor"), (11, "minor"))                          # E minor against B minor
        self.assertFalse(c["agrees"])
        self.assertIn("fifth", c["note"])

    def test_length_and_timeline_are_checked(self):
        n = L.build_notes({"summary": REAL_SUMMARY, "structure": REAL_STRUCTURE}, ANALYSIS, {}, 90.0)
        by = dict((c["topic"], c) for c in n["checks"])
        self.assertFalse(by["duration"]["agrees"])
        self.assertFalse(by["structure"]["agrees"])
        self.assertIn("2 listed sections", by["structure"]["note"])
        self.assertNotIn("1:58", n["structure"])
        self.assertTrue(by["tempo"]["agrees"])                    # 120 against 122.5
        self.assertTrue(by["key"]["agrees"])                      # B-flat minor both ways

    def test_notes_end_to_end(self):
        n = L.build_notes(RAW, ANALYSIS, {"language": "hindi"}, 90.0)
        for key in ("summary", "genre", "tempo_feel", "instruments", "vocals", "mood", "structure", "production", "strengths",
                    "weaknesses", "suggestions", "checks", "unchecked"):
            self.assertIn(key, n)
        self.assertEqual(n["genre"]["primary"], "Deep House")
        self.assertEqual(n["tempo_feel"], "61 BPM · 4/4 · Db major · straight four-on-the-floor")
        topics = {}
        for c in n["checks"]:
            self.assertIn(c["agrees"], (True, False))
            self.assertTrue(c["claim"] and c["measured"])
            topics.setdefault(c["topic"], []).append(c)
        self.assertEqual([c["agrees"] for c in topics["tempo"]], [False, True])       # 61 (half-time) and the summary's 122
        self.assertFalse(topics["key"][0]["agrees"])
        self.assertTrue(topics["meter"][0]["agrees"])
        self.assertFalse(topics["language"][0]["agrees"])                             # Punjabi heard, Hindi written
        self.assertTrue(topics["vocals"][0]["agrees"])
        json.dumps(n)

    def test_no_analysis_means_no_verdicts(self):
        n = L.build_notes(RAW, None, {})
        self.assertEqual(n["checks"], [])
        self.assertTrue(n["unchecked"])

    def test_quick_notes_still_pick_up_claims(self):
        n = L.build_notes(dict((k, RAW[k]) for k in L.QUICK), ANALYSIS, {})
        self.assertEqual(n["tempo_feel"], "122 BPM")
        self.assertEqual([c["topic"] for c in n["checks"]], ["tempo"])
        self.assertEqual(n["instruments"], [])


class Module(unittest.TestCase):
    def setUp(self):
        self.songs, self.tmp = S.SONGS, tempfile.mkdtemp(prefix="listen-songs-")
        S.SONGS = self.tmp
        self.sid = "20260101-000000-test"
        self.d = os.path.join(self.tmp, self.sid)
        os.makedirs(self.d)
        S.write_json(os.path.join(self.d, "meta.json"), {"id": self.sid, "title": "T"})

    def tearDown(self):
        S.SONGS = self.songs
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_registered_with_licence(self):
        info = S.lab_info()["modules"]["listen"]
        self.assertEqual(info["jobs"], ["ask", "listen"])
        self.assertEqual(info["get"], ["notes"])
        caps = info["caps"]
        self.assertIsInstance(caps["installed"], bool)
        self.assertIn("non-commercial", caps["license"])
        self.assertEqual(len(caps["depths"]["quick"]), 3)
        self.assertEqual(S.rights.LICENSES["music_flamingo"]["outputs"], "analysis")
        json.dumps(caps)

    def test_questions_are_focused_and_capped(self):
        ids = [q["id"] for q in L.QUESTIONS]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(len(set(q["label"] for q in L.QUESTIONS)), len(ids))
        for q in L.QUESTIONS:
            self.assertLessEqual(q["max_tokens"], 256)
        for qid in L.QUICK:
            self.assertIn(qid, ids)

    def test_notes_endpoint_and_bad_input(self):
        self.assertEqual(L.get_notes({"song": self.sid}), {})
        S.write_json(os.path.join(self.d, "listen.json"), {"summary": "x"})
        self.assertEqual(L.get_notes({"song": self.sid}), {"summary": "x"})
        self.assertEqual(S.lab_call("GET", "listen", "notes", {"song": "../x"})[1], 400)
        with self.assertRaises(ValueError):
            L.job_listen(S.Job("listen", {"song": self.sid, "depth": "deep"}))
        with self.assertRaises(ValueError):
            L.job_ask(S.Job("ask", {"song": self.sid, "question": "  "}))
        with self.assertRaises(ValueError):
            L.job_listen(S.Job("listen", {"song": self.sid}))                 # no audio

    def test_a_star_during_the_save_is_kept(self):
        other = threading.Thread(target=lambda: [S.update_meta(self.sid, lambda m: m.update(n=m.get("n", 0) + 1)) for _ in range(300)])
        other.start()
        while other.is_alive():
            L._add_tool(self.sid, "music_flamingo", {"mood": ["warm"]})
        self.assertEqual(S.read_json(os.path.join(self.d, "meta.json")).get("n"), 300)

    def run_job(self, fn, **params):
        job = S.Job("listen", dict(params, song=self.sid))
        try:
            fn(job)
        finally:
            job.cleanup()

    def test_listen_then_ask_with_a_stand_in_engine(self):
        subprocess.run([S.audiolab.FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", "sine=f=220:d=3", os.path.join(self.d, "song.wav")], check=True)

        def engine(job, args, label, log):
            with open(log, "w") as f:
                for r in S.read_json(args[args.index("--request-sequence") + 1]):
                    f.write("request_id=%s\ntext_output=Warm trap drums in F# major.\nmetrics.x=1\n" % r["id"])
        with mock.patch.object(S, "run_cli", engine), mock.patch.object(L, "model_path", lambda: __file__):
            self.run_job(L.job_listen, depth="quick")
            self.run_job(L.job_ask, question="drums?")
        notes = L.get_notes({"song": self.sid})
        self.assertEqual((notes["summary"], notes["qa"][0]["a"]), ("Warm trap drums in F# major.",) * 2)
        self.assertEqual(S.read_json(os.path.join(self.d, "meta.json"))["tools_used"], ["music_flamingo"])
        with mock.patch.object(L, "model_path", lambda: __file__), mock.patch.object(S.audiolab, "_run", return_value=mock.Mock(returncode=1, stderr="bad file")):
            with self.assertRaisesRegex(RuntimeError, "could not decode"):
                self.run_job(L.job_listen)
        self.assertEqual([x for x in os.listdir(self.tmp) if x.startswith(".")], [])

    def test_meta_update_touches_only_its_keys(self):
        L._add_tool(self.sid, "music_flamingo", {"genre": {"primary": "House"}, "mood": ["warm"], "summary": "s"})
        L._add_tool(self.sid, "music_flamingo")
        meta = S.read_json(os.path.join(self.d, "meta.json"))
        self.assertEqual(meta, {"id": self.sid, "title": "T", "tools_used": ["music_flamingo"],
                                "listen": {"genre": {"primary": "House"}, "mood": ["warm"], "summary": "s"}})
        self.assertNotEqual(S.rights.commercial(meta)["light"], "red")       # analysis-only: never blocks a release


@unittest.skipUnless(SLOW, "model run: set LAB_SLOW=1")
class Slow(unittest.TestCase):
    """Quick notes and one free question on a 30 s cut of the module's test song, in a throwaway library."""
    SRC = os.path.join(S.SONGS, "20261203-223845-bf57", "song.wav")

    def setUp(self):
        self.songs, self.tmp = S.SONGS, tempfile.mkdtemp(prefix="listen-slow-")
        self.sid = "20260101-000000-slow"
        self.d = os.path.join(self.tmp, self.sid)
        os.makedirs(self.d)
        subprocess.run([S.audiolab.FFMPEG, "-v", "error", "-y", "-ss", "40", "-t", "30", "-i", self.SRC, os.path.join(self.d, "song.wav")], check=True)
        S.write_json(os.path.join(self.d, "meta.json"), {"id": self.sid, "title": "Slow test", "has_audio": True})
        S.SONGS = self.tmp

    def tearDown(self):
        S.SONGS = self.songs
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_listen_then_ask(self):
        r = S.run_inline("listen", {"song": self.sid, "depth": "quick"}).result
        self.assertEqual(r["song"], self.sid)
        notes = L.get_notes({"song": self.sid})
        self.assertTrue(notes["summary"])
        self.assertTrue(notes["genre"]["primary"])
        self.assertEqual(len(notes["raw"]), 3)
        a = S.run_inline("ask", {"song": self.sid, "question": "Is there a singer?"}).result
        self.assertTrue(a["answer"])
        notes = L.get_notes({"song": self.sid})
        self.assertEqual(notes["qa"][-1]["q"], "Is there a singer?")
        self.assertTrue(notes["summary"])                                      # asking keeps the notes
        meta = S.read_json(os.path.join(self.d, "meta.json"))
        self.assertEqual(meta["tools_used"], ["music_flamingo"])
        self.assertEqual(sorted(meta["listen"]), ["genre", "mood", "summary"])


if __name__ == "__main__":
    unittest.main()
