"""Server tests: queue, HTTP guard, files, and the ACE Music v1 Flash job against a stand-in engine (no model needed)."""
import http.client, json, os, shutil, stat, sys, tempfile, threading, time, unittest
from unittest import mock
from urllib.parse import quote

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import audiolab, rights  # noqa: E402
import songstudio as S  # noqa: E402

# Plays audiocpp_cli: records its arguments, prints the log lines the app reads, writes the files asked for.
FAKE_ENGINE = r'''#!%s
import json, os, sys, wave
a = sys.argv[1:]
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "calls.jsonl"), "a") as f:
    f.write(json.dumps(a) + "\n")
get = lambda k: a[a.index(k) + 1] if k in a else None
opts = dict(v.split("=", 1) for k, v in zip(a, a[1:]) if k == "--request-option")
if "FAIL_ANE" in os.environ and any("ane" in v for v in a):
    print("Core ML ANE runner failed"); sys.exit(1)
if "FAIL" in os.environ:
    print("out of memory"); sys.exit(1)
for f in sorted(os.listdir(get("--batch-audio-dir"))) if get("--batch-audio-dir") else []:
    print("request_index=0\nrequest_id=%%s\ntext_output=heard %%s" %% (f[:-4], f[:-4]))
out = get("--out-dir")
print("[TRACE ts=20261222-130000] ace_music.plan.tokens 200")
if out and ("generate_score" in opts or opts.get("stop_after") == "abc"):
    open(os.path.join(out, "score.abc"), "w").write("X:1\nM:4/4\nL:1/16\nQ:1/4=120\nK:C\n%% verse\nV: Vocal\nZ2|\n%% chorus\nV: Vocal\nc16|\n")
    print("[TRACE ts=20261222-130010] ace_music.abc.tokens 700")
if out and "export_semantic" in opts:
    json.dump([1] * 100, open(os.path.join(out, "semantic.json"), "w"))
if get("--out"):
    with wave.open(get("--out"), "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(48000); w.writeframes(b"\1\2\3\4" * 48000 * 4)
print("[TRACE ts=20261222-130030] ace_music.audio.frames 100")
''' % sys.executable


class Case(unittest.TestCase):
    """Runs the app in a throwaway folder with the stand-in engine."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        cli = os.path.join(self.tmp, "audiocpp_cli")
        with open(cli, "w") as f:
            f.write(FAKE_ENGINE)
        os.chmod(cli, os.stat(cli).st_mode | stat.S_IXUSR)
        model = os.path.join(self.tmp, "flash")
        os.makedirs(model)
        open(os.path.join(model, "ace-music-v1-flash-q8_0.gguf"), "w").close()
        dirs = {k: os.path.join(self.tmp, k.lower()) for k in ("SONGS", "UPLOADS", "LOGS")}
        for d in dirs.values():
            os.makedirs(d)
        tools = {k: os.path.join(self.tmp, "none") for k in S.TOOLS}
        for p in (mock.patch.multiple(S, OUT=self.tmp, CLI=cli, FLASH=model, TOOLS=tools, SONG_CACHE={}, JOBS={}, QUEUE=[],
                                      RATES=dict(S.DEFAULT_RATES), RATES_PATH=os.path.join(self.tmp, "rates.json"), **dirs),
                  mock.patch.object(S.engine_version, "cached", (0, 9, 9), create=True),
                  mock.patch.object(S, "log", lambda *a: None)):
            p.start()
            self.addCleanup(p.stop)

    def calls(self):
        path = os.path.join(self.tmp, "calls.jsonl")
        if not os.path.exists(path):
            return []
        with open(path) as f:
            return [json.loads(line) for line in f]

    def run_job(self, kind, **params):
        job = S.Job(kind, params)
        try:
            S.RUNNERS[kind](job)
            job.status = "done"
        except Exception:
            job.status = "failed"
            raise
        finally:
            job.cleanup()
        return job

    def meta(self, job):
        return S.read_json(os.path.join(S.SONGS, job.result["song"], "meta.json"))


def options(call):
    return dict(v.split("=", 1) for k, v in zip(call, call[1:]) if k in ("--request-option", "--session-option"))


class Flash(Case):
    def test_song_with_score(self):
        job = self.run_job("flash", style="warm indie pop", lyrics="[Verse]\nhello", max_seconds=60, seed=5, language="hindi")
        call, m = self.calls()[0], self.meta(job)
        o = options(call)
        self.assertEqual(call[call.index("--family") + 1], "ace_music")
        self.assertEqual((o["duration_sec"], o["language"], o["generate_score"], o["export_semantic"], o["loop_depth"]),
                         ("60.00", "hi", "true", "true", "2"))
        self.assertIn("ane", o["ace_music.exec_plan"])
        self.assertEqual((m["engine"], m["seed"], m["frames"], m["has_score"], m["has_audio"]), ("ace_music", 5, 100, True, True))
        self.assertEqual([s["name"] for s in m["sections"]], ["verse", "chorus"])
        self.assertEqual(m["rights"]["light"], "amber")
        self.assertEqual(os.listdir(S.SONGS), [job.result["song"]])      # no work folder left behind

    def test_devanagari_is_sent_in_latin_letters(self):
        lyrics = "[Verse]\nनए सपने\nਚੰਨ hello"
        job = self.run_job("flash", style="pop", lyrics=lyrics, language="Hindi")
        self.assertEqual(options(self.calls()[0])["lyrics"], "[Verse]\nnaye sapne\nਚੰਨ hello")
        self.assertEqual(self.meta(job)["lyrics"], lyrics)

    def test_score_only_then_render_the_edited_score(self):
        plan = self.run_job("flash", style="pop", lyrics="[Verse]\nhello", score_only=True)
        self.assertEqual(options(self.calls()[0])["stop_after"], "abc")
        self.assertNotIn("--out", self.calls()[0])
        self.assertEqual((self.meta(plan)["kind"], self.meta(plan)["has_audio"]), ("plan", False))
        song = self.run_job("flash", style="pop", lyrics="[Verse]\nhello", abc="X:1\nK:C\nV: Vocal\nc4|", mode="remake")
        o = options(self.calls()[1])
        self.assertIn("abc_file", o)
        self.assertNotIn("generate_score", o)                             # the supplied score wins
        self.assertEqual((self.meta(song)["abc_source"], self.meta(song)["has_score"]), ("supplied", True))

    def test_a_remake_by_the_other_engine(self):
        """YuE2 renders the song's own tokens: it keeps the measured lead and the credit, not the other step count."""
        song = self.run_job("flash", style="pop", lyrics="[Verse]\nhello", flash_steps=15)
        sid = song.result["song"]
        S.update_meta(sid, {"lead": 1.5, "tools_used": ["htdemucs"]})
        with mock.patch.object(S, "model_args", lambda q: (["--task", "gen", "--family", "yue2"], "yue2.gguf", "vae.gguf")):
            m = self.meta(self.run_job("render", parent=sid))
        call = self.calls()[-1]
        self.assertNotIn("num_inference_steps=15", " ".join(call))
        self.assertEqual(call[call.index("--peak-policy") + 1], "lookahead")
        self.assertEqual((m["lead"], m["sections"]), (1.5, [{"t": 0.0, "name": "verse"}, {"t": 2.5, "name": "chorus"}]))
        self.assertEqual((m["engine"], m["tools_used"], m["rights"]["light"]), ("yue2", ["ace_music"], "amber"))

    def test_text_the_model_would_cut_off_is_refused(self):
        with self.assertRaisesRegex(ValueError, "over ACE Music's limit"):
            self.run_job("flash", style="pop", lyrics="[Verse]\n" + "la " * 1500)
        self.assertEqual(self.calls(), [])

    def test_falls_back_to_the_gpu_decoder(self):
        with mock.patch.dict(os.environ, FAIL_ANE="1"):
            job = self.run_job("flash", style="pop", lyrics="")
        self.assertEqual(len(self.calls()), 2)
        self.assertNotIn("ace_music.exec_plan", options(self.calls()[1]))
        self.assertEqual(self.meta(job)["decoder"], "gpu")

    def test_stop_pressed_while_the_engine_starts(self):
        job = S.Job("flash", {"style": "pop"})
        start = S.subprocess.Popen

        def late(*a, **k):
            p = start(*a, **k)
            job.cancel = True           # after the check before the start, before job.proc is known
            return p
        with mock.patch.object(S.subprocess, "Popen", late), mock.patch.object(S, "stop_process") as stop:
            with self.assertRaises(S.Cancelled):
                S.job_flash(job)
        self.assertTrue(stop.called)
        job.cleanup()

    def test_other_failures_are_not_retried(self):
        with mock.patch.dict(os.environ, FAIL="1"), self.assertRaisesRegex(RuntimeError, "out of memory"):
            self.run_job("flash", style="pop")
        self.assertEqual(len(self.calls()), 1)

    def test_old_engine_and_missing_model_say_what_to_run(self):
        with mock.patch.object(S.engine_version, "cached", (0, 9, 8)), self.assertRaisesRegex(RuntimeError, "install_engine"):
            self.run_job("flash", style="pop")
        with mock.patch.object(S, "FLASH", self.tmp + "/no"), self.assertRaisesRegex(RuntimeError, "download_models.sh flash"):
            self.run_job("flash", style="pop")

    def test_cover_is_flagged(self):
        job = self.run_job("flash", style="pop", abc="X:1\nK:C\nV: Vocal\nc4|", mode="cover", source_upload="a-yt.m4a")
        self.assertEqual(self.meta(job)["rights_flags"], ["cover", "youtube"])
        self.assertEqual(self.meta(job)["rights"]["light"], "red")

    def test_licence_names_the_threshold(self):
        r = rights.commercial({"engine": "ace_music"})
        self.assertEqual(r["light"], "amber")
        self.assertIn("500,000", r["reasons"][0])
        self.assertIn("ACE Music", rights.disclosure_text({"engine": "ace_music"})["credits"])

    def test_speeds_are_learned(self):
        self.run_job("flash", style="pop", max_seconds=60)
        self.assertNotEqual(S.RATES["flash_abc_s"], S.DEFAULT_RATES["flash_abc_s"])


class Queue(Case):
    def test_failed_job_keeps_its_log_and_drops_its_folder(self):
        job = S.Job("flash", {"style": "pop"})
        with mock.patch.dict(os.environ, FAIL="1"):
            try:
                S.job_flash(job)
            except RuntimeError:
                job.status = "failed"
        job.cleanup()
        self.assertEqual(os.listdir(S.SONGS), [])
        self.assertIn("out of memory", S.read_text(os.path.join(S.LOGS, "failed-flash-%s.log" % job.id)))

    def test_queue_survives_a_restart(self):
        with mock.patch.object(S, "PERSIST", True):
            waiting, running = S.submit("song", {"style": "a"}), S.submit("flash", {"style": "b"})
            running.status = "running"
            S.QUEUE.remove(running)
            S.save_queue()
            S.JOBS.clear(), S.QUEUE.clear()
            S.restore_queue()
        self.assertEqual([j.id for j in S.QUEUE], [waiting.id])
        self.assertEqual(S.JOBS[running.id].status, "failed")
        self.assertIn("Interrupted", S.JOBS[running.id].error)
        again = S.retry_job(running.id)
        self.assertEqual((again.status, again.kind, again.params), ("queued", "flash", {"style": "b"}))
        self.assertNotIn(running.id, S.JOBS)
        with self.assertRaises(ValueError):
            S.retry_job(waiting.id)

    def test_job_result_keeps_edits_made_meanwhile(self):
        d = os.path.join(S.SONGS, "a")
        os.makedirs(d)
        S.write_json(os.path.join(d, "meta.json"), {"id": "a", "n": 0})
        bump = lambda: [S.update_meta("a", lambda m: m.update(n=m["n"] + 1)) for _ in range(50)]
        threads = [threading.Thread(target=bump) for _ in range(6)]
        [t.start() for t in threads], [t.join() for t in threads]
        self.assertEqual(S.read_json(os.path.join(d, "meta.json"))["n"], 300)

    def test_batch_runs_one_process_for_many_chunks(self):
        src = os.path.join(self.tmp, "in.wav")
        audiolab._run(["-y", "-f", "lavfi", "-i", "anullsrc=r=16000", "-t", "23", src])
        folder = audiolab.split_chunks(src, os.path.join(self.tmp, "chunks"), shortest=4)
        heard = S.run_batch(S.Job("analyze", {}), [], folder, "Hearing", os.path.join(self.tmp, "log"))
        self.assertEqual(heard, {"00000": "heard 00000", "00010": "heard 00010"})      # the 3 s tail is too short
        self.assertEqual(len(self.calls()), 1)


class Scores(unittest.TestCase):
    def test_long_rests_count_every_bar(self):
        abc = "X:1\nM:4/4\nL:1/16\nQ:1/4=120\n% intro\nV: Vocal\nZ4|\n% verse\nV: Vocal\nc16|c16|\n"
        verse = [s for s in S.score_sections(abc) if s["name"] == "verse"][0]
        self.assertAlmostEqual(verse["t"], 8 - S.LEAD / S.FPS, places=1)      # four bars of 4/4 at 120 BPM
        self.assertAlmostEqual(S.score_length(abc), 12 - S.LEAD / S.FPS)

    # 6 s of rests up to the first chord, then one sung note a second
    SUNG = ("X:1\nM:4/4\nL:1/16\nQ:1/4=120\nK:C\n% intro\nV: Vocal\nZ2|z16|\n% verse\nV: Vocal\n"
            + "".join('"C"c4-c4z8|"C"c4z12|' for _ in range(16)) + "\n")

    def test_the_audio_starts_at_the_first_chord(self):
        self.assertEqual(S.score_lead(self.SUNG), 6.0)
        self.assertEqual(S.score_lead(self.SUNG.replace('"C"', '', 1)), 8.0)
        self.assertEqual(S.score_lead('M:4/4\nL:1/16\nQ:1/4=120\nV: Vocal\nz8z4"Ab"z4|'), 1.5)
        self.assertEqual(S.score_lead("M:4/4\nV: Vocal\nc16|"), S.LEAD / S.FPS)

    def test_a_tied_note_is_one_word(self):
        self.assertEqual(S.vocal_onsets(self.SUNG)[:3], [6.0, 8.0, 10.0])

    def test_the_words_of_a_take_correct_the_lead(self):
        words = [{"word": "w%d" % i, "t0": t - 5.2, "t1": t - 4.9} for i, t in enumerate(S.vocal_onsets(self.SUNG))]
        self.assertAlmostEqual(S.fit_lead(self.SUNG, words)["lead"], 5.2, delta=0.12)
        self.assertIsNone(S.fit_lead(self.SUNG, words[:10]))
        drift = [dict(w, t0=w["t0"] + (0.8 if i >= 16 else 0)) for i, w in enumerate(words)]
        self.assertIsNone(S.fit_lead(self.SUNG, drift))
        self.assertEqual(S.song_lead({"lead": 5.2}, self.SUNG), 5.2)
        self.assertEqual(S.song_lead({}, self.SUNG), 6.0)
        self.assertEqual(S.score_sections(self.SUNG, {"lead": 5.0}), [{"t": 0.0, "name": "intro"}, {"t": 1.0, "name": "verse"}])
        self.assertEqual(S.score_sections(self.SUNG, {"lead": 1.0}, end=5), [{"t": 0.0, "name": "intro"}])      # cut before the verse


class WordTimes(Case):
    def align(self, seconds, text, heard=None):
        wav = os.path.join(self.tmp, "vocals.wav")
        audiolab._run(["-y", "-f", "lavfi", "-i", "anullsrc=r=8000:cl=mono", "-t", str(seconds), wav])
        aligner = os.path.join(self.tmp, "aligner.gguf")
        open(aligner, "w").close()
        asked = []

        def engine(job, args, label, log_path, **k):
            asked.append(args[args.index("--text") + 1])
            S.write_json(args[args.index("--words-out") + 1], [{"word": w, "start_sample": 8000 * (i + 1), "end_sample": 8000 * (i + 1) + 80}
                                                               for i, w in enumerate(asked[-1].split())])
        job = S.Job("check", {})
        self.addCleanup(job.cleanup)
        with mock.patch.dict(S.TOOLS, aligner=aligner), mock.patch.object(S, "run_cli", engine), \
                mock.patch.object(S, "run_batch", lambda *a: heard):
            return asked, S.align_words(job, wav, text, os.path.join(self.tmp, "check.log"), "hi")

    def test_hindi_is_aligned_in_latin_letters(self):
        asked, words = self.align(8, "नए सपने बुनें हम")
        self.assertEqual(asked, ["naye sapne bunein ham"])
        self.assertEqual([(w["word"], w["t0"]) for w in words], [("naye", 1.0), ("sapne", 2.0), ("bunein", 3.0), ("ham", 4.0)])

    def test_a_long_song_is_aligned_in_parts(self):
        asked, words = self.align(130, "नए सपने बुनें हम", {"00000": "नए सपने", "00100": "बुनें"})
        self.assertEqual(asked, ["naye sapne", "bunein"])
        self.assertEqual([w["t0"] for w in words], [1.0, 2.0, 101.0])

    def test_other_scripts_are_left_untimed(self):
        self.assertEqual(self.align(8, "நான் உன்னை காதலிக்கிறேன்"), ([], []))


class Drift(unittest.TestCase):
    def test_a_long_song_played_slower_than_written(self):
        """The score says 120 BPM, the take plays 0.5% slower: 0.9 s over three minutes."""
        beats = [0, 3, 4, 7, 9, 10, 14, 17, 18, 21, 24, 26, 29, 31]          # uneven, so only the right shift fits
        bars = "".join("".join("c4" if b in beats else "z4" for b in range(k, k + 4)) + "|" for k in range(0, 32, 4))
        abc = 'M:4/4\nL:1/16\nQ:1/4=120\n% intro\nV: Vocal\nz12"C"z4|\n% verse\nV: Vocal\n' + bars * 11 + "\n% outro\nV: Vocal\nz16|\n"
        words = [{"word": "w%d" % i, "t0": (t - 1.5) * 1.005, "t1": 0} for i, t in enumerate(S.vocal_onsets(abc))]
        fit = S.fit_lead(abc, words)
        clock = S.score_clock(fit, abc)
        for score_s in (5, 90, 175):
            self.assertAlmostEqual(clock(score_s), (score_s - 1.5) * 1.005, delta=0.15)
        self.assertAlmostEqual(S.score_sections(abc, fit)[-1]["t"], (178 - 1.5) * 1.005, delta=0.15)


class Languages(unittest.TestCase):
    def test_each_engine_gets_its_own_code(self):
        flash = lambda n: S.language_code(n, S.FLASH_CODES)
        self.assertEqual([flash(n) for n in ("Punjabi", "pa", "norwegian", "Mandarin", "sanskrit", "", None)],
                         ["pa", "pa", "nb", "zh", "", "", ""])
        self.assertEqual([S.language_code(n, S.ACE_CODES) for n in ("sanskrit", "nb", "marathi")], ["sa", "no", ""])

    def test_the_transcriber_understands_stored_codes(self):
        self.assertEqual([S.asr_language(n) for n in ("pa", "ur", "es", "English", "zu", "")], ["hi", "hi", "es", "en", "", ""])

    def test_analysis_reuses_a_check_that_understood_the_song(self):
        words = [{"word": "a", "t0": 1, "t1": 2}, {"word": "b", "t0": 9.9, "t1": 11}, {"word": "c", "t0": 12, "t1": 13}]
        self.assertEqual([c["text"] for c in S.heard_chunks({"qc": {"lyric_match": 80}}, words, 25.0)], ["a b", "c", ""])
        self.assertIsNone(S.heard_chunks({"qc": {"lyric_match": 40}}, words, 25.0))
        self.assertIsNone(S.heard_chunks({}, words, 25.0))


class Meters(unittest.TestCase):
    def tone(self, af):
        path = os.path.join(tempfile.mkdtemp(), "t.wav")
        self.addCleanup(shutil.rmtree, os.path.dirname(path), True)
        audiolab._run(["-y", "-f", "lavfi", "-i", "sine=440:r=48000", "-t", "2", "-af", af, "-c:a", "pcm_s16le", path])
        return path

    def test_clipping_is_reported(self):
        self.assertGreater(audiolab.analyze(self.tone("volume=30dB"), full=False)["clipped"], 0)
        self.assertEqual(audiolab.analyze(self.tone("volume=6dB"), full=False)["clipped"], 0)

    def test_a_silent_source_is_not_mastered(self):
        src = self.tone("volume=0")
        with self.assertRaisesRegex(RuntimeError, "silent"):
            audiolab.master(src, src + ".out.wav")


class Http(Case):
    def setUp(self):
        super().setUp()
        self.srv = S.Server(("127.0.0.1", 0), S.Handler)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)
        p = mock.patch.object(S.Handler, "log_message", lambda *a: None)
        p.start()
        self.addCleanup(p.stop)
        d = os.path.join(S.SONGS, "s1")
        os.makedirs(d)
        S.write_json(os.path.join(d, "meta.json"), {"id": "s1", "title": "one", "created": 1})
        with open(os.path.join(d, "song.wav"), "wb") as f:
            f.write(bytes(range(100)))

    def ask(self, method, path, body=None, **headers):
        c = http.client.HTTPConnection("127.0.0.1", self.srv.server_address[1], timeout=10)
        try:
            c.request(method, path, body, {k.replace("_", "-"): v for k, v in headers.items()})
            r = c.getresponse()
            return r.status, r.read(), r
        finally:
            c.close()

    def test_other_websites_cannot_use_the_server(self):
        self.assertEqual(self.ask("POST", "/api/generate", '{"kind":"song"}', Origin="https://evil.example")[0], 403)
        self.assertEqual(self.ask("GET", "/api/songs", Host="evil.example")[0], 403)
        self.assertEqual(self.ask("GET", "/api/songs", Host="[bad")[0], 403)
        self.assertEqual(self.ask("GET", "/api/songs", Origin="http://127.0.0.1:7870")[0], 200)
        self.assertEqual(S.JOBS, {})

    def test_bad_requests_get_an_answer(self):
        self.assertEqual(self.ask("POST", "/api/generate", "{nope")[0], 400)
        self.assertEqual(self.ask("POST", "/api/generate", "[1]")[0], 400)
        self.assertEqual(self.ask("POST", "/api/generate", "", Content_Length=str(S.MAX_JSON + 1))[0], 413)
        self.assertEqual(self.ask("GET", "/files/songs/../../rates.json")[0], 404)

    def test_ranges_and_etag(self):
        f = "/files/songs/s1/song.wav"
        status, body, r = self.ask("GET", f)
        self.assertEqual((status, len(body)), (200, 100))
        self.assertEqual(self.ask("GET", f, If_None_Match=r.getheader("ETag"))[0], 304)
        self.assertEqual(self.ask("GET", f, Range="bytes=10-19")[:2], (206, bytes(range(10, 20))))
        self.assertEqual(self.ask("GET", f, Range="bytes=-5")[:2], (206, bytes(range(95, 100))))
        self.assertEqual(self.ask("GET", f, Range="bytes=500-")[0], 416)

    def test_a_file_named_in_another_script_downloads(self):
        name = "\u0926\u093f\u092f\u093e.wav"
        shutil.copy(os.path.join(S.SONGS, "s1", "song.wav"), os.path.join(S.SONGS, "s1", name))
        status, body, r = self.ask("GET", "/files/songs/s1/%s?download=1" % quote(name))
        self.assertEqual((status, len(body)), (200, 100))
        self.assertIn("filename*=UTF-8''one-" + quote(name), r.getheader("Content-Disposition"))
        self.assertEqual(S.file_title(" \u0926\u093f\u092f\u093e / caf\u00e9: #1 "), "\u0926\u093f\u092f\u093e-caf\u00e9-1")
        self.assertEqual(S.file_title("../.."), "song")
        self.assertEqual(self.ask("GET", "/files/songs/s1/.hidden")[0], 404)

    def test_upload(self):
        status, body, _ = self.ask("POST", "/api/upload", b"x" * 3000000, X_Filename="../../My song.wav")
        name = json.loads(body)["upload"]
        self.assertEqual(status, 200)
        self.assertEqual(os.listdir(S.UPLOADS), [name])
        self.assertEqual(os.path.getsize(os.path.join(S.UPLOADS, name)), 3000000)

    def test_song_in_use_is_not_deleted(self):
        job = S.Job("master", {"song": "s1"})
        job.status = "running"
        S.JOBS[job.id] = job
        self.assertEqual(self.ask("DELETE", "/api/songs/s1")[0], 409)
        job.status = "done"
        mixer, cache = os.path.join(self.tmp, "mixpro", "s1"), os.path.join(self.tmp, "lab-edit", "cache", "s1.json")
        os.makedirs(mixer)
        os.makedirs(os.path.dirname(cache))
        open(cache, "w").close()
        self.assertEqual(self.ask("DELETE", "/api/songs/s1")[0], 200)
        self.assertEqual((os.listdir(S.SONGS), os.path.exists(mixer), os.path.exists(cache)), ([], False, False))

    def test_missing_engine_is_named(self):
        with mock.patch.object(S, "CLI", None):
            status, body, _ = self.ask("POST", "/api/generate", '{"kind":"flash","style":"pop"}')
        self.assertEqual(status, 503)
        self.assertIn("install_engine.sh", json.loads(body)["error"])

    def test_library_sees_changes(self):
        self.ask("GET", "/api/songs")
        S.update_meta("s1", {"title": "two"})
        self.assertEqual(json.loads(self.ask("GET", "/api/songs")[1])["songs"][0]["title"], "two")


if __name__ == "__main__":
    unittest.main()
