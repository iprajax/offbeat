"""Vocal lab tests (stdlib unittest + ffmpeg; the two numpy tools run through uv when it is installed).
No model runs unless LAB_SLOW=1. Run: python3 -m unittest tests.test_lab_vocal -v"""
import json, math, os, shutil, subprocess, sys, tempfile, threading, time, unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import songstudio as S  # noqa: E402
from lab import vocal  # noqa: E402

vocal.register(S)
UV = vocal.uv_bin()
SLOW = os.environ.get("LAB_SLOW") == "1"
TEST_SONG = "20261205-075438-dd3a"


def hz(midi, cents=0.0):
    return 440.0 * 2 ** ((midi - 69 + cents / 100.0) / 12.0)


def contour(spans, seconds):
    """spans: [(t0, t1, midi, cents)] -> 50 fps contour, 0 where nobody sings."""
    out = [0.0] * int(seconds * 50)
    for t0, t1, m, c in spans:
        for i in range(int(round(t0 * 50)), int(round(t1 * 50))):
            out[i] = hz(m, c)
    return out


def raw(spans):
    return [{"pitch": m, "start": t0, "end": t1, "word_index": i + 1} for i, (t0, t1, m, _) in enumerate(spans)]


def rb(path):
    with open(path, "rb") as f:
        return f.read()


def lavfi(path, graph, sr=44100):
    subprocess.run([S.audiolab.FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", graph, "-ar", str(sr), "-ac", "1",
                    "-c:a", "pcm_s16le", path], check=True)


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def np_run(script, *args):
    return subprocess.run([UV, "run", "--python", "3.12", "--with", "numpy", "python", os.path.join(ROOT, "tools", script)]
                          + list(args), capture_output=True, text=True, timeout=300)


class Keys(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(vocal.parse_key("B minor"), (11, "minor"))
        self.assertEqual(vocal.parse_key("C#m"), (1, "minor"))
        self.assertEqual(vocal.parse_key("Bb major"), (10, "major"))
        self.assertEqual(vocal.parse_key("E flat major"), (3, "major"))
        self.assertEqual(vocal.parse_key("Ador"), (9, "dorian"))
        self.assertEqual(vocal.parse_key("A blues"), (9, "major"))        # not A flat
        self.assertIsNone(vocal.parse_key(""))
        self.assertIsNone(vocal.parse_key("H minor"))

    def test_scales(self):
        self.assertEqual(sorted(vocal.scale_pcs((0, "major"))), [0, 2, 4, 5, 7, 9, 11])
        self.assertEqual(vocal.scale_pcs((9, "minor")), vocal.scale_pcs((0, "major")))
        self.assertEqual(vocal.scale_pcs((9, "dorian")), vocal.scale_pcs((7, "major")))
        self.assertEqual(vocal.nearest_in_scale(61.4, vocal.scale_pcs((0, "major"))), 62)
        self.assertEqual(vocal.nearest_in_scale(60.9, vocal.scale_pcs((0, "major"))), 60)

    def test_estimate(self):
        hist = [0.0] * 12
        for pc, w in ((1, 23), (3, 8), (4, 4), (6, 5), (8, 8), (11, 6)):      # the test song's sung notes
            hist[pc] = w
        self.assertEqual(vocal.estimate_key(hist), (1, "minor"))
        self.assertIsNone(vocal.estimate_key([0.0] * 12))

    def test_declared_key_is_checked_against_the_notes(self):
        hist = [0.0] * 12
        for pc, w in ((1, 23), (3, 8), (4, 4), (6, 5), (8, 8), (11, 6)):
            hist[pc] = w
        k, src, cands = vocal.pick_key(hist, [("B minor", "song")])           # asked for, but not what was sung
        self.assertEqual((vocal.key_name(k), src), ("C# minor", "estimated"))
        self.assertEqual(cands[0]["key"], "B minor")
        k, src, _ = vocal.pick_key(hist, [("C#m", "score"), ("B minor", "song")])
        self.assertEqual((vocal.key_name(k), src), ("C# minor", "score"))
        self.assertEqual(vocal.pick_key([0.0] * 12, [])[0], None)


class Chunks(unittest.TestCase):
    def test_silence_is_skipped_and_pieces_stay_short(self):
        sil = [(0, 5.1), (8.5, 10.5), (62.1, 63.8), (64.6, 67.0), (67.6, 80.6), (146.8, None)]
        ch = vocal.plan_chunks(150.0, sil)
        self.assertTrue(all(b - a <= vocal.CHUNK + 1e-6 for a, b in ch))
        self.assertTrue(all(a2 >= b1 - 1e-6 for (_, b1), (a2, _) in zip(ch, ch[1:])))
        self.assertGreater(ch[0][0], 4.5)                                   # the silent intro is not sent
        self.assertFalse(any(a < 75 < b for a, b in ch))                    # nor the 13 s gap
        sung = sum(b - a for a, b in ch)
        self.assertTrue(120 < sung < 135, sung)
        for t in (6.0, 30.0, 61.0, 100.0, 146.0):                           # every sung moment is covered
            self.assertTrue(any(a <= t <= b for a, b in ch), t)

    def test_edges(self):
        self.assertEqual(vocal.plan_chunks(20.0, [(0, None)]), [])
        self.assertEqual(vocal.plan_chunks(10.0, []), [(0.0, 10.0)])
        ch = vocal.plan_chunks(100.0, [])                                   # no breath for 100 s: even pieces
        self.assertEqual(len(ch), 4)
        self.assertAlmostEqual(ch[0][1] - ch[0][0], 25.0, places=2)
        blip = vocal.plan_chunks(30.0, [(0, 10.0), (10.4, None)])
        self.assertEqual(len(blip), 1)
        self.assertGreaterEqual(blip[0][1] - blip[0][0], 0.69)


    def test_touching_chunks_get_a_crossfade(self):
        tails, leads = vocal.joins([(0.0, 25.0), (25.0, 50.0), (52.0, 60.0)])
        self.assertEqual(tails, [0.06, 0.0, 0.0])
        self.assertEqual(leads, [0.0, 0.06, 0.0])
        self.assertEqual(vocal.joins([]), ([], []))


class Measure(unittest.TestCase):
    def test_in_tune_singing_scores_high(self):
        spans = [(1.0, 1.6, 60, 3), (1.6, 2.2, 62, -4), (2.5, 3.5, 64, 2), (3.5, 4.0, 65, 0), (4.2, 5.2, 67, 5)]
        doc = vocal.measure(raw(spans), contour(spans, 6), key="C major")
        self.assertEqual([n["midi"] for n in doc["notes"]], [60, 62, 64, 65, 67])
        self.assertGreaterEqual(doc["pitch_score"], 97)
        self.assertEqual(doc["in_key_pct"], 100.0)
        self.assertEqual(doc["off"], [])
        self.assertEqual(doc["key"], "C major")
        self.assertEqual(doc["f0"]["hop"], 0.02)
        self.assertEqual(len(doc["f0"]["hz"]), 300)
        self.assertEqual((doc["range"]["low"], doc["range"]["high"]), (60.0, 67.0))
        for n in doc["notes"]:
            self.assertLess(abs(n["cents"]), 6)

    def test_off_notes_are_listed_and_cost_points(self):
        good = [(1.0, 1.6, 60, 0), (1.6, 2.2, 62, 0), (2.5, 3.5, 64, 0), (3.5, 4.0, 65, 0), (4.2, 5.2, 67, 0)]
        bad = [(1.0, 1.6, 60, 42), (1.6, 2.2, 62, -44), (2.5, 3.5, 64, 40), (3.5, 4.0, 65, 0), (4.2, 5.2, 67, -45)]
        a = vocal.measure(raw(good), contour(good, 6), key="C major")
        b = vocal.measure(raw(bad), contour(bad, 6), key="C major")
        self.assertEqual(len(b["off"]), 4)
        self.assertAlmostEqual(b["off"][0]["cents"], 42.0, delta=0.5)
        self.assertLess(b["pitch_score"], a["pitch_score"] - 40)
        self.assertGreater(b["mean_abs_cents"], 30)

    def test_out_of_key_notes_lower_in_key_pct(self):
        mids = [60, 62, 64, 65, 67, 69, 71, 61]                                # the C major scale, then a C#
        spans = [(1.0 + i, 2.0 + i, m, 0) for i, m in enumerate(mids)]
        doc = vocal.measure(raw(spans), contour(spans, 10), key="C major")
        self.assertEqual(doc["key"], "C major")
        self.assertEqual(doc["in_key_pct"], 87.5)
        self.assertEqual(doc["pitch_score"], 97)                               # 0.75 * 100 + 0.25 * 87.5

    def test_words_and_unsure_notes(self):
        spans = [(1.0, 1.6, 60, 0), (1.6, 2.2, 62, 0), (2.5, 3.5, 64, 0)]
        notes = raw(spans)
        notes.append({"pitch": 0, "start": 3.5, "end": 4.0, "word_index": 9})        # a rest
        notes.append({"pitch": 72, "start": 4.0, "end": 5.0, "word_index": 10})      # labelled an octave above what is sung
        f0 = contour(spans + [(4.0, 5.0, 60, 0)], 6)
        words = [{"word": "aaja", "t0": 0.95, "t1": 2.2}, {"word": "ve", "t0": 2.5, "t1": 3.4}]
        doc = vocal.measure(notes, f0, key="C major", words=words)
        self.assertEqual([n["word_index"] for n in doc["notes"]], [0, 0, 1, None])
        self.assertEqual(len(doc["notes"]), 4)                                       # the rest is dropped
        self.assertTrue(doc["notes"][3].get("unsure"))
        self.assertIsNone(doc["notes"][3]["cents"])
        self.assertEqual(doc["counts"]["unsure"], 1)

    def test_backing_tuning_moves_the_grid(self):
        spans = [(1.0, 2.0, 60, 20), (2.0, 3.0, 62, 20), (3.0, 4.0, 64, 20)]
        self.assertAlmostEqual(vocal.measure(raw(spans), contour(spans, 5), key="C major")["notes"][0]["cents"], 20, delta=0.5)
        self.assertAlmostEqual(vocal.measure(raw(spans), contour(spans, 5), key="C major", ref_cents=20)["notes"][0]["cents"],
                               0, delta=0.5)

    def test_vibrato(self):
        f0 = [0.0] * 50 + [hz(64, 30 * math.sin(2 * math.pi * 5.5 * i / 50.0)) for i in range(100)] + [0.0] * 50
        doc = vocal.measure([{"pitch": 64, "start": 1.0, "end": 3.0, "word_index": 1}], f0, key="C major")
        self.assertIn("vibrato", doc)
        self.assertAlmostEqual(doc["vibrato"]["rate_hz"], 5.5, delta=0.6)
        self.assertTrue(20 <= doc["vibrato"]["extent_cents"] <= 40)
        self.assertLess(abs(doc["notes"][0]["cents"]), 8)                           # vibrato is not "off pitch"

    def test_nothing_sung(self):
        doc = vocal.measure([], [0.0] * 100)
        self.assertIsNone(doc["pitch_score"])
        self.assertEqual(doc["notes"], [])


class TunePlan(unittest.TestCase):
    def setUp(self):
        self.spans = [(1.0, 2.0, 60, 40), (2.0, 3.0, 62, 2), (3.5, 4.5, 64, -30), (5.0, 6.0, 61, 10)]
        self.doc = vocal.measure(raw(self.spans), contour(self.spans, 7), key="C major")

    def test_moves_the_median_of_off_notes_only(self):
        p = vocal.tune_plan(self.doc, 1.0, "chromatic")
        c = p["cents"]
        self.assertAlmostEqual(c[75], -40.0, delta=0.5)            # 1.5 s: 40 sharp -> down 40
        self.assertEqual(c[125], 0.0)                              # 2.5 s: 2 cents off, left alone
        self.assertAlmostEqual(c[200], 30.0, delta=0.5)            # 4.0 s: 30 flat -> up 30
        self.assertEqual(c[20], 0.0)                               # silence
        self.assertEqual((c[50], c[224]), (0.0, 0.0))              # first / last voiced frame of a run: no move
        self.assertEqual(p["stats"]["notes"], 3)
        self.assertEqual(len(set(round(x) for x in c[55:95])), 1)  # one constant move per note: vibrato keeps its shape

    def test_strength_scales(self):
        self.assertAlmostEqual(vocal.tune_plan(self.doc, 0.5, "chromatic")["cents"][75], -20.0, delta=0.5)

    def test_key_mode_pulls_to_the_scale(self):
        c = vocal.tune_plan(self.doc, 1.0, "key", max_cents=100)["cents"]
        self.assertAlmostEqual(c[275], 90.0, delta=0.5)            # C#+10 in C major -> D (nearest scale note)
        c = vocal.tune_plan(self.doc, 1.0, "key", max_cents=60)["cents"]
        self.assertAlmostEqual(c[275], -10.0, delta=0.5)           # too far for the scale: nearest semitone instead
        self.assertAlmostEqual(vocal.tune_plan(self.doc, 1.0, "chromatic")["cents"][275], -10.0, delta=0.5)

    def test_max_cents_and_unsure(self):
        p = vocal.tune_plan(self.doc, 1.0, "chromatic", max_cents=35)
        self.assertEqual(p["cents"][75], 0.0)
        self.assertEqual(p["stats"]["too_far"], 1)
        self.doc["notes"][0]["unsure"] = True
        self.assertEqual(vocal.tune_plan(self.doc, 1.0, "chromatic")["cents"][75], 0.0)


class Chains(unittest.TestCase):
    def test_clarity_chain(self):
        for amount in ("light", "medium", "strong"):
            ch = vocal.clarity_chain(amount)
            self.assertNotIn("loudnorm", ch)
            for f in ("highpass", "acompressor", "equalizer=f=3200", "highshelf", "deesser"):
                self.assertIn(f, ch)
        self.assertGreater(vocal.CLARITY["strong"]["presence"], vocal.CLARITY["light"]["presence"])
        self.assertGreater(vocal.CLARITY["strong"]["lift"], vocal.CLARITY["light"]["lift"])
        with self.assertRaises(ValueError):
            vocal.clarity_chain("extreme")

    def test_chain_runs_and_lifts_presence(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, out = os.path.join(tmp, "v.wav"), os.path.join(tmp, "o.wav")
            lavfi(src, "anoisesrc=d=3:c=pink:a=0.2:seed=3", 48000)
            vocal.ff(["-y", "-i", src, "-af", vocal.clarity_chain("strong"), out])
            a, b = S.audiolab.bands(src), S.audiolab.bands(out)
            self.assertGreater((b[4] - b[2]) - (a[4] - a[2]), 3.0)       # presence up against low-mids
            self.assertLess(b[0], a[0] - 6)                              # rumble out

    def test_mix_filter(self):
        plain = vocal.mix_filter(-4, -4)
        self.assertIn("amix=inputs=2:normalize=0", plain)
        self.assertNotIn("sidechaincompress", plain)
        self.assertIn("sidechaincompress=threshold=0.05000:ratio=1.14", vocal.mix_filter(-4, -4, (0.05, 1.14)))
        with tempfile.TemporaryDirectory() as tmp:
            v, i, out = os.path.join(tmp, "v.wav"), os.path.join(tmp, "i.wav"), os.path.join(tmp, "o.wav")
            lavfi(v, "sine=frequency=330:duration=2,volume=-12dB", 44100)
            lavfi(i, "sine=frequency=110:duration=2,volume=-12dB", 44100)
            for duck in (None, (0.05, 2.0)):
                vocal.ff(["-y", "-i", v, "-i", i, "-filter_complex", vocal.mix_filter(-4, -4, duck), "-map", "[out]", out])
                self.assertAlmostEqual(S.audiolab.duration(out), 2.0, delta=0.05)
                self.assertEqual(S.sample_rate(out), 48000)


class VoiceMaths(unittest.TestCase):
    def test_octaves_only(self):
        self.assertEqual(vocal.octave_shift(61.1, 51.1), -12)
        self.assertEqual(vocal.octave_shift(61.1, 60.9), 0)
        self.assertEqual(vocal.octave_shift(50.0, 66.5), 12)
        self.assertEqual(vocal.octave_shift(61.0, 56.0), 0)
        self.assertEqual(vocal.octave_shift(None, 50), 0)

    def test_slug(self):
        self.assertEqual(vocal.slugify("Test voice (from own song)"), "test-voice-from-own-song")
        self.assertEqual(vocal.slugify("../../etc"), "etc")
        self.assertEqual(vocal.slugify("  "), "voice")

    def test_timbre_distance_and_window(self):
        a = {"band_hz": [200, 400, 800, 1600, 3200, 6400, 12000], "bands_db": [0, 1, 2, 3, 2, 1, 0]}
        b = dict(a, bands_db=[5, 6, 7, 8, 7, 6, 5])                       # same shape, louder: no distance
        c = dict(a, bands_db=[0, 4, 2, -1, 2, 5, 0])
        self.assertEqual(vocal.timbre_distance(a, b), 0.0)
        self.assertGreater(vocal.timbre_distance(a, c), 2.0)
        self.assertIsNone(vocal.timbre_distance({}, a))
        self.assertEqual(vocal.best_window(20.0, []), 0.0)
        self.assertAlmostEqual(vocal.best_window(90.0, [(0, 30.0), (62.0, None)], 25.0), 30.0, delta=0.5)


class StrictTracker(unittest.TestCase):
    def test_a_stage_ends_only_on_its_own_marker(self):
        job = S.Job("vocal-tune", {})
        t = vocal.tracker(job, [["A", 1, "__run_end__ Isolating vocals"], ["B", 1, "__vocal__ tune"],
                                ["C", 1, "__run_end__ Isolating vocals"], ["D", 1, "__vocal__ pitch"]])
        t.line("__run_end__ Isolating vocals")
        t.line("__run_end__ Isolating vocals")          # a stray repeat must not jump to C's end
        self.assertEqual(job.stage, "B")
        t.line("__vocal__ pitch")                       # not B's marker
        self.assertEqual(job.stage, "B")
        t.line("__vocal__ tune")
        self.assertEqual(job.stage, "C")
        job.tracker = t
        vocal.mark(job, "__run_end__ Isolating vocals")
        self.assertEqual(job.stage, "D")
        job.cancel = True
        with self.assertRaises(S.Cancelled):
            vocal.mark(job)


class Voices(unittest.TestCase):
    """voice-add / voices / voice-delete against a temporary uploads + voices folder."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.keep = (vocal.S, vocal.VOICES)

        class Shim(object):
            UPLOADS = os.path.join(self.tmp, "uploads")

            def __getattr__(self, k):
                return getattr(S, k)
        os.makedirs(Shim.UPLOADS)
        vocal.register(Shim())
        vocal.VOICES = os.path.join(self.tmp, "voices")
        # a "voice": a gliding tone with a pause, quiet lead-in and tail
        lavfi(os.path.join(Shim.UPLOADS, "me.wav"),
              "sine=frequency=196:duration=12,volume='if(lt(t,1)+gt(t,11),0,if(between(t,5,5.6),0,0.3))':eval=frame")
        lavfi(os.path.join(Shim.UPLOADS, "short.wav"), "sine=frequency=196:duration=3,volume=0.3")
        lavfi(os.path.join(Shim.UPLOADS, "silent.wav"), "anullsrc=r=44100:cl=mono,atrim=0:8")

    def tearDown(self):
        vocal.register(self.keep[0])
        vocal.VOICES = self.keep[1]
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_refuses_without_consent(self):
        for consent in (None, False, "true", 1, "yes"):
            body = {"upload": "me.wav", "name": "Me"}
            if consent is not None:
                body["consent"] = consent
            with self.assertRaises(ValueError) as e:
                vocal.voice_add(body)
            self.assertIn("Consent", str(e.exception))
        self.assertEqual(vocal.get_voices({}), {"voices": []})
        self.assertFalse(os.path.exists(os.path.join(vocal.VOICES, "me")))

    def test_bad_input(self):
        for body in ({"upload": "me.wav", "consent": True}, {"upload": "nope.wav", "name": "x", "consent": True},
                     {"upload": "../me.wav", "name": "x", "consent": True},
                     {"upload": "short.wav", "name": "x", "consent": True},
                     {"upload": "silent.wav", "name": "x", "consent": True}):
            with self.assertRaises(ValueError):
                vocal.voice_add(body)
        self.assertEqual(vocal.get_voices({}), {"voices": []})
        self.assertEqual([f for f in os.listdir(vocal.VOICES) if f.startswith(".tmp")] if os.path.isdir(vocal.VOICES) else [], [])

    def test_add_list_delete(self):
        r = vocal.voice_add({"upload": "me.wav", "name": "Test voice (mine)", "consent": True, "notes": "tone"})
        self.assertEqual(r["voice"], "test-voice-mine")
        d = os.path.join(vocal.VOICES, r["voice"])
        info = load(os.path.join(d, "voice.json"))
        self.assertTrue(info["consent"]["given"])
        self.assertEqual(info["consent"]["statement"], vocal.CONSENT)
        self.assertTrue(9.5 <= info["dur"] <= 10.6, info["dur"])           # the silent second at each end is trimmed
        st = S.audiolab.stats(os.path.join(d, "ref.wav"))
        self.assertAlmostEqual(st["peak"], -3.0, delta=0.3)
        self.assertEqual(S.sample_rate(os.path.join(d, "ref.wav")), 44100)
        v = vocal.get_voices({})["voices"]
        self.assertEqual(len(v), 1)
        self.assertEqual((v[0]["slug"], v[0]["name"], v[0]["notes"]), ("test-voice-mine", "Test voice (mine)", "tone"))
        self.assertEqual(v[0]["url"], "/files/x/voices/test-voice-mine/ref.wav")
        if UV:
            self.assertNotIn("pitch_error", info)
            self.assertAlmostEqual(v[0]["median_midi"], 55.0, delta=0.2)   # 196 Hz = G3
        again = vocal.voice_add({"upload": "me.wav", "name": "Test voice (mine)", "consent": True})
        self.assertEqual(again["voice"], "test-voice-mine-2")
        self.assertEqual(vocal.voice_delete({"voice": "test-voice-mine"}), {"ok": True})
        self.assertEqual([x["slug"] for x in vocal.get_voices({})["voices"]], ["test-voice-mine-2"])
        for bad in ("test-voice-mine", "../voices", "", None):
            with self.assertRaises(ValueError):
                vocal.voice_delete({"voice": bad})

    def test_failed_pitch_tool_is_reported(self):
        with mock.patch.object(vocal, "np_tool", side_effect=RuntimeError("f0_track.py failed: no network")):
            r = vocal.voice_add({"upload": "me.wav", "name": "Me", "consent": True})
        self.assertIsNone(r["median_midi"])
        self.assertIn("pitch", r["warnings"][0])
        self.assertEqual(vocal.get_voices({})["voices"][0]["warnings"], r["warnings"])

    def test_two_voices_with_one_name_at_once(self):
        made, errors = [], []

        def add():
            try:
                made.append(vocal.voice_add({"upload": "me.wav", "name": "Me", "consent": True})["voice"])
            except Exception as e:
                errors.append(repr(e))
        with mock.patch.object(vocal, "np_tool", side_effect=RuntimeError("off")):
            ts = [threading.Thread(target=add) for _ in range(3)]
            [t.start() for t in ts]
            [t.join() for t in ts]
        self.assertEqual((sorted(made), errors), (["me", "me-2", "me-3"], []))

    @unittest.skipUnless(UV, "uv is not installed")
    def test_swapped_vocal_keeps_its_level_and_place(self):
        """The model is a stub that hands its input back at 24 kHz, 7 dB down: the rebuilt vocal must match the original."""
        sid, songs = "20260101-000000-abcd", os.path.join(self.tmp, "songs")
        d, vd = os.path.join(songs, sid), os.path.join(vocal.VOICES, "low")
        os.makedirs(os.path.join(d, "stems"))
        os.makedirs(vd)
        sung = "aevalsrc='(0.2*sin(2*PI*220*t)+0.1*sin(2*PI*440*t)+0.05*sin(2*PI*660*t))*gt(t,2)*lt(t,9)*(0.6+0.4*sin(4*t))':d=12:s=44100"
        voc, inst = [os.path.join(d, "stems", n + ".wav") for n in ("vocals", "instrumental")]
        for path, graph in ((voc, sung), (inst, "anoisesrc=d=12:c=pink:a=0.1:r=44100:seed=4"), (os.path.join(d, "song.wav"), sung)):
            vocal.ff(["-y", "-f", "lavfi", "-i", graph, "-af", "pan=stereo|c0=c0|c1=c0", path])
        lavfi(os.path.join(vd, "ref.wav"), "aevalsrc='0.2*sin(2*PI*110*t)+0.1*sin(2*PI*220*t)+0.05*sin(2*PI*330*t)':d=6:s=44100")
        S.write_json(os.path.join(d, "meta.json"), {"id": sid, "title": "T"})
        S.write_json(os.path.join(vd, "voice.json"), {"slug": "low", "name": "Low"})        # added while the pitch tool failed
        seen = {}

        def model(job, args, label, log):
            seen["args"] = args
            ind, out = args[args.index("--batch-audio-dir") + 1], args[args.index("--out-dir") + 1]
            for f in os.listdir(ind):
                vocal.ff(["-y", "-i", os.path.join(ind, f), "-ar", "24000", "-af", "volume=-7dB", "-c:a", "pcm_f32le",
                          os.path.join(out, f)])

        def finish(job, sid, wav, inst, *a, **k):
            seen["rms"], seen["dur"] = S.audiolab.stats(wav)["rms"], S.audiolab.duration(wav)
            return sid
        job = S.Job("voice-swap", {"song": sid, "voice": "low"})
        with mock.patch.object(S, "SONGS", songs), mock.patch.object(S, "run_cli", model), \
                mock.patch.object(vocal, "finish_version", finish), mock.patch.object(vocal, "VOICE_MODEL", voc):
            vocal.job_swap(job)
        self.assertAlmostEqual(seen["rms"], S.audiolab.stats(voc)["rms"], delta=0.3)
        self.assertAlmostEqual(seen["dur"], 12.0, places=2)
        self.assertIn("pitch_shift=-12", seen["args"])               # the voice's range is measured when it is missing
        self.assertEqual(job.result["voice_change"]["lag_ms"], 0)

    def test_swap_needs_a_real_voice_and_song(self):
        with self.assertRaises(ValueError):
            vocal.job_swap(S.Job("voice-swap", {"song": "no-such-song-0000", "voice": "x"}))


class Processes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        script, start = "sleep 60 & echo $! > '%s/pid'; wait" % self.tmp, subprocess.Popen
        for obj, name, value in ((vocal, "uv_bin", lambda: "uv"),
                                 (subprocess, "Popen", lambda cmd, **k: start(["/bin/sh", "-c", script], **k))):
            p = mock.patch.object(obj, name, value)
            p.start()
            self.addCleanup(p.stop)

    def test_timeout_stops_the_tools_children(self):
        with self.assertRaisesRegex(RuntimeError, "timed out"):
            vocal.np_tool(None, "x.py", [], timeout=2)
        with open(os.path.join(self.tmp, "pid")) as f:
            child = int(f.read())
        for _ in range(50):
            try:
                os.kill(child, 0)
            except ProcessLookupError:
                return
            time.sleep(0.1)
        os.kill(child, 9)
        self.fail("the tool's child process kept running")

    def test_cancel_just_before_the_start(self):
        job = S.Job("vocal-notes", {})
        job.cancel = True
        with self.assertRaises(S.Cancelled):
            vocal.np_tool(job, "x.py", [], timeout=5)


class Contract(unittest.TestCase):
    def test_endpoints(self):
        self.assertEqual(sorted(vocal.JOBS), ["vocal-clarity", "vocal-notes", "vocal-tune", "voice-swap"])
        self.assertEqual(sorted(vocal.GET), ["notes", "voices"])
        self.assertEqual(sorted(vocal.POST), ["voice-add", "voice-delete"])
        self.assertEqual(os.path.basename(vocal.FILES["voices"]), "voices")
        for k in vocal.JOBS:
            self.assertIs(S.RUNNERS[k], vocal.JOBS[k])
        self.assertIn("vocal", S.lab_info()["modules"])
        self.assertNotIn("vocal", S.LAB_ERRORS)

    def test_caps(self):
        caps = vocal.CAPS()
        for k in ("notes", "pitch_tools", "voice", "separator", "asr"):
            self.assertIsInstance(caps[k]["installed"], bool)
            self.assertTrue(caps[k]["license"])
        self.assertIn("MIT", caps["notes"]["license"])
        self.assertIn("Apache-2.0", caps["voice"]["license"])
        self.assertFalse(caps["resing"]["available"])
        self.assertNotIn("installed", caps["resing"])
        json.dumps(caps)

    def test_notes_and_errors(self):
        self.assertEqual(vocal.get_notes({"song": "no-such-song-0000"}), {})
        with self.assertRaises(ValueError):
            vocal.get_notes({"song": "../x"})
        self.assertEqual(S.lab_call("POST", "vocal", "voice-add", {"upload": "x", "name": "y"})[1], 400)
        for kind, params in (("vocal-notes", {}), ("vocal-tune", {"song": "no-such-song-0000"}),
                             ("vocal-clarity", {"song": "no-such-song-0000", "amount": "medium"})):
            with self.assertRaises(ValueError):
                vocal.JOBS[kind](S.Job(kind, params))

    def test_rights_flag_and_tools(self):
        r = S.rights.commercial({"engine": "yue2", "rights_flags": ["voice_clone"], "tools_used": ["soulx_singer"]})
        self.assertNotEqual(r["light"], "green")
        self.assertTrue(any("voice" in x.lower() for x in r["reasons"]))
        for k in ("rosvot", "soulx_singer"):
            self.assertIn(k, S.rights.LICENSES)


@unittest.skipUnless(UV, "uv is not installed")
class NumpyTools(unittest.TestCase):
    """tools/f0_track.py and tools/f0_tune.py on synthetic tones (about a second each)."""

    def test_track_tune_retrack(self):
        with tempfile.TemporaryDirectory() as tmp:
            wav, out = os.path.join(tmp, "a.wav"), os.path.join(tmp, "a.json")
            # A4 sung 20 cents sharp for 2 s, a gap, then in tune for 1.5 s; harmonics so it is not a pure sine
            f = hz(69, 20)
            lavfi(wav, "aevalsrc='if(lt(t,2),0.3*sin(2*PI*%f*t)+0.1*sin(4*PI*%f*t),if(gt(t,2.5),0.3*sin(2*PI*440*t)"
                       "+0.1*sin(4*PI*440*t),0))':d=4:s=32000" % (f, f), 32000)
            r = np_run("f0_track.py", "track", wav, out)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            f0 = load(out)["hz"]
            self.assertEqual(len(f0), 201)
            self.assertAlmostEqual(1200 * math.log(f0[50] / 440.0, 2), 20.0, delta=1.0)
            self.assertAlmostEqual(1200 * math.log(f0[160] / 440.0, 2), 0.0, delta=1.0)
            self.assertEqual(f0[112], 0.0)                                       # the gap is unvoiced
            # plan: pull the first note down 20 cents, leave the rest
            doc = vocal.measure([{"pitch": 69, "start": 0.0, "end": 2.0, "word_index": 1},
                                 {"pitch": 69, "start": 2.5, "end": 4.0, "word_index": 2}], f0, key="A minor")
            self.assertAlmostEqual(doc["notes"][0]["cents"], 20.0, delta=1.0)
            plan = vocal.tune_plan(doc, 1.0, "chromatic")
            self.assertEqual(plan["stats"]["notes"], 1)
            pj = os.path.join(tmp, "plan.json")
            S.write_json(pj, {k: plan[k] for k in ("hop", "cents", "ramp")})
            raw_in, raw_out, tuned = os.path.join(tmp, "in.f32"), os.path.join(tmp, "out.f32"), os.path.join(tmp, "t.wav")
            vocal.ff(["-y", "-i", wav, "-ar", "48000", "-ac", "2", "-f", "f32le", raw_in])
            r = np_run("f0_tune.py", raw_in, raw_out, "--sr", "48000", "--ch", "2", "--plan", pj)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertEqual(os.path.getsize(raw_in), os.path.getsize(raw_out))    # same length, sample for sample
            a, b = rb(raw_in), rb(raw_out)
            n = 48000 * 2 * 4
            self.assertEqual(a[int(2.6 * n):], b[int(2.6 * n):])                  # the in-tune note is bit-identical
            self.assertNotEqual(a[int(0.5 * n):int(1.5 * n)], b[int(0.5 * n):int(1.5 * n)])
            vocal.ff(["-y", "-f", "f32le", "-ar", "48000", "-ac", "2", "-i", raw_out, "-ac", "1", "-ar", "32000",
                      "-c:a", "pcm_s16le", tuned])
            np_run("f0_track.py", "track", tuned, out)
            g0 = load(out)["hz"]
            mid = [1200 * math.log(x / 440.0, 2) for x in g0[20:85] if x > 0]
            self.assertGreater(len(mid), 55)
            self.assertLess(max(abs(c) for c in mid), 3.0)                         # now on A
            # a zero plan changes nothing at all
            S.write_json(pj, {"hop": 0.02, "cents": [0.0] * len(f0), "ramp": 0.04})
            np_run("f0_tune.py", raw_in, raw_out, "--sr", "48000", "--ch", "2", "--plan", pj)
            self.assertEqual(a, rb(raw_out))

    def test_tuning_and_timbre(self):
        with tempfile.TemporaryDirectory() as tmp:
            wav, out = os.path.join(tmp, "b.wav"), os.path.join(tmp, "b.json")
            lavfi(wav, "aevalsrc='0.2*sin(2*PI*%f*t)+0.2*sin(2*PI*%f*t)+0.1*sin(2*PI*%f*t)':d=6:s=22050"
                  % (hz(57, 15), hz(64, 15), hz(69, 15)), 22050)
            self.assertEqual(np_run("f0_track.py", "tuning", wav, out).returncode, 0)
            t = load(out)
            self.assertAlmostEqual(t["cents"], 15.0, delta=2.0)
            self.assertGreater(t["strength"], 0.8)
            dark, bright = os.path.join(tmp, "d.wav"), os.path.join(tmp, "br.wav")
            lavfi(dark, "anoisesrc=d=4:c=pink:a=0.3:seed=5,lowpass=f=900", 32000)
            lavfi(bright, "anoisesrc=d=4:c=pink:a=0.3:seed=5,highpass=f=1500", 32000)
            res = []
            for f in (dark, bright):
                self.assertEqual(np_run("f0_track.py", "timbre", f, out).returncode, 0)
                res.append(load(out))
            self.assertLess(res[0]["centroid_hz"], 700)
            self.assertGreater(res[1]["centroid_hz"], 2500)
            self.assertGreater(vocal.timbre_distance(res[0], res[1]), 6.0)
            self.assertEqual(vocal.timbre_distance(res[0], res[0]), 0.0)


@unittest.skipUnless(SLOW and os.path.exists(os.path.join(S.SONGS, TEST_SONG, "song.wav")), "model run: set LAB_SLOW=1")
class Slow(unittest.TestCase):
    def test_vocal_notes_job(self):
        j = S.run_inline("vocal-notes", {"song": TEST_SONG})
        self.assertEqual(j.result["song"], TEST_SONG)
        self.assertTrue(0 <= j.result["pitch_score"] <= 100)
        doc = vocal.get_notes({"song": TEST_SONG})
        self.assertGreater(len(doc["notes"]), 50)
        self.assertEqual(len(doc["f0"]["hz"]), int(round(doc["duration"] * 50)) + 1)


if __name__ == "__main__":
    unittest.main()
