"""Edit lab tests (stdlib unittest; the numpy tool runs through uv when installed). No model runs.
Run: python3 -m unittest tests.test_lab_edit -v"""
import json, math, os, random, shlex, shutil, subprocess, sys, tempfile, threading, time, unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import songstudio as S  # noqa: E402
from lab import edit  # noqa: E402

edit.register(S)
UV = edit.uv_bin()
SLOW = os.environ.get("LAB_SLOW") == "1"


def hz(midi):
    return 440.0 * 2 ** ((midi - 69) / 12.0)


def np_run(*args):
    return subprocess.run([UV, "run", "--python", "3.12", "--with", "numpy", "python",
                           os.path.join(ROOT, "tools", "edit_dsp.py")] + list(args), capture_output=True, text=True,
                          timeout=300)


class Keys(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(edit.parse_key("F#m"), (6, "minor"))
        self.assertEqual(edit.parse_key("Bb major"), (10, "major"))
        self.assertEqual(edit.parse_key("E flat minor"), (3, "minor"))
        self.assertEqual(edit.parse_key("Ador"), (9, "dorian"))
        self.assertIsNone(edit.parse_key("xyz"))

    def test_scale(self):
        self.assertEqual(edit.scale_of((0, "major")), [0, 2, 4, 5, 7, 9, 11])
        self.assertEqual(edit.scale_of((9, "minor")), [9, 11, 0, 2, 4, 5, 7])
        self.assertEqual(edit.scale_of((6, "minor")), [6, 8, 9, 11, 1, 2, 4])

    def test_shift_options(self):
        o = edit.key_shift_options((6, "minor"), (4, "minor"))      # F#m -> Em: down a tone
        self.assertEqual(o[0]["semitones"], -2)
        self.assertEqual(o[0]["target"], "E minor")
        o = edit.key_shift_options((9, "minor"), (7, "major"))      # Am -> G major: relative minor Em, -5
        self.assertEqual(o[0]["target"], "E minor")
        self.assertEqual(o[0]["semitones"], -5)
        self.assertTrue(any(x["relation"].startswith("parallel") for x in o))
        self.assertEqual(edit.wrap_shift(10), -2)
        self.assertEqual(edit.wrap_shift(-7), 5)

    def test_tempo_ratio(self):
        felt, r = edit.tempo_ratio(100.0, 86.0)
        self.assertAlmostEqual(r, 100 / 86.0, places=5)
        felt, r = edit.tempo_ratio(170.0, 86.0)          # double time folds to half
        self.assertAlmostEqual(felt, 85.0)

    def test_chroma_shift(self):
        prof = [5, 0, 3, 0, 4, 2, 0, 5, 0, 3, 0, 1]
        rolled = [prof[(i - 3) % 12] for i in range(12)]
        self.assertEqual(edit.chroma_shift(prof, rolled)[0], 3)


class Harmony(unittest.TestCase):
    def test_diatonic(self):
        c = (0, "major")
        self.assertEqual(edit.diatonic_target(60, c, 2), 64)     # C -> E (major 3rd)
        self.assertEqual(edit.diatonic_target(62, c, 2), 65)     # D -> F (minor 3rd)
        self.assertEqual(edit.diatonic_target(71, c, 4), 77)     # B -> F (diatonic 5th = tritone)
        self.assertEqual(edit.diatonic_target(64, c, -2), 60)    # E -> C (3rd down)
        self.assertEqual(edit.diatonic_target(69, (9, "minor"), 2), 72)   # A -> C in A minor

    def test_segment_and_index(self):
        key = (0, "major")
        contour = [0.0] * 10 + [hz(60)] * 30 + [hz(61.3)] * 3 + [hz(62.1)] * 30 + [0.0] * 3 + [hz(64)] * 30 + [0.0] * 20
        notes = edit.segment_notes(contour, key)
        self.assertEqual([n["scale_note"] for n in notes], [60, 62, 64])
        idx, plan = edit.harmony_index(notes, len(contour), "3rd up", key)
        self.assertEqual([p["shift"] for p in plan], [4, 3, 3])          # C->E, D->F, E->G
        for p in plan:
            self.assertIn(p["target"] % 12, edit.scale_of(key))
        self.assertIsNone(idx[0])
        self.assertEqual(idx[20], 4)
        self.assertEqual(idx[-1], None)
        idx, plan = edit.harmony_index(notes, len(contour), "octave down", key)
        self.assertTrue(all(p["shift"] == -12 for p in plan))
        idx, plan = edit.harmony_index(notes, len(contour), "3rd up", key, sections=[(1.0, 2.0)])
        self.assertEqual([p["note"] for p in plan], [62, 64])

    def test_tritone_fifth(self):
        key = (0, "major")
        contour = [hz(71)] * 30 + [hz(67)] * 30          # B then G in C major
        notes = edit.segment_notes(contour, key)
        _, plan = edit.harmony_index(notes, len(contour), "5th up", key)
        self.assertEqual([p["shift"] for p in plan], [5, 7])      # B -> E (4th, not the B-F tritone), G -> D
        self.assertTrue(plan[0].get("sub"))
        _, plan = edit.harmony_index(notes, len(contour), "5th up", key, strict=True)
        self.assertEqual([p["shift"] for p in plan], [6, 7])

    def test_intervals(self):
        self.assertEqual(edit.parse_interval("Third above"), "3rd up")
        self.assertEqual(edit.parse_interval("5th"), "5th up")
        self.assertEqual(edit.parse_interval("octave down"), "octave down")
        with self.assertRaises(ValueError):
            edit.parse_interval("9th up")


def grid(bars, bar=2.4, start=0.5):
    return [round(start + i * bar, 3) for i in range(bars)]


class CutPlan(unittest.TestCase):
    def secs(self):
        # intro 8, verse 8, chorus 8, verse 8, chorus 8, outro 4 bars at 100 BPM
        names = ["intro", "verse", "chorus", "verse", "chorus", "outro"]
        bars = [8, 8, 8, 8, 8, 4]
        t, marks = 0.5, []
        for n, b in zip(names, bars):
            marks.append({"t": t if marks else 0.0, "name": n})
            t += b * 2.4
        db = grid(sum(bars))
        dur = db[-1] + 2.4 + 1.0
        return edit.snap_sections(marks, db, dur), db, dur

    def test_snap(self):
        secs, db, dur = self.secs()
        self.assertEqual([s["bars"] for s in secs], [8, 8, 8, 8, 8, 4])
        self.assertEqual(secs[0]["t0"], 0.0)
        self.assertAlmostEqual(secs[-1]["t1"], dur, places=2)
        for s in secs[1:]:
            self.assertIn(s["t0"], db)

    def test_drops_repeats_first(self):
        secs, db, dur = self.secs()
        p = edit.plan_cut(secs, db, dur, 100.0, target=dur - 19.2)
        self.assertEqual(p["dropped"], [3])                 # the second verse
        self.assertEqual(p["ending"], "natural")
        self.assertLess(abs(p["length"] - (dur - 19.2)), 0.01)
        for g in p["segments"][1:]:
            self.assertIn(g["src_t0"], db)                  # every cut on a bar line
        self.assertEqual(len(p["seams"]), 1)

    def test_short_target_keeps_a_chorus(self):
        secs, db, dur = self.secs()
        p = edit.plan_cut(secs, db, dur, 100.0, target=45)
        kinds = [edit.kind_of(secs[i]["name"]) for i in p["kept"]]
        self.assertIn("chorus", kinds)
        self.assertIn("verse", kinds)
        self.assertLess(abs(p["length"] - 45), 10)    # whole sections: a natural ending beats an exact length
        t = 0.0
        for g in p["segments"]:                              # output timeline is contiguous
            self.assertAlmostEqual(g["out_t0"], t, places=2)
            t = g["out_t1"]

    def test_keep(self):
        secs, db, dur = self.secs()
        p = edit.plan_cut(secs, db, dur, 100.0, keep=[0, 1, 2, 5])
        self.assertEqual(p["kept"], [0, 1, 2, 5])
        self.assertEqual(p["ending"], "natural")
        self.assertEqual(len(p["segments"]), 2)
        self.assertEqual([s["name"] for s in edit.out_sections(p)], ["intro", "verse", "chorus", "outro"])
        with self.assertRaises(ValueError):
            edit.plan_cut(secs, db, dur, 100.0, keep=[9])

    @staticmethod
    def exhaustive(secs, db, dur, bpm, target):
        """The plan's definition: the cheapest of every keep/drop, intro and ending combination."""
        kinds, last, bar, best = [edit.kind_of(s["name"]) for s in secs], len(secs) - 1, 240.0 / bpm, None
        choruses, verses = [[i for i, k in enumerate(kinds) if k in ks] for ks in (("chorus", "hook"), ("verse",))]
        for mask in range(1 << max(0, last - 1)):
            keep = [i for i in range(len(secs)) if i in (0, last) or not mask >> (i - 1) & 1]
            pen = 0.0
            for i in set(range(len(secs))) - set(keep):
                if kinds[i] in kinds[:i]:
                    pen += {"verse": 1.0, "chorus": 2.5, "hook": 2.5}.get(kinds[i], 1.5)
                else:
                    pen += {"verse": 9.0, "chorus": 14.0}.get(kinds[i], 3.0)
            pen += 40.0 * bool(choruses and not set(choruses) & set(keep))
            pen += 20.0 * bool(verses and not set(verses) & set(keep))
            n0, n1 = secs[0]["bars"], secs[last]["bars"]
            for ib in [None] + ([b for b in (8, 4, 2) if b < n0] if kinds[0] == "intro" and n0 > 4 else []):
                for lb in [None] + (list(range(n1 - 2, 3, -2)) if n1 > 4 else []):
                    length = edit.render_plan(secs, keep, db, dur, ib, lb)[1]
                    p = pen + (0.0 if ib is None else {8: 0.5, 4: 1.0}.get(ib, 1.5))
                    p += 0.0 if lb is None else 2.0 + 3.0 * (n1 - lb) / float(n1)
                    cost = ((length - target) * 1.6 if length > target else target - length) + p * bar / 2.4
                    if best is None or cost < best[0]:
                        best = (cost, keep, length, "fade" if lb else "natural")
        return best

    def test_same_choice_as_trying_everything(self):
        rnd = random.Random(7)
        for _ in range(150):
            n = rnd.randint(1, 8)
            bars = [rnd.choice([1, 2, 4, 5, 8, 9, 12]) for _ in range(n)]
            names = [rnd.choice(["intro", "verse", "chorus", "pre", "bridge", "hook", "inst", "outro"]) for _ in range(n)]
            if rnd.random() < 0.6:
                names[0] = "intro"
            bpm = rnd.choice([86.0, 100.0, 127.3])
            db = grid(sum(bars), 240.0 / bpm, 0.37)
            starts = [sum(bars[:i]) for i in range(n)]
            dur = round(db[-1] + 240.0 / bpm + 0.8, 3)
            secs = edit.snap_sections([{"t": db[b] if b else 0.0, "name": k} for b, k in zip(starts, names)], db, dur)
            if dur < 17:
                continue
            target = rnd.uniform(15, dur - 1.01)
            p = edit.plan_cut(secs, db, dur, bpm, target=target)
            cost, keep, length, ending = self.exhaustive(secs, db, dur, bpm, target)
            self.assertEqual((p["kept"], p["length"], p["ending"], p["cost"]), (keep, length, ending, round(cost, 2)))

    def test_many_sections_stay_fast(self):
        names = ["intro"] + ["verse", "chorus"] * 13 + ["outro"]
        db = grid(8 * len(names))
        dur = db[-1] + 3.4
        secs = edit.snap_sections([{"t": db[8 * i] if i else 0.0, "name": n} for i, n in enumerate(names)], db, dur)
        t = time.time()
        p = edit.plan_cut(secs, db, dur, 100.0, target=180)
        self.assertLess(time.time() - t, 5)
        self.assertLess(abs(p["length"] - 180), 12)


@unittest.skipUnless(UV, "uv not installed")
class Dsp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write(self, name, samples):
        import array
        path = os.path.join(self.tmp, name)
        with open(path, "wb") as f:
            array.array("f", samples).tofile(f)
        return path

    def test_clicks_tempo_and_beats(self):
        import random
        sr, bpm = 22050, 120.0
        rnd = random.Random(1)
        x = [0.0] * (sr * 20)
        for k in range(int(20 / 0.5)):
            i = int((0.3 + k * 0.5) * sr)
            for j in range(int(0.04 * sr)):
                if i + j < len(x):
                    x[i + j] += rnd.uniform(-1, 1) * math.exp(-j / (0.008 * sr)) * (1.0 if k % 4 == 0 else 0.6)
        src = self.write("c.f32", x)
        out = os.path.join(self.tmp, "c.json")
        r = np_run("analyze", src, out, "--sr", str(sr))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with open(out) as f:
            a = json.load(f)
        self.assertAlmostEqual(a["bpm"], bpm, delta=0.5)
        errs = [abs(b - (0.3 + 0.5 * round((b - 0.3) / 0.5))) for b in a["beats"]]
        self.assertLess(max(errs), 0.012)            # onset calibration: within 12 ms

    def test_splice_lengths(self):
        sr = 8000
        x = []
        for i in range(sr * 4):
            v = 0.5 * math.sin(2 * math.pi * 220 * i / sr)
            x += [v, v]
        src = self.write("s.f32", x)
        plan = os.path.join(self.tmp, "p.json")
        with open(plan, "w") as f:
            json.dump({"segments": [[0, 1.0], [2.0, 3.0]], "xfade": 0.1, "fade_out": 0.5}, f)
        dst = os.path.join(self.tmp, "o.f32")
        r = np_run("splice", src, dst, "--sr", str(sr), "--ch", "2", "--plan", plan)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        res = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertAlmostEqual(res["seconds"], 2.0, places=2)
        self.assertEqual(res["seams"], [1.0])
        import array
        y = array.array("f")
        with open(dst, "rb") as f:
            y.frombytes(f.read())
        self.assertEqual(len(y), 2 * 2 * sr)
        self.assertLess(max(abs(v) for v in y), 0.75)     # equal-power xfade of the same tone: no big bump
        self.assertLess(abs(y[-2]), 0.01)                   # faded out

    def test_select(self):
        sr = 8000
        a = self.write("a.f32", [1.0] * sr)
        b = self.write("b.f32", [-1.0] * sr)
        plan = os.path.join(self.tmp, "sel.json")
        with open(plan, "w") as f:
            json.dump({"hop": 0.02, "copies": [a, b], "index": [0] * 20 + [-1] * 10 + [1] * 20, "ramp": 0.01}, f)
        dst = os.path.join(self.tmp, "o.f32")
        r = np_run("select", dst, "--sr", str(sr), "--plan", plan)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        import array
        y = array.array("f")
        with open(dst, "rb") as f:
            y.frombytes(f.read())
        self.assertAlmostEqual(y[int(0.2 * sr)], 1.0, places=3)
        self.assertAlmostEqual(y[int(0.5 * sr)], 0.0, places=3)
        self.assertAlmostEqual(y[int(0.8 * sr)], -1.0, places=3)
        for t, v in ((0.0, 0.5), (0.388, 1.0), (0.4, 0.5), (0.412, 0.0)):      # a 10 ms raised-cosine ramp each side
            self.assertAlmostEqual(y[int(round(t * sr))], v, delta=0.01)


class Library(unittest.TestCase):
    """Jobs and endpoints on a throwaway library, with the slow tools stubbed out."""
    SID = "20260101-000000-abcd"

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        for obj, name, value in ((S, "SONGS", os.path.join(self.tmp, "songs")), (edit, "CACHE", os.path.join(self.tmp, "cache")),
                                 (S.audiolab, "duration", lambda path: 40.0)):
            p = mock.patch.object(obj, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.song(self.SID)

    def song(self, sid, **meta):
        d = os.path.join(S.SONGS, sid)
        os.makedirs(d)
        open(os.path.join(d, "song.wav"), "wb").close()
        S.write_json(os.path.join(d, "meta.json"), dict({"id": sid, "title": "T"}, **meta))

    def grid_stub(self, delay=0.0):
        runs = []

        def analyze(job, wav, hint=None, sections=(), low=None, tmp=None):
            runs.append((hint, list(sections)))
            time.sleep(delay)
            return {"bpm": hint or 100.0, "beats": grid(64, 0.6), "downbeats": grid(16), "chroma": [1.0] * 12, "key": "C major"}
        return runs, mock.patch.object(edit, "analyze_wav", analyze)

    def test_sections_added_later_are_used(self):
        runs, stub = self.grid_stub()
        with stub:
            self.assertEqual(len(edit.get_info({"song": self.SID})["sections"]), 1)
            S.update_meta(self.SID, {"sections": [{"t": 0, "name": "intro"}, {"t": 10.1, "name": "verse"}], "bpm": 101})
            r = edit.get_info({"song": self.SID})
            self.assertEqual([s["name"] for s in r["sections"]], ["intro", "verse"])
            self.assertEqual(r["bpm"], 101.0)
            S.update_meta(self.SID, {"key": "D minor", "title": "Renamed"})
            self.assertEqual(edit.get_info({"song": self.SID})["declared_key"], "D minor")
        self.assertEqual(len(runs), 2)          # the audio is only analysed again when the sections or the tempo change

    def test_requests_at_the_same_time_share_one_analysis(self):
        runs, stub = self.grid_stub(0.2)
        with stub:
            ts = [threading.Thread(target=edit.get_info, args=({"song": self.SID},)) for _ in range(4)]
            [t.start() for t in ts]
            [t.join() for t in ts]
        self.assertEqual(len(runs), 1)

    def test_bad_numbers(self):
        with self.assertRaises(ValueError):
            edit.get_cut_plan({"song": self.SID, "target_seconds": "nan"})
        with self.assertRaises(ValueError):
            edit.job_cut(S.Job("cut", {"song": self.SID, "target_seconds": "nan"}))

    def test_bad_values_fail_before_the_stems_are_made(self):
        self.song("20260101-000000-beef")
        runs, stub = self.grid_stub()
        with stub, mock.patch.object(edit, "stems_of", side_effect=AssertionError("separated first")):
            for v in ("loud", "nan"):
                with self.assertRaisesRegex(ValueError, "vocal_db"):
                    edit.job_mashup(S.Job("mashup", {"a": self.SID, "b": "20260101-000000-beef", "vocal_db": v}))
            with self.assertRaisesRegex(ValueError, "key"):
                edit.job_harmony(S.Job("harmony", {"song": self.SID, "key": "H flat"}))
            with self.assertRaisesRegex(ValueError, "level_db"):
                edit.job_harmony(S.Job("harmony", {"song": self.SID, "level_db": "nan"}))

    def test_work_folders_are_never_shared(self):
        with mock.patch.object(time, "time", return_value=1.0e9):
            self.assertNotEqual(edit.workdir("an"), edit.workdir("an"))

    def test_cleanup_leaves_running_work_alone(self):
        live, dead = edit.workdir("live"), edit.workdir("dead")
        for d, age in ((live, 600), (dead, 86400)):
            os.utime(d, (time.time() - age,) * 2)
        edit.cleanup_work()
        self.assertEqual((os.path.isdir(live), os.path.isdir(dead)), (True, False))


class Processes(unittest.TestCase):
    def test_timeout_stops_the_tools_children(self):
        with tempfile.TemporaryDirectory() as tmp:
            pid = os.path.join(tmp, "pid")
            with self.assertRaisesRegex(RuntimeError, "timed out"):
                edit.run_proc(None, ["/bin/sh", "-c", "sleep 60 & echo $! > '%s'; wait" % pid], "tool", timeout=2)
            with open(pid) as f:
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
        job = S.Job("cut", {})
        job.cancel = True                        # Cancel was pressed while no process was running
        t = time.time()
        with self.assertRaises(S.Cancelled):
            edit.run_proc(job, ["/bin/sleep", "8"], "tool")
        self.assertLess(time.time() - t, 4)

    def test_shifts_run_together_and_one_failure_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            tool, src = os.path.join(tmp, "rb tool"), os.path.join(tmp, "in.wav")
            with open(tool, "w") as f:                    # copies its input after a second; fails when asked for -p 5
                f.write('#!/bin/sh\nsleep 1\ncase "$*" in *"-p 5"*) echo broken; exit 3;; esac\n'
                        'while [ $# -gt 2 ]; do shift; done\ncp "$1" "$2"\n')
            os.chmod(tool, 0o755)
            subprocess.run([S.audiolab.FFMPEG, "-v", "error", "-f", "lavfi", "-i", "sine=d=1:r=48000", src], check=True)
            out = [os.path.join(tmp, "o%d.wav" % i) for i in range(4)]
            with mock.patch.object(edit, "rb_bin", lambda: tool):
                t = time.time()
                edit.rubberband(None, *[(src, o, i, 1.0, True, False) for i, o in enumerate(out)])
                self.assertLess(time.time() - t, 2.5)
                for o in out:
                    self.assertAlmostEqual(edit.rms_db_of(o), edit.rms_db_of(src), delta=0.05)
                with self.assertRaisesRegex(RuntimeError, "broken"):
                    edit.rubberband(None, (src, out[0], 5, 1.0, True, False), (src, out[1], 1, 1.0, True, False))

    @unittest.skipUnless(edit.rb_bin(), "Rubber Band is not installed")
    def test_a_loud_stem_keeps_its_level(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, out = os.path.join(tmp, "in.wav"), os.path.join(tmp, "out.wav")
            subprocess.run([S.audiolab.FFMPEG, "-v", "error", "-f", "lavfi", "-i",
                            "aevalsrc='0.89*sgn(sin(2*PI*110*t))*lt(mod(t,0.5),0.3)':d=8:s=48000",
                            "-c:a", "pcm_f32le", src], check=True)
            for semitones, ratio in ((2, 1.0), (0, 0.95)):
                edit.rubberband(None, (src, out, semitones, ratio, False, False))
                self.assertAlmostEqual(edit.rms_db_of(out), edit.rms_db_of(src), delta=0.5)
                self.assertAlmostEqual(S.audiolab.duration(out), 8 * ratio, delta=0.05)

    def test_retune_job_shifts_both_stems_in_one_go(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        sid, sent = "20260101-000000-abcd", []
        d = os.path.join(tmp, "songs", sid)
        os.makedirs(os.path.join(d, "stems"))
        for name, freq, level in (("song", 330, 0.5), ("stems/vocals", 440, 0.25), ("stems/instrumental", 220, 0.5)):
            subprocess.run([S.audiolab.FFMPEG, "-v", "error", "-f", "lavfi", "-i", "aevalsrc=%s*sin(2*PI*%d*t):d=6:s=48000" % (level, freq),
                            "-ac", "2", os.path.join(d, name + ".wav")], check=True)
        S.write_json(os.path.join(d, "meta.json"), {"id": sid, "title": "T", "has_stems": True})
        grid_of = {"bpm": 100.0, "beats": grid(10, 0.6), "downbeats": grid(3), "chroma": [1.0] * 12, "key": "C major"}

        def tool(job, cmd, what, **k):
            sent.append(cmd[-1])
            for line in cmd[-1].splitlines():
                if " & p" in line:
                    src, dst = shlex.split(line.split(" & p")[0])[-2:]
                    shutil.copy(src, dst)
            return ""
        job = S.Job("retune-song", {"song": sid, "semitones": 2})
        with mock.patch.object(S, "SONGS", os.path.join(tmp, "songs")), mock.patch.object(edit, "CACHE", os.path.join(tmp, "cache")), \
                mock.patch.object(edit, "analyze_wav", lambda *a, **k: dict(grid_of)), mock.patch.object(edit, "rb_bin", lambda: "rb"), \
                mock.patch.object(edit, "pitch_track", lambda *a, **k: [220.0] * 300), mock.patch.object(edit, "run_proc", tool), \
                mock.patch.object(edit, "ff", wraps=edit.ff) as ff:
            edit.job_retune(job)
            new = S.song_dir(job.result["song"])
            self.assertTrue(os.path.exists(os.path.join(new, "song.wav")))
            self.assertEqual(S.read_json(os.path.join(new, "meta.json"))["edit"]["semitones"], 2)
        self.assertEqual(len(sent), 1)                       # both stems in one go
        self.assertEqual([a.args[1] for a in ff.call_args_list].count("restoring the level"), 2)


class Registry(unittest.TestCase):
    def test_exports(self):
        self.assertEqual(sorted(edit.JOBS), ["cut", "harmony", "mashup", "retune-song"])
        self.assertEqual(sorted(edit.GET), ["cut-plan", "mashup-plan", "song-info"])
        caps = edit.CAPS()
        for k in ("rubberband", "numpy_tools", "separator"):
            self.assertIn("installed", caps[k])
            self.assertIn("license", caps[k])

    def test_bad_input(self):
        with self.assertRaises(ValueError):
            edit.get_cut_plan({"song": ""})
        with self.assertRaises(ValueError):
            edit.get_mashup_plan({"a": "nope", "b": "nope2"})


if __name__ == "__main__":
    unittest.main()
