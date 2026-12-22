"""Mix tools (lab/mixpro.py). Fast tests use ffmpeg (+ the numpy meter through uv when it is installed); set
LAB_SLOW=1 to also run the restoration model on a short clip. Run: python3 -m unittest tests.test_lab_mixpro -v"""
import json, math, os, re, shutil, subprocess, sys, tempfile, threading, time, unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import songstudio as S  # noqa: E402
from lab import mixpro as M  # noqa: E402

M.register(S)
SLOW = os.environ.get("LAB_SLOW") == "1"
FF = S.audiolab.FFMPEG
HAVE_UV = bool(M.uv_bin())
TEST_SONG = "20261205-082902-0425"


def ff(*args):
    subprocess.run([FF, "-v", "error", "-y"] + list(args), check=True)


def rms(path, af=None):
    err = S.audiolab._run(["-i", path, "-af", (af + "," if af else "") + "astats=measure_perchannel=none",
                           "-f", "null", "-"]).stderr
    m = re.search(r"RMS level dB:\s+(-?[\d.]+|-inf)", err)
    return -200.0 if (not m or m.group(1) == "-inf") else float(m.group(1))


def noise(path, seed, seconds=4, color="pink", amp=0.2):
    ff("-f", "lavfi", "-i", "anoisesrc=d=%d:c=%s:r=48000:a=%g:s=%d" % (seconds, color, amp, seed), "-f", "lavfi", "-i",
       "anoisesrc=d=%d:c=%s:r=48000:a=%g:s=%d" % (seconds, color, amp, seed + 100), "-filter_complex",
       "[0:a][1:a]join=inputs=2:channel_layout=stereo", "-c:a", "pcm_f32le", path)


def null_db(a, b):
    """Residual of a - b relative to a, in dB (both already aligned)."""
    err = S.audiolab._run(["-i", a, "-i", b, "-filter_complex", "[1:a]volume=-1[n];[0:a][n]amix=inputs=2:normalize=0,"
                           "astats=measure_perchannel=none", "-f", "null", "-"]).stderr
    m = re.search(r"RMS level dB:\s+(-?[\d.]+|-inf)", err)
    d = -200.0 if (not m or m.group(1) == "-inf") else float(m.group(1))
    return d - rms(a)


SIDE = "pan=mono|c0=0.5*c0-0.5*c1"
LOWS = "lowpass=f=100:p=2,lowpass=f=100:p=2,lowpass=f=100:p=2"


def bad_bass_song(path, seconds=4):
    """Mono pink noise (mid) plus a 50 Hz tone that is in opposite phase left/right: bass that cancels in mono."""
    ff("-f", "lavfi", "-i", "anoisesrc=d=%d:c=pink:r=48000:a=0.2:s=5" % seconds, "-f", "lavfi", "-i",
       "sine=f=50:d=%d:sample_rate=48000" % seconds, "-filter_complex",
       "[0:a]highpass=f=200:p=2,pan=stereo|c0=c0|c1=c0[m];[1:a]volume=0.5,pan=stereo|c0=c0|c1=-1*c0[b];"
       "[m][b]amix=inputs=2:normalize=0", "-c:a", "pcm_f32le", path)


class Pure(unittest.TestCase):
    def test_pan_law_matches_web_audio(self):
        self.assertEqual(M.balance_pan(0), [[1.0, 0.0], [0.0, 1.0]])
        self.assertEqual(M.pan_filter(0), "anull")
        hard_l = M.balance_pan(-1)
        self.assertAlmostEqual(hard_l[0][0], 1.0)
        self.assertAlmostEqual(hard_l[0][1], 1.0)
        self.assertAlmostEqual(hard_l[1][1], 0.0, places=6)
        hard_r = M.balance_pan(1)
        self.assertAlmostEqual(hard_r[0][0], 0.0, places=6)
        self.assertAlmostEqual(hard_r[1][0], 1.0)
        # StereoPannerNode spec, pan = -0.5: x = 0.5, gainL = cos(pi x / 2), gainR = sin(pi x / 2);
        # outL = L + R * gainL, outR = R * gainR
        m = M.balance_pan(-0.5)
        self.assertAlmostEqual(m[0][1], math.cos(math.pi / 4))
        self.assertAlmostEqual(m[1][1], math.sin(math.pi / 4))

    def test_parse_mix(self):
        mix = M.parse_mix({})
        self.assertEqual(sorted(mix), sorted(M.STEMS))
        self.assertTrue(M.is_neutral(mix))
        mix = M.parse_mix('{"vocals": {"gain_db": "2.5", "pan": -0.2}, "drums": {"mute": true}}')
        self.assertEqual(mix["vocals"]["gain_db"], 2.5)
        self.assertEqual(mix["vocals"]["pan"], -0.2)
        self.assertNotIn("drums", M.audible(mix))
        for bad in ({"kazoo": {}}, {"vocals": {"gain_db": 40}}, {"bass": {"pan": 2}}, "not json", [1]):
            with self.assertRaises(ValueError):
                M.parse_mix(bad)

    def test_solo_mute_and_headroom(self):
        mix = M.parse_mix({"bass": {"solo": True}, "piano": {"solo": True, "gain_db": 4}, "vocals": {"gain_db": 6}})
        self.assertEqual(M.audible(mix), ["bass", "piano"])
        self.assertEqual(M.headroom(mix), M.HEADROOM_DB - 4)          # only the boost of a stem that sounds counts
        mix = M.parse_mix({"other": {"gain_db": -60}})
        self.assertNotIn("other", M.audible(mix))
        mix = M.parse_mix(dict((n, {"mute": True}) for n in M.STEMS))
        with self.assertRaises(ValueError):
            M.mix_graph(mix, M.STEMS)

    def test_balance_ignores_level(self):
        c = [1000.0 * 2 ** (k / 3.0) for k in range(-15, 13)]
        a = [40 + 0.3 * i for i in range(len(c))]
        b = [v - 7.5 for v in a]
        self.assertEqual(M.balance(a, c), M.balance(b, c))
        self.assertEqual(M.band_distance(M.balance(a, c), M.balance(b, c)), 0.0)

    def test_design_eq(self):
        c = [1000.0 * 2 ** (k / 3.0) for k in range(-15, 13)]
        flat = [50.0] * len(c)
        self.assertTrue(all(abs(g) < 1e-9 for g in M.design_eq(flat, flat, c)))
        tilt = [50.0 + (i - 14) * 1.5 for i in range(len(c))]           # a reference that is much brighter
        eq = M.design_eq(flat, tilt, c, cap=4.0)
        self.assertTrue(all(abs(g) <= 4.0 + 1e-9 for g in eq))
        self.assertLess(eq[2], -2)
        self.assertGreater(eq[-5], 2)
        half = M.design_eq(flat, tilt, c, cap=4.0, strength=0.5)
        self.assertAlmostEqual(half[-5], eq[-5] / 2, places=1)
        cut = M.design_eq(flat, tilt, c, cap=4.0, cutoff_hz=8000)
        self.assertTrue(all(g <= 0 for f, g in zip(c, cut) if f > 8000))   # nothing to lift above the cut-off
        before = M.band_distance(M.balance(flat, c), M.balance(tilt, c))
        after = M.band_distance(M.balance([a + g for a, g in zip(flat, eq)], c), M.balance(tilt, c))
        self.assertLess(after, before)

    def test_apollo_parts_cover_the_song(self):
        for seconds in (5.0, 12.0, 13.5, 94.0, 169.5):
            n = int(seconds * 44100)
            plan = M.chunk_plan(n, 44100)
            self.assertEqual(plan[0][0], 0)
            self.assertEqual(plan[-1][0] + plan[-1][1], n)
            for (s0, n0), (s1, _) in zip(plan, plan[1:]):
                self.assertEqual(s0 + n0 - s1, int(M.APOLLO_OVERLAP_S * 44100))
            self.assertLessEqual(max(c[1] for c in plan), int((M.APOLLO_CHUNK_S + 3.0) * 44100))

    def test_endpoints_and_caps(self):
        self.assertEqual(sorted(M.JOBS), ["mix-bounce", "mix-prepare", "ref-match", "restore", "stereo-fix"])
        self.assertEqual(sorted(M.GET), ["mixer", "ref-curves", "restore-info", "stereo"])
        self.assertEqual(sorted(M.POST), ["mixer-save"])
        caps = M.CAPS()
        self.assertIn("installed", caps)
        self.assertIn("installed", caps["models"]["apollo"])
        self.assertIn("license", caps["models"]["apollo"])
        for k in ("mixer", "ref-match", "stereo", "stereo-fix", "restore"):
            self.assertIn(k, caps["features"])

    def test_bad_input(self):
        for fn, q in ((M.get_stereo, {}), (M.get_mixer, {"song": "../x"}), (M.get_ref_curves, {"song": ""})):
            with self.assertRaises(ValueError):
                fn(q)


class Ffmpeg(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def p(self, name):
        return os.path.join(self.tmp, name)

    def test_eq_filter_shapes_and_stays_aligned(self):
        src = self.p("n.wav")
        noise(src, 1, color="white")
        c = [1000.0 * 2 ** (k / 3.0) for k in range(-15, 13)]
        flat = self.p("flat.wav")
        ff("-i", src, "-af", "%s,atrim=start_sample=%d,asetpts=PTS-STARTPTS" % (M.eq_filter(c, [0.0] * len(c)),
                                                                                 int(M.FIR_DELAY_S * 48000)),
           "-c:a", "pcm_f32le", flat)
        self.assertLess(null_db(src, flat), -60)                     # flat EQ + the delay trim = the input
        gains = [4.0 if f < 500 else (-4.0 if f > 3000 else 0.0) for f in c]
        out = self.p("eq.wav")
        ff("-i", src, "-af", M.eq_filter(c, gains), "-c:a", "pcm_f32le", out)
        lo = "lowpass=f=250:p=2,lowpass=f=250:p=2,lowpass=f=250:p=2"
        hi = "highpass=f=6000:p=2,highpass=f=6000:p=2,highpass=f=6000:p=2"
        self.assertAlmostEqual(rms(out, lo) - rms(src, lo), 4.0, delta=0.8)
        self.assertAlmostEqual(rms(out, hi) - rms(src, hi), -4.0, delta=0.8)   # (scale=loglog got this wrong)

    def test_ms_identity_mono_and_width(self):
        src = self.p("in.wav")
        bad_bass_song(src)
        same = self.p("same.wav")
        ff("-i", src, "-filter_complex", M.ms_graph(0, 1.0), "-map", "[out]", "-c:a", "pcm_f32le", same)
        self.assertLess(null_db(src, same), -100)                    # k = g = 1 changes nothing
        fixed = self.p("fixed.wav")
        ff("-i", src, "-filter_complex", M.ms_graph(120, 1.0), "-map", "[out]", "-c:a", "pcm_f32le", fixed)
        self.assertGreater(rms(src, SIDE + "," + LOWS), -30)         # the anti-phase bass is all side
        self.assertLess(rms(fixed, SIDE + "," + LOWS) - rms(src, SIDE + "," + LOWS), -60)
        self.assertAlmostEqual(S.audiolab.duration(fixed), S.audiolab.duration(src), delta=0.002)
        wide = self.p("wide.wav")
        noise(self.p("st.wav"), 7)
        ff("-i", self.p("st.wav"), "-filter_complex", M.ms_graph(0, 1.5), "-map", "[out]", "-c:a", "pcm_f32le", wide)
        hp = "highpass=f=1000:p=2,highpass=f=1000:p=2"
        self.assertAlmostEqual(rms(wide, SIDE + "," + hp) - rms(self.p("st.wav"), SIDE + "," + hp),
                               20 * math.log10(1.5), delta=0.2)
        mid = "pan=mono|c0=0.5*c0+0.5*c1"
        self.assertLess(abs(rms(wide, mid) - rms(self.p("st.wav"), mid)), 0.05)    # the mid is untouched

    def test_mix_graph_sums_and_mutes(self):
        files = []
        for i, n in enumerate(M.STEMS):
            f = self.p(n + ".wav")
            noise(f, 10 + i, seconds=3, amp=0.05)
            files.append(f)
        ins = []
        for f in files:
            ins += ["-i", f]
        allsum = self.p("all.wav")
        ff(*(ins + ["-filter_complex", "%samix=inputs=6:normalize=0,volume=%gdB[o]" % (
            "".join("[%d:a]" % i for i in range(6)), M.HEADROOM_DB), "-map", "[o]", "-c:a", "pcm_f32le", allsum]))
        out = self.p("mix.wav")
        ff(*(ins + ["-filter_complex", M.mix_graph(M.parse_mix({}), M.STEMS), "-map", "[out]", "-c:a", "pcm_f32le", out]))
        self.assertLess(null_db(allsum, out), -100)
        # drums muted, vocals +6 dB: equals the sum built by hand
        mix = M.parse_mix({"drums": {"mute": True}, "vocals": {"gain_db": 6}})
        out2 = self.p("mix2.wav")
        ff(*(ins + ["-filter_complex", M.mix_graph(mix, M.STEMS), "-map", "[out]", "-c:a", "pcm_f32le", out2]))
        hand = self.p("hand.wav")
        ff(*(ins + ["-filter_complex", "[0:a]volume=6dB[v];[v][2:a][3:a][4:a][5:a]amix=inputs=5:normalize=0,"
                    "volume=%gdB[o]" % (M.HEADROOM_DB - 6), "-map", "[o]", "-c:a", "pcm_f32le", hand]))
        self.assertLess(null_db(hand, out2), -100)
        # hard-left pan puts everything in the left channel
        mix = M.parse_mix(dict((n, {"pan": -1.0}) for n in M.STEMS))
        out3 = self.p("left.wav")
        ff(*(ins + ["-filter_complex", M.mix_graph(mix, M.STEMS), "-map", "[out]", "-c:a", "pcm_f32le", out3]))
        self.assertLess(rms(out3, "pan=mono|c0=c1"), -100)


class Library(unittest.TestCase):
    """The mixer on a throwaway song with eight short stems."""
    SID = "20260101-000000-abcd"

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        for obj, name, sub in ((S, "SONGS", "songs"), (S, "UPLOADS", "uploads"), (M, "DATA", "mixpro")):
            p = mock.patch.object(obj, name, os.path.join(self.tmp, sub))
            p.start()
            self.addCleanup(p.stop)
        d = os.path.join(S.SONGS, self.SID)
        os.makedirs(os.path.join(d, "stems"))
        os.makedirs(S.UPLOADS)
        info = []
        for i, n in enumerate(M.STEMS + ["bleed", "residual"]):
            noise(os.path.join(d, "stems", n + ".wav"), i, 2, amp=0.05)
            info.append({"name": n, "file": "stems/%s.wav" % n, "rms": -30.0, "peaks": []})
        noise(os.path.join(d, "song.wav"), 50, 2)
        S.write_json(os.path.join(d, "stems", "stems.json"), info)
        S.write_json(os.path.join(d, "meta.json"), {"id": self.SID, "title": "T", "has_stems": True,
                                                    "stems": [{"name": i["name"], "file": i["file"]} for i in info]})

    def test_new_versions_do_not_list_the_parents_stems(self):
        job = S.Job("mix-bounce", {"song": self.SID, "stems": {"vocals": {"gain_db": 2}}})
        M.job_mix_bounce(job)
        d = S.song_dir(job.result["song"])
        meta = S.read_json(os.path.join(d, "meta.json"))
        self.assertFalse(os.path.exists(os.path.join(d, "stems")))
        self.assertEqual((meta["has_stems"], meta["stems"]), (False, []))
        self.assertAlmostEqual(S.audiolab.duration(os.path.join(d, "song.wav")), 2.0, places=2)
        self.assertEqual(os.listdir(os.path.join(M.DATA, ".work")), [])

    def test_requests_at_once_build_the_mixer_once(self):
        runs, real = [], subprocess.run

        def run(cmd, *a, **k):
            runs.append(cmd)
            return real(cmd, *a, **k)
        got = []
        with mock.patch.object(subprocess, "run", run):
            ts = [threading.Thread(target=lambda: got.append(M.get_mixer({"song": self.SID}))) for _ in range(4)]
            [t.start() for t in ts]
            [t.join() for t in ts]
        self.assertEqual(len(got), 4)
        self.assertEqual(len([c for c in runs if c[0] == "afconvert"]), 6)          # one per stem
        self.assertEqual(len([c for c in runs if "pcm_f32le" in c]), 2)             # vocals + bleed, other + residual
        md = os.path.join(M.DATA, self.SID, "mixer")
        for n in M.STEMS:
            self.assertGreater(S.audiolab.duration(os.path.join(md, n + ".m4a")), 1.99)

    def test_work_left_by_a_killed_studio_is_removed(self):
        for name, age in (("old", 86400), ("running", 600)):
            w = os.path.join(M.DATA, ".work", name)
            os.makedirs(w)
            os.utime(w, (time.time() - age,) * 2)
        job = S.Job("restore", {})
        M._work(job)
        self.assertEqual(sorted(os.listdir(os.path.join(M.DATA, ".work"))), sorted(["running", job.id]))

    def test_reference_must_be_a_file(self):
        for q in ({"reference": ".."}, {"upload": "."}, {"upload": "nope.wav"}):
            with self.assertRaises(ValueError):
                M._reference(q)


class Processes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        script, start = "sleep 60 & echo $! > '%s/pid'; wait" % self.tmp, subprocess.Popen
        for obj, name, value in ((M, "uv_bin", lambda: "uv"),
                                 (subprocess, "Popen", lambda cmd, **k: start(["/bin/sh", "-c", script], **k))):
            p = mock.patch.object(obj, name, value)
            p.start()
            self.addCleanup(p.stop)

    def test_timeout_stops_the_tools_children(self):
        with self.assertRaisesRegex(RuntimeError, "timed out"):
            M.np_tool(None, [], timeout=2)
        with open(os.path.join(self.tmp, "pid")) as f:
            child = int(f.read())
        for _ in range(50):
            try:
                os.kill(child, 0)
            except ProcessLookupError:
                return
            time.sleep(0.1)
        os.kill(child, 9)
        self.fail("the meter's child process kept running")

    def test_cancel_just_before_the_start(self):
        job = S.Job("stereo-fix", {})
        job.cancel = True
        with self.assertRaises(S.Cancelled):
            M.np_tool(job, [], timeout=5)


@unittest.skipUnless(HAVE_UV, "uv is not installed")
class Meters(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        p = mock.patch.object(M, "DATA", os.path.join(self.tmp, "mixpro"))      # never the studio's own cache
        p.start()
        self.addCleanup(p.stop)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_stereo_check_finds_and_fix_removes_cancelling_bass(self):
        src = os.path.join(self.tmp, "bad.wav")
        bad_bass_song(src)
        before = M.stereo_report(M.measure(src))
        self.assertIn("bass-phase", [w["id"] for w in before["warnings"]])
        self.assertLess(before["corr"]["low_mean"], -0.5)
        self.assertLess(before["bands"][1]["mono_loss_db"], -20)          # 63 Hz band nearly vanishes in mono
        fixed = os.path.join(self.tmp, "fixed.wav")
        ff("-i", src, "-filter_complex", M.ms_graph(120, 1.0), "-map", "[out]", "-c:a", "pcm_f32le", fixed)
        after = M.stereo_report(M.measure(fixed))
        self.assertNotIn("bass-phase", [w["id"] for w in after["warnings"]])
        self.assertGreater(after["corr"]["low_mean"], 0.95)
        self.assertGreater(after["bands"][1]["mono_loss_db"], -0.5)
        self.assertEqual(len(before["bands"]), 10)
        self.assertTrue(all(v is None or -1.0 <= v <= 1.0 for v in before["corr"]["series"]))

    def test_concurrent_measures_share_a_cache(self):
        """Two GETs on one song at once (stereo + ref-curves) used to share one temp file and one failed; then each
        ran the meter for itself."""
        src = os.path.join(self.tmp, "n.wav")
        noise(src, 5)
        cache = os.path.join(self.tmp, "measure.json")
        out, errs = [], []

        def run():
            try:
                out.append(M.measure(src, cache))
            except Exception as e:      # noqa: BLE001
                errs.append(e)
        ts = [threading.Thread(target=run) for _ in range(4)]
        with mock.patch.object(M, "np_tool", wraps=M.np_tool) as meter:
            for t in ts:
                t.start()
            for t in ts:
                t.join()
        self.assertEqual(errs, [])
        self.assertEqual(meter.call_count, 1)
        self.assertEqual(len(out), 4)
        self.assertEqual(len(set(json.dumps(o, sort_keys=True) for o in out)), 1)
        self.assertEqual(sorted(os.listdir(self.tmp)), ["measure.json", "n.wav"])     # no temp files left
        self.assertEqual(M.measure(src, cache), out[0])                                  # served from the cache

    def test_null_finds_lag(self):
        src = os.path.join(self.tmp, "n.wav")
        noise(src, 3)
        late = os.path.join(self.tmp, "late.wav")
        ff("-i", src, "-af", "adelay=120S:all=1,volume=-3dB", "-c:a", "pcm_f32le", late)
        r = M.null_test(src, late, work=self.tmp)
        self.assertEqual(r["lag_samples"], 120)
        self.assertLess(r["null_fit_db"], -60)                     # after the best gain it nulls
        self.assertAlmostEqual(r["fit_gain_db"], 3.0, delta=0.1)

    def test_measure_tonal_balance(self):
        src = os.path.join(self.tmp, "n.wav")
        noise(src, 4, color="pink")
        m = M.measure(src)
        lv = m["third"]["level_db"]
        self.assertEqual(len(lv), 28)
        # pink noise: equal energy per third-octave, so the balance curve is flat within a dB or two
        mid = [v for c, v in zip(m["third"]["centers"], M.balance(lv, m["third"]["centers"])) if 100 <= c <= 8000]
        self.assertLess(max(mid) - min(mid), 3.0)
        self.assertLess(m["side_mid_db"], 1.0)                      # independent noise L/R: side ~ mid
        self.assertGreater(m["side_mid_db"], -1.0)

    @unittest.skipUnless(os.path.exists(os.path.join(S.SONGS, TEST_SONG, "song.wav")), "test song missing")
    def test_stereo_get_on_test_song(self):
        r = M.get_stereo({"song": TEST_SONG})
        self.assertEqual(r["song"], TEST_SONG)
        self.assertGreater(r["corr"]["low_mean"], 0.9)              # its synthesized bass is mono


@unittest.skipUnless(SLOW and os.path.exists(os.path.join(S.MODELS, M.APOLLO)), "LAB_SLOW=1 runs the model")
class Slow(unittest.TestCase):
    def test_apollo_runs_chunked(self):
        tmp = tempfile.mkdtemp()
        try:
            src = os.path.join(tmp, "in.wav")
            ff("-f", "lavfi", "-i", "anoisesrc=d=25:c=pink:r=44100:a=0.2", "-ac", "2", "-c:a", "pcm_f32le", src)
            out = os.path.join(tmp, "out.wav")
            job = S.Job("restore-test", {})
            with S.engine_lock(job):
                parts = M.run_apollo(job, src, out, tmp, os.path.join(tmp, "log"))
            self.assertGreater(parts, 1)
            self.assertEqual(M._nsamples(out), M._nsamples(src))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
