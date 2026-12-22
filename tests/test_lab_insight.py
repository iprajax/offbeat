"""Song insight (lab/insight.py): chord names, Roman numerals, borrowed chords, cadences, loops, ABC melody parsing,
MIDI writing/reading, structure agreement, "sounds like" scoring, tagger groups. Fast: no model, no audio.
LAB_SLOW=1 also runs the numpy tool on the test song (structure, chords, MIDI)."""
import json, os, shutil, subprocess, sys, tempfile, threading, time, types, unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import emotion  # noqa: E402
from lab import insight as I  # noqa: E402
from tools import analyze_track  # noqa: E402

ABC = """X:1
T:
M:4/4
L:1/8
Q:1/4=120
V: Vocal clef=treble name="Vocal Melody" snm="Vocal"
V: Ins clef=treble name="Ins Melody" snm="Inst."
K:Bbm
% intro
V: Vocal
Z2|
V: Ins
B,4 D2 F2|"Gb"G8|
% verse
V: Vocal
"Bbm"B2 c2 d2 =d2|"Gb"d4- d2 z2|"Ebm"(3efg e2 c>B A2|
V: Ins
Z3|
% chorus
V: Vocal
"Bbm"[Bdf]4 ^c4|"Gb"Z|
V: Ins
Z2|
"""


def fake_studio(songs_dir):
    s = types.SimpleNamespace()
    s.SONGS = songs_dir
    s.song_dir = lambda sid: os.path.join(songs_dir, sid)

    def read_json(p, default=None):
        try:
            with open(p) as f:
                return json.load(f)
        except (OSError, ValueError):
            return default
    s.read_json = read_json
    s.log = lambda *a: None
    s.TOOLS = {}
    return s


class Chords(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(I.parse_chord("Bbm")["quality"], "min")
        for k, want in (("Bbm", (10, "minor")), ("F# minor", (6, "minor")), ("A major", (9, "major")), ("Eb", (3, "major")), ("D mixolydian", (2, "major")),
                        ("Dmix", (2, "major")), ("Ddor", (2, "minor")), ("E phrygian", (4, "minor")), ("B loc", (11, "minor")), ("F lydian", (5, "major")), ("none", None)):
            self.assertEqual(I.parse_key(k), want, k)
        self.assertEqual(I.parse_chord("Bbm")["tones"], [10, 1, 5])
        self.assertEqual(I.parse_chord("F#7")["tones"], [6, 10, 1, 4])
        self.assertEqual(I.parse_chord("Cmaj7")["quality"], "maj7")
        self.assertEqual(I.parse_chord("Bdim")["quality"], "dim")
        self.assertEqual(I.parse_chord("Esus4")["tones"], [4, 9, 11])
        self.assertEqual(I.parse_chord("C/E")["bass"], 4)
        self.assertIsNone(I.parse_chord("N"))

    def test_keys(self):
        self.assertEqual(I.parse_key("Bbm"), (10, "minor"))
        self.assertEqual(I.parse_key("C# minor"), (1, "minor"))
        self.assertEqual(I.parse_key("Eb"), (3, "major"))
        self.assertEqual(I.parse_key("A major"), (9, "major"))
        self.assertEqual(I.key_name(10, "minor"), "Bbm")
        self.assertEqual(I.key_name(6, "minor"), "F#m")

    def test_roman_minor(self):
        t, m = 10, "minor"
        got = [I.roman(I.parse_chord(c), t, m) for c in ("Bbm", "Gb", "Ebm", "Db", "Ab", "F", "Fm", "Cdim")]
        self.assertEqual(got, ["i", "VI", "iv", "III", "VII", "V", "v", "ii°"])
        self.assertEqual(I.classify_chord(I.parse_chord("F"), t, m)[0], "diatonic")     # harmonic minor V
        self.assertEqual(I.classify_chord(I.parse_chord("Eb"), t, m)[0], "borrowed")    # major IV (Dorian colour)
        self.assertIn("parallel major", I.classify_chord(I.parse_chord("Eb"), t, m)[1])

    def test_roman_major(self):
        t, m = 0, "major"
        self.assertEqual(I.roman(I.parse_chord("Bb"), t, m), "bVII")
        self.assertEqual(I.classify_chord(I.parse_chord("Bb"), t, m)[0], "borrowed")
        self.assertIn("parallel minor", I.classify_chord(I.parse_chord("Fm"), t, m)[1])
        kind, note = I.classify_chord(I.parse_chord("D"), t, m)
        self.assertEqual((kind, note.split()[0]), ("secondary", "V/V"))
        self.assertEqual(I.classify_chord(I.parse_chord("Gb"), t, m)[0], "chromatic")
        self.assertEqual(I.classify_chord(I.parse_chord("G7"), t, m)[0], "diatonic")

    def test_harmony_summary_and_loops(self):
        seq = ["Am", "F", "C", "G"] * 4
        ch = [[i * 2.0, i * 2.0 + 2, c] for i, c in enumerate(seq)]
        h = I.harmony(ch, 9, "minor", [], 2.0)
        self.assertTrue(h["summary"].startswith("i–VI–III–VII loop in A minor"), h["summary"])
        self.assertEqual(h["loops"][0]["count"], 13)
        self.assertEqual(h["borrowed"], [])
        self.assertTrue(any(c["kind"] == "subtonic" for c in h["cadences"]))    # G -> Am

    def test_rotation_counts_once(self):
        seq = ["Gb", "Ebm", "Gb", "Bbm"] * 3
        ch = [[i * 2.0, i * 2.0 + 2, c] for i, c in enumerate(seq)]
        h = I.harmony(ch, 10, "minor", [], 2.0)
        self.assertEqual(h["loops"][0]["roman"], "i–VI–iv–VI")

    def test_loop_period(self):
        self.assertEqual(I.loops(["i", "VI", "VII"] * 4)[0]["roman"], "i–VI–VII")
        self.assertEqual(I.loops(["I", "vi7"] * 5)[0]["roman"], "I–vi7")
        self.assertIsNone(I.loop_period(["i", "VI", "VII", "iv", "III"]))

    def test_cadences(self):
        ch = [[0, 2, "C"], [2, 4, "F"], [4, 6, "C"], [6, 8, "G"], [8, 10, "C"], [10, 12, "G"], [12, 14, "Am"],
              [14, 18, "G"]]
        cad = I.harmony(ch, 0, "major", [18.0], 2.0)["cadences"]
        kinds = [c["kind"] for c in cad]
        self.assertEqual(kinds, ["plagal", "authentic", "deceptive", "half"])
        self.assertTrue(cad[-1]["at_section_end"])

    def test_agreement(self):
        a = [[0, 4, "Am"], [4, 8, "F"]]
        b = [[0, 4, "A"], [4, 8, "F"]]
        ag = I.agreement_chords(a, b, step=0.5)
        self.assertEqual((ag["exact_pct"], ag["root_pct"]), (50.0, 100.0))


class Abc(unittest.TestCase):
    def test_key_signature(self):
        self.assertEqual(I.key_signature("Bbm"), {"B": -1, "E": -1, "A": -1, "D": -1, "G": -1})
        self.assertEqual(len(I.key_signature("D#m")), 6)
        self.assertEqual(I.key_signature("Dmix"), {"F": 1})
        self.assertEqual(I.key_signature("C"), {})
        self.assertEqual(set(I.key_signature("Gb").values()), {-1})

    def test_melody(self):
        notes, qpm = I.abc_notes(ABC, "Vocal")
        self.assertEqual(qpm, 120.0)
        bar = 2.0                                       # 4/4 at 120
        pitches = [n[2] for n in notes]
        # verse: Bb C Db D(natural) Db(tied) | triplet Eb F Gb, Eb, C> Bb< Ab | chord top F, C#
        self.assertEqual(pitches, [70, 72, 73, 74, 73, 75, 77, 78, 75, 72, 70, 68, 77, 73])
        self.assertAlmostEqual(notes[0][0], 2 * bar)    # after the 2-bar rest
        self.assertAlmostEqual(notes[4][1] - notes[4][0], 1.5)    # d4- d2 tied: 6 eighths
        self.assertAlmostEqual(notes[5][1] - notes[5][0], 1 / 6.0, places=3)   # triplet eighth
        self.assertAlmostEqual(notes[9][1] - notes[9][0], 0.375)  # c>  dotted
        self.assertAlmostEqual(notes[10][1] - notes[10][0], 0.125)
        ins, _ = I.abc_notes(ABC, "Ins")
        self.assertEqual([n[2] for n in ins], [58, 61, 65, 66])

    def test_sections(self):
        secs = I.score_sections(ABC, 1.4, 30.0)
        self.assertEqual([s["name"] for s in secs], ["intro", "verse", "chorus"])
        self.assertEqual(secs[0]["t0"], 0.0)
        self.assertAlmostEqual(secs[1]["t0"], 4.0 - 1.4, places=2)
        self.assertEqual(secs[-1]["t1"], 30.0)
        ch = I.score_chords(ABC, 1.4, 30.0)
        self.assertEqual(ch[0][2], "Bbm")
        self.assertAlmostEqual(ch[0][0], 2.6, places=2)


class Midi(unittest.TestCase):
    def test_roundtrip(self):
        d = tempfile.mkdtemp()
        try:
            p = os.path.join(d, "t.mid")
            tracks = [{"name": "melody", "channel": 0, "program": 73, "notes": [(0, 0.5, 60, 90), (0.5, 1, 62, 90)]},
                      {"name": "drums", "channel": 9, "program": None, "notes": [(i * 0.5, i * 0.5 + 0.05, 36, 100)
                                                                                 for i in range(200)]}]
            I.write_smf(p, tracks, 122.0, (4, 4))
            r = I.read_smf(p)
            self.assertEqual(r["format"], 1)
            self.assertEqual(r["ppq"], 480)
            self.assertAlmostEqual(r["tempo_bpm"], 122.0, places=1)
            self.assertEqual([(t["name"], t["notes"]) for t in r["tracks"]], [("tempo", 0), ("melody", 2), ("drums", 200)])
            self.assertEqual(r["tracks"][2]["channels"], [9])
        finally:
            shutil.rmtree(d)

    def test_vlq(self):
        self.assertEqual(I.vlq(0), b"\x00")
        self.assertEqual(I.vlq(127), b"\x7f")
        self.assertEqual(I.vlq(128), b"\x81\x00")
        self.assertEqual(I.vlq(0x0FFFFFFF), b"\xff\xff\xff\x7f")


class Structure(unittest.TestCase):
    def test_boundaries(self):
        secs = [{"name": "intro", "t0": 0, "t1": 30}, {"name": "verse", "t0": 30, "t1": 60},
                {"name": "chorus", "t0": 60, "t1": 90}, {"name": "verse", "t0": 90, "t1": 120}]
        ag = I.boundary_agreement(secs, [29.0, 45.0, 93.5], 2.0, 120.0)
        self.assertEqual((ag["hits"], ag["score_boundaries"], ag["detected"]), (1, 3, 3))
        self.assertAlmostEqual(ag["recall"], 1 / 3.0, places=3)
        self.assertEqual([m["name"] for m in ag["missed"]], ["chorus", "verse"])
        self.assertEqual(ag["extra"], [45.0, 93.5])
        self.assertGreater(ag["chance_recall"], 0)

    def test_labels(self):
        secs = [{"name": "verse", "t0": 0, "t1": 10}, {"name": "chorus", "t0": 10, "t1": 20},
                {"name": "verse", "t0": 20, "t1": 30}]
        segs = [{"t0": 0, "t1": 10, "label": "A"}, {"t0": 10, "t1": 20, "label": "B"}, {"t0": 20, "t1": 30, "label": "A"}]
        pairs, pct, lab = I.label_agreement(secs, segs)
        self.assertEqual((pairs, pct, lab), (3, 100.0, ["A", "B", "A"]))
        segs[2]["label"] = "C"
        self.assertAlmostEqual(I.label_agreement(secs, segs)[1], 66.7)


class Similar(unittest.TestCase):
    V = {"bpm": 120.0, "tonic": 9, "mode": "minor", "key": "Am", "mfcc_mean": [1.0] * 13, "mfcc_std": [2.0] * 13,
         "band_balance_db": [-4, -5, -10, -8, -18, -24], "lufs": -12.0, "lra": 5.0, "valence": 0.1, "arousal": 0.3,
         "onsets_per_s": 2.0, "centroid_hz": 600.0, "groove": {"grid": [1, 0, 0, 0] * 12, "offbeat": 0.5},
         "tags": {"House music": 0.3, "Techno": 0.1}, "rms_db": -12.0}
    STATS = {"mfcc_mean": [(1.0, 1.0)] * 13, "mfcc_std": [(2.0, 1.0)] * 13}

    def test_identical(self):
        score, parts = I.similarity(self.V, dict(self.V), self.STATS)
        self.assertAlmostEqual(score, 1.0)
        self.assertEqual(I.reason(self.V, dict(self.V), parts).split(",")[0], "same key and tempo")

    def test_parts(self):
        self.assertEqual(I.key_sim({"tonic": 9, "mode": "minor"}, {"tonic": 0, "mode": "major"}), 0.85)   # relative
        self.assertEqual(I.key_sim({"tonic": 9, "mode": "minor"}, {"tonic": 9, "mode": "major"}), 0.7)    # parallel
        self.assertGreater(I.tempo_sim({"bpm": 120}, {"bpm": 60}), 0.4)                                  # half time
        self.assertEqual(I.tempo_sim({"bpm": 120}, {"bpm": 90}), 0.0)
        b = dict(self.V, centroid_hz=900.0, bpm=128.0)
        score, parts = I.similarity(self.V, b, self.STATS)
        self.assertLess(score, 1.0)
        r = I.reason(self.V, b, parts)
        self.assertIn("brighter", r)
        self.assertIn("faster", r)
        none = dict(self.V, valence=None, tags=None)
        self.assertIsNone(I.similarity(self.V, none, self.STATS)[1]["mood"])

    def test_fingerprint(self):
        fp = ["9000000000%02d" % (i % 90) for i in range(60)]
        self.assertAlmostEqual(I.fingerprint_match(fp, list(fp)), 1.0)
        other = ["0009000000%02d" % (i % 90) for i in range(60)]
        self.assertLess(I.fingerprint_match(fp, other), 0.9)

    def test_lineage(self):
        d = tempfile.mkdtemp()
        try:
            for sid, parent in (("a", None), ("b", "a"), ("c", "b")):
                os.makedirs(os.path.join(d, sid))
                with open(os.path.join(d, sid, "meta.json"), "w") as f:
                    json.dump({"parent": parent}, f)
            I.S = fake_studio(d)
            self.assertEqual(I.lineage_root("c"), "a")
        finally:
            shutil.rmtree(d)


class Tagger(unittest.TestCase):
    def test_groups(self):
        g = I.group_scores({"Male singing": 0.4, "Sitar": 0.2, "Synthesizer": 0.05})
        self.assertEqual((g["vocals"], g["sitar"], g["synth"], g["tabla"]), (0.4, 0.2, 0.05, 0.0))
        names = [x[0] for x in I.GROUPS]
        self.assertEqual(len(names), len(set(names)))
        for want in ("vocals", "drums", "bass", "guitar", "sitar", "tabla", "flute", "piano", "synth", "strings"):
            self.assertIn(want, names)

    def test_spans_and_agreement(self):
        self.assertEqual(I.spans([1, 3, 5, 7], [True, True, False, True], 2.0, 3.0), [[0.0, 4.0], [6.0, 8.0]])
        ag = I.stem_agreement([0.5, 0.5, 0.0, 0.0], [-20, -20, -80, -80], [-14, -14, -14, -14])
        self.assertEqual(ag["agree_pct"], 100.0)
        self.assertGreater(ag["corr"], 0.9)

    def test_timeline(self):
        rows = [{"Male singing": 0.5, "Drum kit": 0.3}, {"Drum kit": 0.3}, {}]
        doc = I.build_timeline("x", [1.5, 3.5, 5.5], {"mix": rows}, {}, 3.0, 2.0)
        by = dict((g["name"], g) for g in doc["groups"])
        self.assertEqual(by["vocals"]["active"], [True, False, False])
        self.assertEqual(by["drums"]["active_pct"], 66.7)
        self.assertIn({"group": "vocals", "t0": 0.5, "t1": 2.5}, doc["spans"])


    def test_stem_activity(self):
        rows = [{"Drum kit": 0.01}, {"Drum kit": 0.01}, {"Synthesizer": 0.3}]
        lv = {"mix": [-12, -12, -12], "drums": [-14, -70, -14]}
        doc = I.build_timeline("x", [1.5, 3.5, 5.5], {"mix": rows}, lv, 3.0, 2.0)
        by = dict((g["name"], g) for g in doc["groups"])
        self.assertEqual((by["drums"]["source"], by["drums"]["active"]), ("stem", [True, False, True]))
        self.assertEqual(by["drums"]["stem_db"], [-2, -58, -2])
        self.assertEqual((by["synth"]["source"], by["synth"]["active"]), ("tagger", [False, False, True]))
        self.assertEqual(doc["agreement"]["drums"]["agree_pct"], 33.3)


class Wiring(unittest.TestCase):
    def test_endpoints(self):
        self.assertEqual(set(I.GET), {"structure", "chords", "midi", "instruments", "similar", "library-map"})
        self.assertEqual(set(I.JOBS), {"instruments", "insight-index", "insight"})
        self.assertEqual(I.FEATURES_VERSION, int(self.tool_version()))

    @staticmethod
    def tool_version():
        with open(I.TOOL) as f:
            return f.read().split("VERSION = ")[1].split()[0]


class Library(unittest.TestCase):
    """The real studio helpers on a throw-away library."""

    def setUp(self):
        import songstudio as S
        self.S, self.old, self.songs = S, I.S, S.SONGS
        self.tmp = S.SONGS = tempfile.mkdtemp(prefix="insight-songs-")
        I.S = S
        self.addCleanup(self.restore)

    def restore(self):
        self.S.SONGS, I.S = self.songs, self.old
        shutil.rmtree(self.tmp, ignore_errors=True)

    def song(self, sid, audio="sine=f=220:d=6:r=44100", **meta):
        d = os.path.join(self.tmp, sid)
        os.makedirs(d)
        if audio:
            subprocess.run([self.S.audiolab.FFMPEG, "-v", "error", "-f", "lavfi", "-i", audio, "-t", "6", os.path.join(d, "song.wav")], check=True)
        self.S.write_json(os.path.join(d, "meta.json"), dict({"id": sid, "title": sid}, **meta))
        return d

    def fake_uv(self, body, cached=False):
        p = os.path.join(self.tmp, ".uv")
        with open(p, "w") as f:                                     # "-c ''" = is it in the cache?
            f.write('#!/bin/sh\ncase "$*" in *" -c ") exit %d;; esac\n' % (not cached) + body)
        os.chmod(p, 0o755)
        m = mock.patch.object(I, "uv_bin", lambda: p)
        m.start()
        self.addCleanup(m.stop)

    def test_the_new_music_model_plays_from_its_own_score(self):
        for engine, kind, lead in (("ace_music", "score", self.S.score_lead(ABC)), ("yue2", "score", self.S.score_lead(ABC)), (None, "score", self.S.score_lead(ABC)), ("ace_step", None, 0.0)):
            d = self.song("s-%s" % engine, None, engine=engine)
            with open(os.path.join(d, "score.abc"), "w") as f:
                f.write(ABC)
            self.assertEqual(I.score_source(d)[1:], (kind, lead), engine)

    def test_a_chatty_tool_does_not_block(self):
        self.fake_uv("head -c 300000 /dev/zero | tr '\\0' 'w' >&2\necho '{\"ok\": true}'\n")
        done = []
        t = threading.Thread(target=lambda: done.append(I.run_tool(["x"])), daemon=True)
        t.start()
        t.join(10)
        self.assertEqual(done, ['{"ok": true}\n'])

    def test_a_silent_tool_is_stopped_with_its_children(self):
        self.fake_uv("sleep 30 &\necho $! > %s/pid\nwait\n" % self.tmp)
        t0 = time.time()
        with self.assertRaisesRegex(RuntimeError, "did not finish"):
            I.run_tool(["x"], timeout=3)
        self.assertLess(time.time() - t0, 12)
        with open(os.path.join(self.tmp, "pid")) as f:
            pid = int(f.read())
        time.sleep(0.3)
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)

    def test_a_cached_tool_needs_no_network(self):
        body = 'case "$*" in *--offline*) echo cached;; *) echo "Failed to fetch: https://pypi.org/simple/numpy/" >&2; exit 2;; esac\n'
        self.fake_uv(body, cached=True)
        self.assertEqual(I.run_tool(["x"]), "cached\n")
        self.fake_uv('case "$*" in *--offline*) exit 2;; *) echo fetched;; esac\n')
        self.assertEqual(I.run_tool(["x"]), "fetched\n")

    def test_a_failing_tool_says_why(self):
        self.fake_uv("echo 'no numpy here' >&2\nexit 3\n")
        with self.assertRaisesRegex(RuntimeError, "no numpy here"):
            I.run_tool(["x"])

    def test_indexing_skips_a_song_that_is_still_being_made(self):
        self.song("20990101-000000-aaaa")
        self.song(".work-20990101-000001-bbbb")
        self.fake_uv("exit 1\n")
        job = self.S.Job("insight-index", {})
        with self.assertRaisesRegex(RuntimeError, "insight tool failed"):      # it got as far as the tool
            I.job_index(job)

    def test_instruments_of_a_song_without_audio(self):
        self.song("s1", None)
        with mock.patch.object(I, "tagger_path", lambda: __file__):
            with self.assertRaisesRegex(ValueError, "no audio"):
                I.job_instruments(self.S.Job("instruments", {"song": "s1"}))

    def test_requests_at_the_same_time_write_whole_files(self):
        p, errors = os.path.join(self.tmp, "v.json"), []

        def write(k):
            try:
                for _ in range(100):
                    I._write_json(p, {"k": [k] * 2000})
                    with open(p) as f:
                        json.load(f)
            except Exception as e:
                errors.append(repr(e))
        ts = [threading.Thread(target=write, args=(k,)) for k in range(6)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        self.assertEqual(errors, [])

    @unittest.skipUnless(os.path.exists(I.uv_bin()), "needs uv")
    def test_a_silent_song_gives_valid_json(self):
        self.song("s1", "anullsrc=r=44100:cl=stereo", engine="ace_step")

        def no_constant(x):
            raise AssertionError("%s in a reply" % x)
        for r in (I.structure("s1"), I.chords("s1"), I.similar("s1")):
            json.loads(json.dumps(r), parse_constant=no_constant)
        for k in ("s2", "s3"):
            shutil.copytree(os.path.join(self.tmp, "s1"), os.path.join(self.tmp, k))      # three equal songs: no spread to map
        json.loads(json.dumps(I.library_map()), parse_constant=no_constant)

    @unittest.skipUnless(os.path.exists(I.uv_bin()), "needs uv")
    def test_the_tool_finds_ffmpeg_without_a_shell_path(self):
        self.song("s1")
        with mock.patch.dict(os.environ, {"PATH": "/usr/bin:/bin"}):
            self.assertEqual(I.structure("s1")["duration"], 6.0)


class Analysis(unittest.TestCase):
    """emotion.py + tools/analyze_track.py on small made-up songs."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="analysis-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        os.makedirs(os.path.join(self.dir, "stems"))

    def tone(self, name, expr):
        out = os.path.join(self.dir, name)
        subprocess.run([emotion.FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", expr, "-ac", "2", "-ar", "44100", out], check=True)
        return out

    def write(self, name, text):
        with open(os.path.join(self.dir, name), "w", encoding="utf-8") as f:
            f.write(text)

    def report(self, sections=None, title="T", **kw):
        res = analyze_track.analyse(self.dir, title, sections, **kw)
        with open(analyze_track.report(res, self.dir), encoding="utf-8") as f:
            return res, f.read()

    def test_score_timing(self):
        head = "X:1\nM:4/4\nL:1/8\nQ:1/4=120\nK:C\n"
        song = '% verse\nV: Vocal\n"C"z8|"G"z8|]\n% chorus\nV: Vocal\n"F"z8|]\n'
        ch, secs, _ = emotion.chords_from_abc("%%score V1\n" + head + "%%MIDI program 1\n" + song)
        self.assertEqual(ch, [(0.0, 2.0, "C"), (2.0, 4.0, "G"), (4.0, 6.0, "F")])            # "|]" is not a bar
        self.assertEqual(secs, [("verse", 0.0), ("chorus", 4.0)])                           # "%%" is not a section
        for q, bpm in (("120", 120), ("1/4=97.5", 97.5), ("1/8=120", 60), ("1/4=0", 100), ("0", 100), ("1/4", 100), ('1/4=90 "Slow"', 90)):
            self.assertEqual(emotion.chords_from_abc(head.replace("1/4=120", q) + song)[2], bpm, q)

    def test_a_song_shorter_than_the_window(self):
        for secs in (1, 3):
            self.tone("full.wav", "sine=f=220:d=%d" % secs)
            res, page = self.report()
            self.assertEqual([p["t"] for p in res["trajectory"]], [secs / 2.0])
            self.assertIn("</html>", page)

    def test_a_silent_song(self):
        self.tone("full.wav", "anullsrc=d=8")
        self.tone("stems/drums.wav", "anullsrc=d=8")
        res, page = self.report()
        self.assertEqual(res["groove"], {})                                                 # no drums: no invented 200 BPM
        json.loads(json.dumps(res), parse_constant=self.fail)
        self.assertNotIn("None", page.split("<h2>Method")[0])

    def test_unreadable_audio_is_an_error_not_silence(self):
        self.write("full.wav", "not audio")
        with self.assertRaisesRegex(RuntimeError, "could not read full.wav"):
            emotion.envelopes(os.path.join(self.dir, "full.wav"))

    def test_text_in_the_report_stays_text(self):
        bad = "</script><img src=x onerror=alert(1)>"
        self.tone("full.wav", "sine=f=220:d=8")
        self.write("score.abc", 'X:1\nM:4/4\nQ:1/4=120\nK:<i>Am\n% verse\nV: Vocal\n"Am"z8|\n')
        self.write("lyrics_chunks.json", json.dumps([{"t0": 0, "t1": 8, "text": "hello there my friend " + bad}]))
        self.write("tags.json", json.dumps([{"t": 0, "tags": [{"label": "Music", "score": 1}, {"label": bad, "score": 0.5}]}]))
        _, page = self.report([(bad, 0.0)], 'दिल "की" ' + bad)
        self.assertNotIn("<img", page)
        self.assertNotIn("<i>", page)
        self.assertEqual(page.count("</script>"), 1)
        data = page.split("LY=")[1].split(",SEC=")[0]
        self.assertTrue(json.loads(data)[0]["text"].endswith(bad))
        node = shutil.which("node")
        if node:                                                                            # the hover card builds HTML too
            js = page.split("<script>")[1].split("</script>")[0].split("function show")[0]
            out = subprocess.run([node, "-e", "const document={getElementById(){}};" + js + "console.log(info(0))"], capture_output=True, text=True, timeout=30)
            self.assertIn("feels", out.stdout, out.stderr)
            self.assertNotIn("<img", out.stdout)

    def test_chords_follow_the_audio_of_a_generated_song(self):
        self.tone("full.wav", "sine=f=220:d=8")
        self.write("score.abc", 'X:1\nM:4/4\nQ:1/4=120\nK:C\n% verse\nV: Vocal\n"C"z8|"G"z8|\n% chorus\nV: Vocal\n"F"z8|"C"z8|\n')
        res, _ = self.report(lead=1.4)
        self.assertEqual([c[:2] for c in res["chords"]], [(0.0, 0.6), (0.6, 2.6), (2.6, 4.6), (4.6, 6.6)])


@unittest.skipUnless(os.environ.get("LAB_SLOW"), "set LAB_SLOW=1 to run the numpy tool on the test song")
class Slow(unittest.TestCase):
    SID = "20261203-223845-bf57"

    def test_song(self):
        import songstudio as S
        I.register(S)
        st = I.structure(self.SID)
        self.assertGreaterEqual(len(st["segments"]), 2)
        self.assertLessEqual(st["ssm"]["size"], 200)
        ch = I.chords(self.SID)
        self.assertEqual(ch["key"]["name"], "Bbm")
        m = I.midi_export(self.SID)
        self.assertTrue(m["check"]["ok"])


if __name__ == "__main__":
    unittest.main()
