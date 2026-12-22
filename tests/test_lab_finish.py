"""Finishing tools (lab/finish.py). Fast tests use ffmpeg only; set LAB_SLOW=1 to also run the models.
Run: python3 -m unittest tests.test_lab_finish -v"""
import json, os, shutil, subprocess, sys, tempfile, threading, unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import songstudio as S  # noqa: E402
from lab import finish as F  # noqa: E402

SLOW = os.environ.get("LAB_SLOW") == "1"
FF = S.audiolab.FFMPEG


def ff(*args):
    subprocess.run([FF, "-v", "error", "-y"] + list(args), check=True)


def dull_song(path, seconds=6):
    """Stereo pink noise with nothing above 8 kHz: a stand-in for a song with a dull top end."""
    ff("-f", "lavfi", "-i", "anoisesrc=d=%d:c=pink:r=48000:a=0.3:s=3" % seconds, "-f", "lavfi", "-i",
       "anoisesrc=d=%d:c=pink:r=48000:a=0.3:s=4" % seconds, "-filter_complex",
       "[0:a][1:a]join=inputs=2:channel_layout=stereo,lowpass=f=8000:p=2,lowpass=f=8000:p=2,lowpass=f=8000:p=2,"
       "lowpass=f=8000:p=2", "-c:a", "pcm_f32le", path)


def fake_generated(src, pan, path, seed):
    """What the model returns for one channel: the channel itself plus new content above 8 kHz."""
    ff("-i", src, "-f", "lavfi", "-i", "anoisesrc=d=6:c=white:r=48000:a=0.02:s=%d" % seed, "-filter_complex",
       "[1:a]highpass=f=8000:p=2,highpass=f=8000:p=2[h];[0:a]%s[m];[m][h]amix=inputs=2:normalize=0:duration=first" % pan,
       "-c:a", "pcm_f32le", path)


class Helpers(unittest.TestCase):
    def test_rate_follows_crossover(self):
        self.assertEqual(F.pick_rate(9000), 16000)      # regenerates above 8 kHz
        self.assertEqual(F.pick_rate(12000), 24000)     # above 12 kHz only
        self.assertEqual(F.pick_rate(16000), 24000)
        self.assertEqual(F.pick_rate(6000), 12000)
        for xo in (6000, 7999, 9000, 11999, 12000, 16000):
            self.assertLessEqual(F.pick_rate(xo) / 2, xo)   # the model never regenerates below what it was told to keep

    def test_chunks_cover_everything_with_overlap(self):
        for seconds in (3.0, 15.0, 17.0, 17.1, 90.0, 169.48, 600.0):
            n = int(seconds * 16000)
            plan = F.chunk_plan(n, 16000)
            self.assertEqual(plan[0][0], 0)
            self.assertEqual(plan[-1][0] + plan[-1][1], n)
            for (s0, n0), (s1, _) in zip(plan, plan[1:]):
                self.assertEqual(s0 + n0 - s1, int(F.OVERLAP_S * 16000))     # neighbours share exactly the overlap
            if len(plan) > 1:
                self.assertGreater(plan[-1][1], int((F.OVERLAP_S + F.MIN_TAIL_S) * 16000) - 1)   # no tiny tail part
            self.assertLessEqual(max(c[1] for c in plan), int((F.CHUNK_S + F.MIN_TAIL_S) * 16000))
        self.assertEqual(len(F.chunk_plan(90 * 48000, 48000, F.SAM_CHUNK_S, F.SAM_OVERLAP_S, F.SAM_MIN_TAIL_S)), 3)

    def test_amount_curve(self):
        self.assertAlmostEqual(F.amount_gain_db(0.5), 0.0, places=6)
        self.assertAlmostEqual(F.amount_gain_db(1.0), 6.02, places=2)
        self.assertAlmostEqual(F.amount_gain_db(0.25), -6.02, places=2)

    def test_slug_and_anchors(self):
        self.assertEqual(F.slugify("Just the Sitar!"), "just-the-sitar")
        self.assertEqual(F.slugify("ढोल"), "")
        self.assertLessEqual(len(F.slugify("x" * 200)), 40)
        self.assertIsNone(F.parse_anchors(None))
        self.assertEqual(F.parse_anchors('[["+", 0.5, 2], ["-", 3, 4.25]]'), [["+", 0.5, 2.0], ["-", 3.0, 4.25]])
        for bad in ('[["x", 0, 1]]', '[["+", 2, 1]]', '[["+", -1, 1]]', "not json", [["+", "a", 1]]):
            with self.assertRaises(ValueError):
                F.parse_anchors(bad)

    def test_caps_and_registration(self):
        self.assertIn("air", S.RUNNERS)
        self.assertIn("extract", S.RUNNERS)
        info = S.lab_info()["modules"]["finish"]
        self.assertEqual(info["jobs"], ["air", "extract"])
        self.assertEqual(info["get"], ["extracts"])
        caps = info["caps"]
        self.assertIsInstance(caps["installed"], bool)
        for key in ("universr", "sam_audio"):
            self.assertIsInstance(caps["models"][key]["installed"], bool)
            self.assertTrue(caps["models"][key]["license"])
            self.assertIn(key, S.rights.LICENSES)
        json.dumps(caps)

    def test_bad_input_is_a_400(self):
        for kind, params in (("air", {"song": "no-such-song"}), ("extract", {"song": "no-such-song", "prompt": "sitar"}),
                             ("air", {"song": "../etc"})):
            with self.assertRaises(ValueError):
                S.RUNNERS[kind](S.Job(kind, params))
        self.assertEqual(S.lab_call("GET", "finish", "extracts", {"song": "../x"})[1], 400)


class Dsp(unittest.TestCase):
    """The blend, the null test and the stitching, with synthetic 'generated' audio instead of the model."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="finish-test-")
        cls.orig = os.path.join(cls.tmp, "orig.wav")
        dull_song(cls.orig)
        cls.gen = {}
        for ch, pan, seed in (("L", "pan=mono|c0=c0", 11), ("R", "pan=mono|c0=c1", 12), ("M", "pan=mono|c0=0.5*c0+0.5*c1", 13)):
            cls.gen[ch] = os.path.join(cls.tmp, "gen%s.wav" % ch)
            fake_generated(cls.orig, pan, cls.gen[ch], seed)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _blend(self, mode, amount, xo=9000):
        mix = os.path.join(self.tmp, "mix-%s-%s.wav" % (mode, amount))
        full = {"M": self.gen["M"]} if mode == "mid" else {"L": self.gen["L"], "R": self.gen["R"]}
        match, natural, gain = F.blend(self.orig, full, mode, xo, F.pick_rate(xo), amount, mix, self.tmp)
        return mix, match, natural, gain

    def test_below_the_crossover_is_untouched_and_the_top_lifts(self):
        names = S.audiolab.BAND_NAMES
        before = S.audiolab.bands(self.orig)
        for mode in ("lr", "mid"):
            mix, match, _, _ = self._blend(mode, 0.5)
            null = F.null_test(mix, self.orig, 9000)
            self.assertLess(null, F.NULL_LIMIT_DB - 20, "null test below the crossover (%s)" % mode)
            for v in match.values():
                self.assertLess(abs(v), 0.5)        # the shared band already matched
            after = S.audiolab.bands(mix)
            for i, n in enumerate(names):
                if n in ("Brilliance", "Air"):
                    self.assertGreater(after[i] - before[i], 1.0, n)
                elif n in ("Sub", "Bass", "Low-mid", "Mid", "Presence"):
                    self.assertAlmostEqual(after[i], before[i], delta=0.11, msg=n)
            self.assertEqual(F._nsamples(mix), F._nsamples(self.orig))

    def test_amount_scales_the_added_highs_by_6_db(self):
        hp = F.hp_filter(9000)
        lv = {}
        for amount in (0.5, 1.0):
            mix, _, _, gain = self._blend("mid", amount)
            lv[amount] = F._rms(mix, hp)
            self.assertAlmostEqual(gain, F.amount_gain_db(amount))
        self.assertAlmostEqual(lv[1.0] - lv[0.5], 6.0, delta=0.6)     # the song has almost nothing up there itself

    def test_a_change_below_the_crossover_fails_the_null_test(self):
        bad = os.path.join(self.tmp, "bad.wav")
        ff("-i", self.orig, "-af", "equalizer=f=1000:t=q:w=1:g=1", "-c:a", "pcm_f32le", bad)
        self.assertGreater(F.null_test(bad, self.orig, 9000), F.NULL_LIMIT_DB)
        self.assertLess(F.null_test(self.orig, self.orig, 9000), -100)

    def test_high_pass_is_time_aligned(self):
        # an all-pass version of the same FIR, trimmed by its delay, must null against the input
        out = os.path.join(self.tmp, "ap.wav")
        ff("-i", self.orig, "-af", "firequalizer=gain='0':%s,atrim=start_sample=%d,asetpts=PTS-STARTPTS" % (F.FIR, F.FIR_DELAY),
           "-c:a", "pcm_f32le", out)
        d = F._rms(None, inputs=["-i", out, "-i", self.orig],
                   fc="[1:a]volume=-1[n];[0:a][n]amix=inputs=2:normalize=0:duration=shortest")
        self.assertTrue(d is None or d < -100)

    def test_stitch_keeps_length_and_has_no_gap(self):
        rate, n = 48000, 6 * 48000
        mono = os.path.join(self.tmp, "mono.wav")
        ff("-i", self.orig, "-af", "pan=mono|c0=c0", "-c:a", "pcm_f32le", mono)
        plan = F.chunk_plan(n, rate, 2.5, 0.5, 0.5)
        self.assertGreater(len(plan), 2)
        files = []
        for i, (s, ln) in enumerate(plan):
            f = os.path.join(self.tmp, "part%d.wav" % i)
            # each part 100 samples short, like an engine that rounds down to its frame size
            ff("-i", mono, "-af", "atrim=start_sample=%d:end_sample=%d,asetpts=PTS-STARTPTS" % (s, s + ln - 100), "-c:a", "pcm_f32le", f)
            files.append(f)
        out = os.path.join(self.tmp, "stitched.wav")
        F._stitch(files, [ln for _, ln in plan], int(0.5 * rate), "tri", out)
        self.assertEqual(F._nsamples(out), n)
        # identical (coherent) material with a linear crossfade gives the input back, except the 100 padded samples per part
        d = F._rms(None, inputs=["-i", out, "-i", mono], fc="[1:a]volume=-1[n];[0:a][n]amix=inputs=2:normalize=0:duration=shortest")
        self.assertLess(d, F._rms(mono) - 25)

    def test_stereo_choice(self):
        self.assertEqual(F._stereo_mode(self.orig, "mid")[0], "mid")
        self.assertEqual(F._stereo_mode(self.orig, "auto")[0], "lr")          # two independent noises: wide
        mono2 = os.path.join(self.tmp, "dual-mono.wav")
        ff("-i", self.orig, "-af", "pan=stereo|c0=c0|c1=c0", "-c:a", "pcm_f32le", mono2)
        self.assertEqual(F._stereo_mode(mono2, "auto")[0], "mid")             # identical channels: one pass is enough


class Extracts(unittest.TestCase):
    def setUp(self):
        self.songs, self.tmp = S.SONGS, tempfile.mkdtemp(prefix="finish-songs-")
        S.SONGS = self.tmp
        self.sid = "20260101-000000-test"
        self.d = os.path.join(self.tmp, self.sid)
        os.makedirs(os.path.join(self.d, "stems"))
        S.write_json(os.path.join(self.d, "meta.json"), {"id": self.sid, "title": "T", "tools_used": ["htdemucs"]})

    def tearDown(self):
        S.SONGS = self.songs
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_index_lists_only_files_that_exist(self):
        self.assertEqual(F.get_extracts({"song": self.sid}), {"extracts": []})
        open(os.path.join(self.d, "stems", "x-sitar.wav"), "wb").close()
        S.write_json(os.path.join(self.d, "stems", F.INDEX), [
            {"name": "x-sitar", "prompt": "sitar", "file": "x-sitar.wav", "residual": "x-sitar-residual.wav", "rms_db": -31.2, "created": 1.0},
            {"name": "x-gone", "prompt": "gone", "file": "x-gone.wav", "rms_db": -40.0, "created": 2.0}])
        ex = F.get_extracts({"song": self.sid})["extracts"]
        self.assertEqual([e["name"] for e in ex], ["x-sitar"])
        self.assertEqual(ex[0]["url"], "/files/songs/%s/stems/x-sitar.wav" % self.sid)
        for key in ("name", "prompt", "url", "rms_db", "created"):
            self.assertIn(key, ex[0])

    def test_profile_shows_where_the_stem_has_sound(self):
        # 10 s of silence, then 10 s of tone: a stem that only plays in the second half
        f = os.path.join(self.tmp, "half.wav")
        ff("-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono:d=10", "-f", "lavfi", "-i", "sine=f=440:r=48000:d=10",
           "-filter_complex", "[0:a][1:a]concat=n=2:v=0:a=1", "-c:a", "pcm_s16le", f)
        prof = F._profile(f)
        self.assertEqual(len(prof), 4)
        self.assertEqual(prof[:2], [None, None])
        self.assertTrue(all(v is not None and v > -30 for v in prof[2:]))
        self.assertEqual(F.activity(prof), {"active_share": 0.5, "active_from": 10.0})
        self.assertEqual(F.activity([None, -70.0]), {"active_share": 0.0, "active_from": None})

    def test_tool_is_recorded_once_and_nothing_else_changes(self):
        F._add_tool(self.sid, "sam_audio")
        F._add_tool(self.sid, "sam_audio")
        meta = S.read_json(os.path.join(self.d, "meta.json"))
        self.assertEqual(meta, {"id": self.sid, "title": "T", "tools_used": ["htdemucs", "sam_audio"]})

    def test_a_star_during_the_tool_record_is_kept(self):
        other = threading.Thread(target=lambda: [S.update_meta(self.sid, lambda m: m.update(n=m.get("n", 0) + 1)) for _ in range(300)])
        other.start()
        k = 0
        while other.is_alive():
            F._add_tool(self.sid, "tool%d" % k)
            k += 1
        meta = S.read_json(os.path.join(self.d, "meta.json"))
        self.assertEqual((meta["n"], len(meta["tools_used"])), (300, k + 1))

    def test_air_from_song_to_new_version_with_a_stand_in_engine(self):
        ff("-f", "lavfi", "-i", "sine=f=440:r=48000:d=6", "-af", "volume=-6dB", "-ac", "2", os.path.join(self.d, "song.wav"))

        def engine(job, args, label, log):                       # writes what it was given plus some top end
            out = args[args.index("--out-dir") + 1]
            for r in S.read_json(args[args.index("--request-sequence") + 1]):
                ff("-i", r["audio"], "-f", "lavfi", "-i", "anoisesrc=c=white:r=48000:a=0.02:s=3", "-filter_complex",
                   "[0:a]aresample=48000[a];[1:a]highpass=f=8000:p=2[n];[a][n]amix=inputs=2:normalize=0:duration=first[o]",
                   "-map", "[o]", "-ac", "1", os.path.join(out, r["id"] + ".wav"))
        with mock.patch.object(S, "run_cli", engine), mock.patch.object(F, "_model", lambda rel: __file__):
            for stereo in ("lr", "mid"):
                job = S.Job("air", {"song": self.sid, "stereo": stereo})
                F.job_air(job)
                job.cleanup()
                r = job.result
                self.assertLessEqual(r["null_db"], F.NULL_LIMIT_DB)
                self.assertLess(r["null_after_master_db"], -20)
                self.assertGreater(r["lift_db"]["Air"], 3)
                self.assertEqual([len(r[k]) for k in ("bands_before", "bands_before_master", "bands_after")], [7, 7, 7])
                self.assertGreater(r["bands_before_master"][-1], r["bands_before"][-1] + 3)
                self.assertEqual(r["mono"]["corr_before"], 1.0)
        self.assertEqual([x for x in os.listdir(self.tmp) if x.startswith(".")], [])

    def test_empty_prompt_and_bad_anchor_are_rejected(self):
        ff("-f", "lavfi", "-i", "sine=f=440:d=1", os.path.join(self.d, "song.wav"))
        for params in ({"song": self.sid, "prompt": "  "}, {"song": self.sid, "prompt": "!!!"},
                       {"song": self.sid, "prompt": "sitar", "anchors": [["+", 3, 1]]}, {"song": self.sid, "prompt": "sitar", "anchors": "5"},
                       {"song": self.sid, "prompt": "sitar", "anchors": {"a": 1}}):
            with self.assertRaises(ValueError):
                F.job_extract(S.Job("extract", params))
        with self.assertRaises(ValueError):
            F.job_air(S.Job("air", {"song": self.sid, "amount": 0}))
        with self.assertRaises(ValueError):
            F.job_air(S.Job("air", {"song": self.sid, "amount": 0.5, "crossover_hz": 2000}))


@unittest.skipUnless(SLOW, "model run: set LAB_SLOW=1")
class Slow(unittest.TestCase):
    """Runs both models on a 12 s cut of the module's test song, in a throwaway library."""
    SRC = os.path.join(S.SONGS, "20261203-223845-bf57", "song.wav")

    def setUp(self):
        self.songs, self.tmp = S.SONGS, tempfile.mkdtemp(prefix="finish-slow-")
        self.sid = "20260101-000000-slow"
        self.d = os.path.join(self.tmp, self.sid)
        os.makedirs(self.d)
        ff("-ss", "45", "-t", "12", "-i", self.SRC, os.path.join(self.d, "song.wav"))
        S.write_json(os.path.join(self.d, "meta.json"), {"id": self.sid, "title": "Slow test", "has_audio": True})
        S.SONGS = self.tmp

    def tearDown(self):
        S.SONGS = self.songs
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_air(self):
        r = S.run_inline("air", {"song": self.sid, "amount": 0.7, "stereo": "mid"}).result
        self.assertLessEqual(r["null_db"], F.NULL_LIMIT_DB)
        self.assertGreater(r["lift_db"]["Air"], 1.0)
        meta = S.read_json(os.path.join(self.tmp, r["song"], "meta.json"))
        self.assertEqual(meta["parent"], self.sid)
        self.assertIn("universr", meta["tools_used"])
        self.assertTrue(meta["title"].endswith("· air"))
        again = S.run_inline("air", {"song": self.sid, "amount": 0.3, "stereo": "mid"}).result
        self.assertTrue(again["cached_highs"])

    def test_extract(self):
        r = S.run_inline("extract", {"song": self.sid, "prompt": "bass"}).result
        self.assertEqual(r["stem"], "x-bass")
        ex = F.get_extracts({"song": self.sid})["extracts"]
        self.assertEqual(ex[0]["name"], "x-bass")
        self.assertTrue(os.path.exists(os.path.join(self.d, "stems", "x-bass-residual.wav")))
        self.assertIn("sam_audio", S.read_json(os.path.join(self.d, "meta.json"))["tools_used"])


if __name__ == "__main__":
    unittest.main()
