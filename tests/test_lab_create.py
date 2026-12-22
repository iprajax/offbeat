"""Create lab tests: hum to song maths (tempo, key, grid, score), melody agreement, take-farm ranking, prompt coach.
Stdlib unittest; no model runs unless LAB_SLOW=1. Run: python3 -m unittest tests.test_lab_create -v"""
import json, os, random, re, shutil, subprocess, sys, tempfile, time, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))
import songstudio as S  # noqa: E402
from lab import create as C  # noqa: E402
import create_hum_synth as H  # noqa: E402

C.register(S)
SLOW = os.environ.get("LAB_SLOW") == "1"


def tune(name="ode", bpm=100, transpose=0, jitter=0.0, seed=1):
    notes, _ = H.notes_of(name, bpm, transpose)
    rng = random.Random(seed)
    return [dict(n, t0=n["t0"] + rng.uniform(-jitter, jitter), t1=n["t1"] + rng.uniform(-jitter, jitter) - 0.03)
            for n in notes]


class Keys(unittest.TestCase):
    def test_detect_key(self):
        self.assertEqual(C.detect_key(tune("ode"))["name"], "C major")
        self.assertEqual(C.detect_key(tune("ode", transpose=2))["name"], "D major")
        self.assertEqual(C.detect_key(tune("twinkle", transpose=-5))["name"], "G major")

    def test_parse_key(self):
        self.assertEqual(C.parse_key("B minor")["abc"], "Bm")
        self.assertEqual(C.parse_key("Eb major")["abc"], "Eb")
        self.assertEqual(C.parse_key("F#m")["abc"], "F#m")
        self.assertIsNone(C.parse_key("hello"))
        self.assertEqual(C.parse_key("E flat minor")["name"], "Eb minor")
        self.assertEqual(C.parse_key("F-sharp major")["name"], "F# major")
        for raga in ("Bhairavi", "Dorian", "Desh"):
            self.assertIsNone(C.parse_key(raga), raga)
        self.assertEqual(C.key_from_style("Punjabi, dhol, B minor, 92 BPM")["abc"], "Bm")
        self.assertEqual(C.bpm_from_style("Punjabi, dhol, B minor, 92 BPM"), 92.0)

    def test_spelling(self):
        # in Bb major: Bb is written B (signature), B natural needs =B; in E major G# is G, G natural =G
        self.assertEqual(C.spell(70, -2), ("B", -1, 4))
        self.assertEqual(C.spell(71, -2)[0:2], ("B", 0))
        self.assertEqual(C.spell(68, 4), ("G", 1, 4))
        self.assertEqual(C.spell(61, 0), ("C", 1, 4))
        self.assertEqual(C.abc_pitch("C", 4), "C")
        self.assertEqual(C.abc_pitch("C", 5), "c")
        self.assertEqual(C.abc_pitch("C", 6), "c'")
        self.assertEqual(C.abc_pitch("A", 3), "A,")


class Tempo(unittest.TestCase):
    def test_bpm_from_onsets(self):
        for name, bpm in (("ode", 100), ("twinkle", 92), ("ode", 76), ("twinkle", 128)):
            got, conf = C.detect_bpm(tune(name, bpm, jitter=0.02))
            self.assertLess(abs(got - bpm) / bpm, 0.03, (name, bpm, got))

    def test_quantise_bar_phase(self):
        q = C.quantise(tune("ode", 100, jitter=0.02), 100)
        self.assertEqual(q["bars"], 8)                 # 8 bars, first note on the downbeat
        self.assertEqual(q["notes"][0]["u0"], 0)
        self.assertEqual(q["notes"][-1]["u1"], 8 * 32)
        self.assertLess(q["error_ms"], 40)
        durs = [n["u1"] - n["u0"] for n in q["notes"]]
        self.assertEqual(durs[12:15], [12, 4, 16])    # E. D D2


class Score(unittest.TestCase):
    def setUp(self):
        notes = tune("ode", 100)
        self.q = C.quantise(notes, 100)
        self.key = C.detect_key(notes)

    def test_score_format(self):
        abc, tl, info = C.build_score(self.q, self.key, 100, ["verse", "chorus"])
        self.assertIn("L:1/32", abc)
        self.assertIn("Q:1/4=100", abc)
        self.assertIn("K:C", abc)
        secs = [s["name"] for s in S.score_sections(abc)]
        self.assertEqual(secs, ["intro", "verse", "chorus", "outro"])
        self.assertAlmostEqual(S.score_length(abc), 18 * 2.4 - 1.4, places=1)
        # every bar of the vocal voice holds exactly 32 units
        for line in abc.splitlines():
            if "|" in line and not line.startswith(("V:", "Z")) and not line.startswith("%"):
                for bar in [b for b in line.split("|") if b and not b.startswith("Z")]:
                    units = sum(int(x or 1) for x in re.findall(r"[A-Ga-gz][,']*(\d*)", bar))
                    self.assertEqual(units, 32, bar)
        self.assertEqual(len(tl), 2 * len(self.q["notes"]))
        self.assertAlmostEqual(tl[0]["t0"], 2.4, places=2)     # after one intro bar
        # the studio does not relabel a score that already has sung sections
        self.assertFalse(S.fit_sections(abc, "[Verse]\nla la")[1])

    def test_ties_across_bars(self):
        q = {"notes": [{"u0": 24, "u1": 40, "midi": 60}], "bar_units": 32, "bars": 2}
        bars = C.bar_tokens(q["notes"], 2, 32, 0)
        self.assertEqual(bars, ["z24C8-", "C8z24"])

    def test_accidentals_persist_in_bar(self):
        notes = [{"u0": 0, "u1": 8, "midi": 61}, {"u0": 8, "u1": 16, "midi": 60}, {"u0": 16, "u1": 32, "midi": 61}]
        self.assertEqual(C.bar_tokens(notes, 1, 32, 0), ["^C8=C8^C16"])

    def test_plan_and_lyrics(self):
        plan, lyr, dropped = C.plan_sections(None, self.q, 100, 45)
        self.assertEqual(plan, ["verse", "chorus"])
        plan, lyr, dropped = C.plan_sections(None, self.q, 100, 30)
        self.assertEqual(plan, ["verse"])
        ly = "[Intro]\n\n[Verse]\nline one\nline two\n[Chorus]\nhook\n[Verse 2]\nmore\n"
        plan, lyr, dropped = C.plan_sections(ly, self.q, 100, 45)
        self.assertEqual(plan, ["verse", "chorus"])
        self.assertEqual(dropped, 1)
        self.assertIn("[Chorus]\nhook", lyr)
        self.assertNotIn("more", lyr)
        voc = C.vocable_lyrics(["verse", "chorus"], self.q["notes"], 32)
        self.assertTrue(voc.startswith("[Verse]\nla la"))
        self.assertEqual(voc.count(" ") + voc.count("\n") - voc.count("\n\n") * 1 >= len(self.q["notes"]), True)
        sylls = sum(len(l.split()) for l in voc.split("[Chorus]")[0].splitlines() if not l.startswith("["))
        self.assertEqual(sylls, len(self.q["notes"]))

    def test_hum_to_score_given_key_transposes(self):
        notes = tune("ode", 100)
        sc = C.hum_to_score(notes, {"style": "pop", "key": "D major", "max_seconds": 45})
        self.assertEqual(sc["key"], "D major")
        self.assertEqual(sc["bpm"], 100.0)
        pcs = set(n["midi"] % 12 for n in sc["notes"])
        self.assertTrue(pcs <= {2, 4, 6, 7, 9, 11, 1})
        self.assertTrue(sc["vocables"])
        with self.assertRaises(ValueError):
            C.hum_to_score(notes[:2], {"style": "pop"})

    def test_style_tempo_and_key(self):
        notes = tune("ode", 100)
        sc = C.hum_to_score(notes, {"style": "pop, 120 BPM, A minor"})
        self.assertEqual((sc["bpm"], sc["bpm_source"], sc["key"], sc["key_source"]), (120.0, "style", "A minor", "style"))
        sc = C.hum_to_score(notes, {"style": "pop, 120 BPM, A minor", "bpm": "auto", "key": "auto"})
        self.assertEqual((sc["bpm"], sc["bpm_source"], sc["key_source"]), (100.0, "detected", "detected"))

    def test_lyrics_under_other_tags_are_sung(self):
        """[Mukhda]/[Antara]/[Rap] words used to vanish without a word: the song came out with no lyrics at all."""
        ly = "[Mukhda]\nसांझ ढली\n\n[Antara]\nराह तकदी"
        plan, lyr, dropped = C.plan_sections(ly, self.q, 100, 45)
        self.assertEqual((plan, dropped), (["chorus", "verse"], 0))
        self.assertEqual(lyr, "[Chorus]\nसांझ ढली\n\n[Verse]\nराह तकदी")
        plan, lyr, dropped = C.plan_sections("[Verse]\na\n[Rap]\nb\n[Solo]\n[Chorus]\nc", self.q, 100, 45)
        self.assertEqual((plan, dropped), (["verse", "verse"], 1))        # the rap counts, the empty solo does not
        self.assertEqual(C.plan_sections("[Intro]\nooh ooh", self.q, 100, 45)[:2], (["verse"], "[Verse]\nooh ooh"))
        sc = C.hum_to_score(tune("ode", 100), {"style": "pop", "lyrics": "[Verse]\n\n[Chorus]\n", "max_seconds": 45})
        self.assertTrue(sc["vocables"])                                  # tags without words: la la, not silence
        self.assertIn("la la", sc["lyrics"])

    def test_impossible_tempo_and_grid_are_refused(self):
        """A negative tempo doubled forever (and with it the job queue); an odd grid put every note off the beat."""
        for bad in ({"bpm": -5}, {"bpm_max": 0.0001, "bpm_min": 60}, {"bpm_max": "0"}, {"grid": 3}, {"grid": 16}):
            with self.assertRaises(ValueError, msg=str(bad)):
                C.hum_to_score(tune("ode", 100), dict({"style": "pop"}, **bad))


class Agreement(unittest.TestCase):
    def test_identity_and_transposed(self):
        notes = tune("ode", 100)
        a = C.melody_agreement(notes, notes)
        self.assertEqual(a["time_locked"]["within_1_pct"], 100.0)
        self.assertEqual(a["sequence"]["contour_pct"], 100.0)
        self.assertAlmostEqual(a["lag_s"], 0.0, delta=0.11)
        self.assertLess(a["chance"]["time_locked_exact_pct"], 60)
        up = [dict(n, midi=n["midi"] + 7) for n in notes]   # sung a fifth higher: key alignment folds it out
        b = C.melody_agreement(notes, up)
        self.assertEqual(b["shift"], -5)                     # +7 folded into the octave
        self.assertEqual(b["time_locked"]["exact_pct"], 100.0)

    def test_drift_and_other_tune(self):
        notes = tune("ode", 100)
        late = [dict(n, t0=n["t0"] * 1.04 + 0.3, t1=n["t1"] * 1.04 + 0.3) for n in notes]
        a = C.melody_agreement(notes, late)
        self.assertGreaterEqual(a["sequence"]["note_pct"], 90)
        shifted = [dict(n, t0=n["t0"] + 1.2, t1=n["t1"] + 1.2) for n in notes]   # the take sits 1.2 s late
        b = C.melody_agreement(notes, shifted)
        self.assertAlmostEqual(b["lag_s"], 1.2, delta=0.11)
        self.assertEqual(b["time_locked"]["exact_pct"], 100.0)
        other = tune("twinkle", 100)
        b = C.melody_agreement(notes, other)
        self.assertLess(b["time_locked"]["exact_pct"], 60)
        self.assertLess(b["sequence"]["note_pct"], a["sequence"]["note_pct"])

    def test_transcription_accuracy(self):
        truth = tune("ode", 100)
        got = [dict(n, midi=n["midi"] + 12) for n in truth[:-2]]
        r = C.transcription_accuracy(truth, got)
        self.assertEqual(r["pitch_exact_pct"], round(100 * 28 / 30.0, 1))
        self.assertEqual(r["shift"], 0)


class Farm(unittest.TestCase):
    def test_seeds_and_weights(self):
        self.assertEqual(C.parse_seeds("5, 9", 4), [5, 9, 10, 11])
        self.assertEqual(len(set(C.parse_seeds(None, 6))), 6)
        w = C.parse_weights({"qc": 2})
        self.assertEqual(w["qc"], 2.0)
        self.assertEqual(C.parse_weights('{"genre": 0}')["genre"], 0.0)
        with self.assertRaises(ValueError):
            C.parse_weights({"vibes": 1})

    def test_rank(self):
        takes = [{"take": 1, "song": "a", "parts": {"qc": 60, "lyric": 50, "genre": None}},
                 {"take": 2, "song": "b", "parts": {"qc": 80, "lyric": 40, "genre": 70}},
                 {"take": 3, "song": None, "error": "boom", "parts": {}},
                 {"take": 4, "song": "d", "parts": {"qc": 70, "lyric": 70, "genre": 10}}]
        parts = C.rank_takes(takes, dict(C.DEFAULT_WEIGHTS))
        self.assertEqual(parts, ["qc", "lyric"])          # genre is missing for one finished take: left out
        self.assertEqual([t["rank"] for t in takes], [3, 2, None, 1])
        self.assertEqual(takes[3]["score"], 70.0)

    def test_genre_named_late_in_the_style_line(self):
        """Only the first 48 characters were read, so most of the atlas's own prompts did not name their genre."""
        g = S.LAB["genre"]
        self.assertEqual(C.genre_from_style("Hindi, warm close female vocal, soft pads and piano, 70 BPM, ghazal"), "ghazal")
        hit = [C.genre_from_style(g.get_suggest({"genre": x["slug"]})["style"]) == x["slug"] for x in g.all_genres()]
        self.assertGreater(sum(hit), 0.8 * len(hit))

    def test_has_words(self):
        self.assertFalse(C.has_words("[Verse]\nla la la na na"))
        self.assertTrue(C.has_words("[Verse]\nsaanjh dhali te deeva baleya"))


class FarmJob(unittest.TestCase):
    """The farm and its child jobs against a throwaway library; the engine is a stand-in."""
    P = {"style": "pop, piano", "lyrics": "[Verse]\nsome real words here", "n": 3, "analyze": False}

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)
        for obj, name, val in ((S, "SONGS", self.d + "/songs"), (S, "LOGS", self.d + "/logs"),
                               (C, "FARMS", self.d + "/farms"), (S, "JOBS", {}), (S, "job_song", self.take)):
            self.addCleanup(setattr, obj, name, getattr(obj, name))
            setattr(obj, name, val)
            if isinstance(val, str):
                os.makedirs(val)

    def song(self, sid):
        os.makedirs(S.song_dir(sid))
        S.write_json(os.path.join(S.song_dir(sid), "meta.json"), {"id": sid, "title": "t", "qc": {"score": 70, "lyric_match": 60}})

    def meta(self, sid):
        return S.read_json(os.path.join(S.song_dir(sid), "meta.json"))

    def take(self, child):
        sid = "take-%d" % len(os.listdir(S.SONGS))
        self.song(sid)
        child.result = {"song": sid}

    def farm(self):
        job = S.Job("take-farm", dict(self.P))
        S.JOBS[job.id] = job
        try:
            C.job_take_farm(job)
        except S.Cancelled:
            pass
        job.finished = time.time()
        return C.get_farm({"id": job.result["farm"]})

    def test_take_deleted_while_the_farm_runs(self):
        rank = C.rank_takes
        self.addCleanup(setattr, C, "rank_takes", rank)

        def rank_then_delete(takes, weights):
            out = rank(takes, weights)
            if len(takes) == 3 and all(t["song"] for t in takes):
                shutil.rmtree(S.song_dir("take-0"), True)
            return out
        C.rank_takes = rank_then_delete
        doc = self.farm()
        self.assertEqual(doc["status"], "done")
        self.assertIn(doc["best"], ("take-1", "take-2"))
        self.assertEqual(self.meta(doc["best"])["farm"]["rank"], 1)

    def test_a_dead_farm_does_not_look_running(self):
        def last(child):
            self.take(child)
            for j in S.JOBS.values():
                j.cancel = True                 # Cancel lands after the engine finished, before the next check
        S.job_song = last
        doc = self.farm()
        self.assertEqual(doc["status"], "cancelled")
        path = C.farm_path(doc["id"])
        S.write_json(path, dict(S.read_json(path), status="running"))
        S.JOBS.clear()                          # the server was restarted
        self.assertEqual(C.get_farms({})["farms"][0]["status"], "failed")

    def test_child_scratch_folders_are_removed(self):
        def dies(child):
            _, work = child.new_song()
            with open(os.path.join(work, "run.log"), "w") as f:
                f.write("engine log")
            raise RuntimeError("engine died")
        with self.assertRaises(RuntimeError):
            C.run_child(S.Job("take-farm", {}), dies, {}, "x")
        self.assertEqual(os.listdir(S.SONGS), [])
        self.assertEqual(len(os.listdir(S.LOGS)), 1)

    def test_cancel_reaches_a_process_started_later(self):
        job = S.Job("take-farm", {})

        def between_runs(child):
            job.cancel = True                   # S.cancel_job found no process to stop
            child.proc = subprocess.Popen(["sleep", "20"], start_new_session=True)
            child.proc.wait()
            raise S.Cancelled()
        t0 = time.time()
        with self.assertRaises(S.Cancelled):
            C.run_child(job, between_runs, {}, "x")
        self.assertLess(time.time() - t0, 10)

    def test_hum_song_keeps_edits_made_meanwhile(self):
        """The hum job writes its summary last, minutes after the song appeared in the library."""
        def prepare(src, hum, start, end):
            with open(hum, "w") as f:
                f.write("hum")
            return 10.0
        update = S.update_meta

        def rename_first(sid, change):          # the user renames the song just before the job's last write
            update(sid, {"title": "My song"})
            return update(sid, change)
        for obj, name, val in ((S, "UPLOADS", self.d), (S, "update_meta", rename_first), (C, "prepare_hum", prepare),
                               (C, "resolve_hum", lambda p: ("in.wav", {"kind": "upload"})),
                               (C, "read_notes", lambda *a: tune("ode", 100))):
            self.addCleanup(setattr, obj, name, getattr(obj, name))
            setattr(obj, name, val)
        job = S.Job("hum-song", {"upload": "x", "style": "pop", "verify": False})
        C.job_hum_song(job)
        m = self.meta(job.result["song"])
        self.assertEqual((m["title"], m["hum"]["bpm"], len(m["edits"])), ("My song", 100.0, 1))


class Coach(unittest.TestCase):
    def songs(self):
        out = []
        rng = random.Random(3)
        for i in range(24):
            warm = i % 2 == 0
            style = "pop, %s, piano, %d BPM" % ("warm vocal" if warm else "harsh vocal", 90 + i % 3 * 10)
            q = 70 + rng.uniform(-8, 8) if warm else 45 + rng.uniform(-8, 8)
            out.append({"id": "s%d" % i, "style": style, "engine": "yue2", "has_audio": True,
                        "qc": {"score": q, "lyric_match": q}, "lyrics": "[Verse]\nsome real words here",
                        "rating": 5 if warm and i % 4 == 0 else None})
        out.append({"id": "d1", "style": "pop, harsh vocal", "derived": True, "qc": {"score": 99}})
        out.append({"id": "x1", "style": "noise", "engine": "ace_step", "qc": {"score": 99}})
        return out

    def test_terms(self):
        tags, words = C.prompt_terms("Punjabi, warm female vocal, B minor, 92 BPM")
        self.assertIn("warm female vocal", tags)
        self.assertIn("minor key", tags)
        self.assertIn("tempo 90s", tags)
        self.assertIn("warm", words)
        self.assertNotIn("92", words)

    def test_coach_finds_the_signal(self):
        r = C.coach("pop, harsh vocal, piano", songs=self.songs())
        self.assertEqual(r["songs"], 24)                   # derived and other-engine songs left out
        works = [s["term"] for s in r["works"]]
        self.assertTrue("warm vocal" in works or "warm" in works)
        self.assertIn("harsh vocal", [s["term"] for s in r["draft"]["remove"]])
        self.assertIn("warm vocal", [s["term"] for s in r["draft"]["add"]])
        piano = [s for s in r["tags"] if s["term"] == "piano"]
        self.assertEqual(piano, [])                        # in every prompt: nothing to compare against

    def test_takes_of_one_prompt_count_once(self):
        songs = [{"id": "t%d" % i, "style": "same prompt", "engine": "yue2", "qc": {"score": 80}} for i in range(5)]
        songs += [{"id": "o", "style": "other prompt", "engine": "yue2", "qc": {"score": 20}}]
        r = C.coach(None, songs=songs)
        self.assertEqual(r["prompts"], 2)
        self.assertEqual(r["songs"], 6)

    def test_library_coach_is_fast(self):
        import time
        t = time.time()
        r = C.get_coach({"prompt": "Punjabi, warm female vocal, afro house"})
        self.assertLess(time.time() - t, 2.0)
        self.assertIn("draft", r)


class Module(unittest.TestCase):
    def test_loaded(self):
        self.assertNotIn("create", S.LAB_ERRORS)
        mod = S.LAB["create"]
        self.assertIn("hum-song", S.RUNNERS)
        self.assertIn("take-farm", S.RUNNERS)
        self.assertEqual(sorted(mod.GET), ["coach", "farm", "farms", "hum"])
        self.assertIn("hum", mod.CAPS())

    def test_bad_input(self):
        with self.assertRaises(ValueError):
            C.get_farm({"id": "../etc"})
        with self.assertRaises(ValueError):
            C.resolve_hum({})
        job = S.Job("take-farm", {"n": 12, "style": "pop"})
        with self.assertRaises(ValueError):
            C.job_take_farm(job)

    def test_hum_cut(self):
        """Never more than 90 s goes to the note reader, also when an end is given; end before start is a clear error."""
        with tempfile.TemporaryDirectory() as d:
            src, out = os.path.join(d, "in.wav"), os.path.join(d, "hum.wav")
            subprocess.run([S.audiolab.FFMPEG, "-v", "error", "-f", "lavfi", "-i", "sine=d=120", src], check=True)
            self.assertAlmostEqual(C.prepare_hum(src, out, None, 115), C.MAX_HUM, places=0)
            self.assertAlmostEqual(C.prepare_hum(src, out, 10, 30), 20, places=0)
            with self.assertRaises(ValueError):
                C.prepare_hum(src, out, 30, 10)

    def test_synth_hum_file(self):
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "h.wav")
            subprocess.run([sys.executable, os.path.join(ROOT, "tools", "create_hum_synth.py"), out, "--tune",
                            "twinkle", "--bpm", "120"], check=True, capture_output=True)
            with open(out[:-4] + ".json") as f:
                g = json.load(f)
            self.assertEqual(len(g["notes"]), 28)
            self.assertAlmostEqual(S.audiolab.duration(out), g["duration"], places=1)


@unittest.skipUnless(SLOW, "model run: set LAB_SLOW=1")
class Slow(unittest.TestCase):
    def test_read_synth_hum(self):
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "h.wav")
            subprocess.run([sys.executable, os.path.join(ROOT, "tools", "create_hum_synth.py"), out], check=True)
            with open(out[:-4] + ".json") as f:
                truth = json.load(f)["notes"]
            job = S.Job("t", {})
            with S.engine_lock(job):
                got = C.read_notes(job, out, d, os.path.join(d, "log.txt"))
            r = C.transcription_accuracy(truth, got)
            self.assertGreaterEqual(r["pitch_exact_pct"], 90)


if __name__ == "__main__":
    unittest.main()
