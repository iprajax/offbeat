"""Share (lab/share.py): lyric timing, best-window finder, karaoke data and scoring on a synthetic song.
No model runs. The video render test needs uv + Pillow and takes ~10 s: run it with LAB_SLOW=1.
Run: python3 -m unittest tests.test_lab_share -v"""
import json, math, os, shutil, struct, subprocess, sys, tempfile, threading, time, unittest, wave
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import songstudio as S  # noqa: E402

if "share" not in S.LAB:
    S.load_lab()
SH = S.LAB["share"]

LYRICS = "[Intro]\n\n[Verse]\nwalking through the amber light\nhold my hand\n\n[Chorus]\nballe balle chann di raat\nballe balle chann di raat\n\n[Outro]\n"
# 120 BPM, 4/4 -> 2 s bars. Audio sections (already shifted by the 1.4 s lead).
SECTIONS = [{"t": 0.0, "name": "intro"}, {"t": 6.6, "name": "verse"}, {"t": 14.6, "name": "chorus"}, {"t": 22.6, "name": "outro"}]
ABC = "X:1\nM:4/4\nL:1/16\nQ:1/4=120\nK:C\n"
DUR = 28.0


def W(text, t0, step=0.5):
    return [{"word": w, "t0": round(t0 + i * step, 2), "t1": round(t0 + i * step + 0.4, 2)} for i, w in enumerate(text.split())]


def write_song(d):
    """Quiet intro, louder verse, loudest chorus (a 220 Hz tone in amplitude steps)."""
    sr = 16000
    with wave.open(os.path.join(d, "song.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        frames = bytearray()
        for i in range(int(DUR * sr)):
            t = i / float(sr)
            amp = 0.03 if t < 6.6 else (0.2 if t < 14.6 else (0.6 if t < 22.6 else 0.05))
            frames += struct.pack("<h", int(32767 * amp * math.sin(2 * math.pi * 220 * t)))
        w.writeframes(bytes(frames))


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.songs, cls.tmp = S.SONGS, tempfile.mkdtemp(prefix="share-songs-")
        S.SONGS = cls.tmp
        cls.sid = "20990101-000000-shar"
        d = os.path.join(cls.tmp, cls.sid)
        os.makedirs(d)
        write_song(d)
        with open(os.path.join(d, "score.abc"), "w") as f:
            f.write(ABC)
        words = W("walking through the amber light", 7.0) + W("hold my hand", 10.6) + \
            W("balle balle chann di raat", 15.0) + W("balle balle chann di raat", 18.8)
        S.write_json(os.path.join(d, "words.json"), words)
        S.write_json(os.path.join(d, "meta.json"), {"id": cls.sid, "title": "Test Song (YuE2)", "lyrics": LYRICS,
                                                    "sections": SECTIONS, "duration": DUR, "key": "C major", "bpm": 120})
        cls.d = d

    @classmethod
    def tearDownClass(cls):
        S.SONGS = cls.songs
        shutil.rmtree(cls.tmp, ignore_errors=True)


class Helpers(unittest.TestCase):
    def test_slug_and_params(self):
        self.assertEqual(SH.slug("Mitti Di Khushboo"), "mitti-di-khushboo")
        self.assertRegex(SH.slug("मिट्टी"), r"^[a-z]+$")
        self.assertEqual(SH.slug("!!!"), "song")
        self.assertEqual(SH.parse_size("vertical"), "9:16")
        self.assertEqual(SH.parse_size("16x9"), "16:9")
        with self.assertRaises(ValueError):
            SH.parse_size("4:3")
        with self.assertRaises(ValueError):
            SH.parse_style("neon")

    def test_score_tempo(self):
        self.assertEqual(SH.score_tempo("M:4/4\nQ:1/4=96\n")[0], 2.5)
        self.assertAlmostEqual(SH.score_tempo("M:3/4\nQ:1/4=120\n")[0], 1.5)
        self.assertIsNone(SH.score_tempo("K:C\n"))

    def test_spread_and_map_words(self):
        sp = SH.spread_words("one two three", 10.0, 13.0)
        self.assertEqual([w["w"] for w in sp], ["one", "two", "three"])
        self.assertTrue(all(a["t0"] < b["t0"] for a, b in zip(sp, sp[1:])))
        heard = W("balle balle chann di raat", 20.0, 0.6)
        m = SH.map_words("balle balle chann di raat", heard, 19.8, 23.0)
        self.assertEqual([round(w["t0"], 1) for w in m], [20.0, 20.6, 21.2, 21.8, 22.4])
        self.assertTrue(all(w["src"] == "heard" for w in m))
        # Devanagari spelling of the same sounds still matches
        heard = [{"word": "बल्ले", "t0": 5.0, "t1": 5.4}, {"word": "बल्ले", "t0": 5.6, "t1": 6.0}, {"word": "चन्न", "t0": 6.2, "t1": 6.6}]
        m = SH.map_words("balle balle chann", heard, 4.8, 7.0)
        self.assertAlmostEqual(m[2]["t0"], 6.2, places=1)

    def test_aligned_blocks_map_one_word_each(self):
        wl = [{"text": "a b", "block": 1, "k": 0, "tag": "Verse"}, {"text": "c", "block": 1, "k": 1, "tag": "Verse"}]
        al = {"blocks": {"1": [{"t0": 1.0, "t1": 1.2}, {"t0": 1.3, "t1": 1.5}, {"t0": 2.0, "t1": 2.4}]}}
        lines = SH.aligned_from(al, wl, 10.0)
        self.assertEqual(lines[0]["t0"], 1.0)
        self.assertEqual(lines[1]["words"][0]["t0"], 2.0)
        al["blocks"]["1"] = al["blocks"]["1"][:2]          # count mismatch -> not used
        self.assertIsNone(SH.aligned_from(al, wl, 10.0)[0]["t0"])

    def test_notes_from_f0(self):
        midi = [0] * 10 + [60.1] * 25 + [62.0] * 25 + [0] * 5 + [62.0] * 2 + [0] * 10
        notes = SH.notes_from_f0(midi)
        self.assertEqual([n["midi"] for n in notes], [60, 62])
        self.assertAlmostEqual(notes[0]["t0"], 0.2, places=2)
        self.assertEqual(notes[0]["cents"], 10)

    def test_language_for_aligner(self):
        self.assertEqual(SH.align_language("mitti meri maa"), "en")


class Timing(Base):
    def test_lines_are_timed_from_heard_words(self):
        r = SH.lyrics_timed(self.sid)
        self.assertEqual(r["source"], "heard")
        lines = r["lines"]
        self.assertEqual(len(lines), 4)
        self.assertAlmostEqual(lines[0]["t0"], 7.0, delta=0.3)
        self.assertAlmostEqual(lines[2]["t0"], 15.0, delta=0.3)
        self.assertAlmostEqual(lines[3]["t0"], 18.8, delta=0.3)
        for ln in lines:
            self.assertGreater(ln["t1"], ln["t0"])
            self.assertEqual(len(ln["words"]), len(ln["text"].split()))
            self.assertTrue(all(a["t0"] <= b["t0"] for a, b in zip(ln["words"], ln["words"][1:])))
        self.assertTrue(os.path.exists(os.path.join(self.d, "share", "lyrics_timed.json")))

    def test_alignment_wins_over_heard_words(self):
        al = {"lyrics_hash": SH.lyric_hash(S.read_json(os.path.join(self.d, "meta.json"))),
              "blocks": {"1": W("walking through the amber light", 7.2) + W("hold my hand", 10.9),
                         "2": W("balle balle chann di raat", 15.1) + W("balle balle chann di raat", 19.0)}}
        os.makedirs(os.path.join(self.d, "share"), exist_ok=True)
        S.write_json(os.path.join(self.d, "share", "align.json"), al)
        try:
            r = SH.lyrics_timed(self.sid)
            self.assertEqual(r["source"], "aligned")
            self.assertAlmostEqual(r["lines"][0]["t0"], 7.2, places=2)
            self.assertAlmostEqual(r["lines"][3]["words"][4]["t0"], 21.0, places=2)
        finally:
            os.remove(os.path.join(self.d, "share", "align.json"))

    def test_bar_grid_follows_the_sections(self):
        meta = S.read_json(os.path.join(self.d, "meta.json"))
        secs = SH.sections_of(self.d, meta, DUR)
        grid, bar, src = SH.bar_grid(self.d, meta, DUR, secs)
        self.assertEqual((bar, src), (2.0, "score"))
        self.assertIn(6.6, grid)
        self.assertIn(14.6, grid)
        self.assertAlmostEqual(grid[0], 0.6, places=3)


    def test_a_song_without_lyrics_has_no_lines_and_is_not_an_error(self):
        sid = "20990101-000002-shar"
        d = os.path.join(self.tmp, sid)
        os.makedirs(d)
        shutil.copy(os.path.join(self.d, "song.wav"), d)
        S.write_json(os.path.join(d, "meta.json"), {"id": sid, "title": "x", "lyrics": "[Intro]\n[Outro]", "sections": SECTIONS})
        r, code = S.lab_call("GET", "share", "lyrics-timed", {"song": sid})
        self.assertEqual((code, r.get("lines"), r.get("source")), (200, [], "none"))
        self.assertEqual(SH.build_karaoke(sid, d, S.read_json(os.path.join(d, "meta.json")), [220.0] * 100)["lines"], [])


class ScoreTiming(unittest.TestCase):
    ABC = ("X:1\nM:4/4\nL:1/16\nQ:1/4=120\nK:F#m\n% intro\nV: Vocal\nz16|\n% verse\nV: Vocal\n"
           "F4G4A4c4|z16|F4F4G4G4|z8z4c4|\n% chorus\nV: Vocal\nc4c4B4A4|z16|c4c4B4A4|z16|\n")

    def test_key_signature_and_lead(self):
        sv = SH.score_vocal(self.ABC)
        self.assertEqual([n for n, _ in sv["sections"]], ["intro", "verse", "chorus"])
        self.assertAlmostEqual(sv["sections"][1][1], 2.0 - 1.4, places=3)      # bar 2 minus the 1.4 s lead
        self.assertEqual(sv["notes"][0][2], 66)                                 # F under K:F#m is F#4
        self.assertEqual(SH.key_accidentals("Bb"), {"b": -1, "e": -1})

    def test_lines_follow_rests_and_pickups(self):
        wl = [{"text": "one two", "block": 1, "k": 0, "tag": "Verse"}, {"text": "three four", "block": 1, "k": 1, "tag": "Verse"},
              {"text": "la la la la", "block": 2, "k": 0, "tag": "Chorus"}]
        lines, fit = SH.score_lines(wl, self.ABC, [])
        self.assertIsNone(fit)
        self.assertAlmostEqual(lines[0]["t0"], 0.6, places=2)                   # first verse note
        self.assertAlmostEqual(lines[1]["t0"], 4.6, places=2)                   # after the bar of rest
        self.assertAlmostEqual(lines[2]["t0"], 8.1, places=2)                   # the verse's last note is a pickup
        self.assertEqual(len(lines[2]["words"]), 4)

    def test_split_prefers_rests(self):
        notes = [(0.0, 0.25, 60), (0.25, 0.25, 60), (0.5, 0.25, 60), (2.0, 0.25, 60), (2.25, 0.25, 60), (2.5, 0.25, 60)]
        self.assertEqual(SH.split_notes(notes, [3, 3], [], 0.5), [0, 3, 6])
        self.assertEqual(SH.split_notes(notes, [2, 4], [], 0.5), [0, 3, 6])     # the rest beats the syllable share


class Window(Base):
    def test_best_window_lands_on_the_chorus(self):
        w = SH.best_window(self.sid, 8)
        self.assertTrue(12.5 <= w["start"] <= 14.7, w)
        self.assertAlmostEqual(w["end"] - w["start"], 8.0, places=2)
        self.assertGreater(w["parts"]["chorus"], 0.7)
        self.assertTrue(any("chorus" in x for x in w["why"]))
        grid = SH.bar_grid(self.d, S.read_json(os.path.join(self.d, "meta.json")), DUR,
                           SH.sections_of(self.d, S.read_json(os.path.join(self.d, "meta.json")), DUR))[0]
        self.assertIn(w["start"], grid)

    def test_given_start_snaps_to_a_bar(self):
        w = SH.best_window(self.sid, 8, "6.9")
        self.assertEqual(w["start"], 6.6)
        self.assertTrue(w["why"][0].startswith("start chosen by you"))

    def test_longer_than_song_is_the_whole_song(self):
        w = SH.best_window(self.sid, 60)
        self.assertEqual(w["start"], 0.0)

    def test_the_audio_is_read_once_until_it_changes(self):
        SH.best_window(self.sid, 8)
        with mock.patch.object(SH.subprocess, "run", side_effect=AssertionError("decoded again")), \
                mock.patch.object(S.audiolab, "duration", return_value=DUR):
            SH.best_window(self.sid, 10)
        wav = os.path.join(self.tmp, "env.wav")
        shutil.copy(os.path.join(self.d, "song.wav"), wav)
        a = SH.envelope(wav)
        subprocess.run([S.audiolab.FFMPEG, "-v", "error", "-y", "-i", os.path.join(self.d, "song.wav"), "-af", "volume=-20dB", wav], check=True)
        self.assertAlmostEqual(max(SH.envelope(wav)), max(a) - 20, delta=0.5)

    def test_get_endpoint(self):
        r = S.lab_call("GET", "share", "best-window", {"song": self.sid, "seconds": "8"})
        self.assertEqual(r[1], 200)


class Karaoke(Base):
    def test_build_get_and_score(self):
        hz = [0.0] * int(DUR / SH.HOP)
        for i in range(int(15.0 / SH.HOP), int(17.0 / SH.HOP)):
            hz[i] = 261.63
        for i in range(int(17.0 / SH.HOP), int(17.4 / SH.HOP)):
            hz[i] = 293.66
        for i in range(int(2.0 / SH.HOP), int(3.0 / SH.HOP)):     # pitch in the intro (no line): masked out
            hz[i] = 440.0
        meta = S.read_json(os.path.join(self.d, "meta.json"))
        k = SH.build_karaoke(self.sid, self.d, meta, hz)
        self.assertEqual([n["midi"] for n in k["notes"]], [60, 62])
        self.assertEqual(k["pitch"]["midi"][int(2.5 / SH.HOP)], 0)
        self.assertEqual(k["notes"][0]["line"], 2)
        S.write_json(os.path.join(self.d, "karaoke.json"), k)
        os.makedirs(os.path.join(self.d, "stems"), exist_ok=True)
        for n in ("vocals", "instrumental"):
            shutil.copy(os.path.join(self.d, "song.wav"), os.path.join(self.d, "stems", n + ".wav"))
        g = SH.get_karaoke({"song": self.sid})
        self.assertTrue(g["ready"], g["missing"])
        self.assertTrue(g["audio"]["instrumental"].endswith("/stems/instrumental.wav"))
        self.assertEqual(len(g["lines"]), 4)
        self.assertEqual(g["pitch"]["hop"], 0.02)
        r = SH.post_karaoke_score({"song": self.sid, "lines": [{"i": 2, "accuracy": 80}, {"i": 3, "accuracy": 40}],
                                   "name": "me", "offset_ms": 120})
        self.assertTrue(r["ok"])
        self.assertTrue(40 <= r["session"]["score"] <= 80)
        self.assertEqual(r["session"]["name"], "me")
        r2 = SH.post_karaoke_score({"song": self.sid, "lines": [{"i": 2, "accuracy": 100}]})
        self.assertEqual(r2["rank"], 1)
        self.assertEqual(SH.get_karaoke({"song": self.sid})["history"]["sessions"], 2)
        with self.assertRaises(ValueError):
            SH.post_karaoke_score({"song": self.sid, "lines": [{"i": 0, "accuracy": 140}]})
        with self.assertRaises(ValueError):
            SH.post_karaoke_score({"song": self.sid, "lines": []})

    def test_scores_sent_at_the_same_time_are_all_kept(self):
        hp = os.path.join(self.d, "share", "karaoke_scores.json")
        if os.path.exists(hp):
            os.remove(hp)
        body = {"song": self.sid, "lines": [{"i": 2, "accuracy": 50}]}
        ts = [threading.Thread(target=lambda: [SH.post_karaoke_score(body) for _ in range(20)]) for _ in range(6)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        try:
            self.assertEqual(len(S.read_json(hp)), 120)
        finally:
            os.remove(hp)

    def test_not_ready_without_prep(self):
        sid = "20990101-000001-shar"
        d = os.path.join(self.tmp, sid)
        os.makedirs(d)
        shutil.copy(os.path.join(self.d, "song.wav"), d)
        S.write_json(os.path.join(d, "meta.json"), {"id": sid, "title": "x", "lyrics": LYRICS, "sections": SECTIONS})
        g = SH.get_karaoke({"song": sid})
        self.assertFalse(g["ready"])
        self.assertEqual(g["prep_job"], "karaoke-prep")
        self.assertIn("pitch", g["missing"])
        self.assertEqual(len(g["lines"]), 4)


class Files(Base):
    def test_clips_list_and_delete(self):
        sd = os.path.join(self.d, "share")
        os.makedirs(sd, exist_ok=True)
        for ext in (".mp4", ".png"):
            open(os.path.join(sd, "x_short_15s_9x16" + ext), "wb").close()
        S.write_json(os.path.join(sd, "x_short_15s_9x16.json"), {"kind": "short-clip", "created": 1})
        c = SH.get_clips({"song": self.sid})["clips"]
        self.assertEqual(c[0]["url"], "/files/x/share/%s/share/x_short_15s_9x16.mp4" % self.sid)
        self.assertEqual(c[0]["kind"], "short-clip")
        SH.post_clip_delete({"song": self.sid, "name": "x_short_15s_9x16"})
        self.assertEqual(SH.get_clips({"song": self.sid})["clips"], [])
        with self.assertRaises(ValueError):
            SH.post_clip_delete({"song": self.sid, "name": "../meta"})

    def test_files_area_is_the_songs_folder(self):
        self.assertIn("share", S.LAB_FILES)

    def test_caps(self):
        c = SH.CAPS()
        self.assertIn("installed", c)
        self.assertEqual(c["sizes"], ["16:9", "9:16", "1:1"])


class CoverArt(Base):
    def test_a_new_title_gets_a_new_cover(self):
        drawn = []
        rel = SH.release()

        def raster(svg, png):
            with open(svg, encoding="utf-8") as f:
                drawn.append(f.read())
            open(png, "wb").close()
        meta = S.read_json(os.path.join(self.d, "meta.json"))
        own = os.path.join(self.d, "cover.png")
        with mock.patch.object(rel, "rasterise", raster), mock.patch.object(rel, "song_path", lambda sid: [(i / 9.0, 0.1, 0.1) for i in range(10)]):
            for title in ("First Name", "First Name", "Second Name"):
                SH.cover_png(self.sid, self.d, meta, title, "")
            self.assertEqual(len(drawn), 2)
            self.assertIn("Second Name", drawn[1])
            open(own, "wb").close()
            try:
                self.assertEqual(SH.cover_png(self.sid, self.d, meta, "Second Name", ""), own)          # a picture of unknown origin is used
                meta["cover"] = {"title": "First Name", "artist": ""}
                self.assertEqual(SH.cover_png(self.sid, self.d, meta, "First Name", ""), own)
                self.assertNotEqual(SH.cover_png(self.sid, self.d, meta, "Second Name", ""), own)       # it shows the old title
            finally:
                os.remove(own)


class Tool(unittest.TestCase):
    def test_cached_picture_packages_need_no_network(self):
        with mock.patch.object(SH, "uv_bin", lambda: "/bin/echo"):          # says yes to everything, so also "cached"
            self.assertIn("--offline", SH.tool_cmd("fonts"))
        with mock.patch.object(SH, "uv_bin", lambda: "/usr/bin/false"):
            self.assertNotIn("--offline", SH.tool_cmd("fonts"))

    @unittest.skipUnless(SH.uv_bin(), "needs uv")
    def test_a_long_title_and_a_line_without_spaces_fit_the_frame(self):
        code = """import share_render as R
line = "夜の海に消えた君の声をまだ探している僕はここで朝が来るのを待っているだけなのに" * 2
spec = {"size": [1080, 1920], "fps": 30, "start": 0, "end": 9, "layout": "9:16", "style": "cover", "artist": "A", "title_card": [0, 3],
        "title": "Midnight Rain On The Window Of My Grandmother's Old House " * 3,
        "lines": [{"t0": 4, "t1": 8, "text": line, "words": [{"w": line, "t0": 4, "t1": 8}]}]}
ov = R.Overlay(spec)
def edge(im):
    return max(im.crop(b).getchannel("A").getextrema()[1] for b in ((0, 0, 20, 1920), (1060, 0, 1080, 1920)))
print([edge(ov.frame(t)) for t in (1.5, 4.2, 6, 7.9)])
"""
        cmd = SH.tool_cmd()[:-1] + ["-c", code]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=300, env=dict(SH.tool_env(), PYTHONPATH=os.path.dirname(SH.TOOL), PYTHONDONTWRITEBYTECODE="1"))
        self.assertEqual(r.stdout.strip(), "[0, 0, 0, 0]", r.stderr[-800:])


# stands in for tools/share_render.py: a 1-colour background and endless slow frames
FAKE_TOOL = """
import os, subprocess, sys, time
open(sys.argv[1], "a").write("%d\\n" % os.getpid())
if sys.argv[2] == "background":
    subprocess.run([sys.argv[5], "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0x202020:s=1200x1200", "-frames:v", "1", sys.argv[4]])
elif sys.argv[2] == "frames":
    for i in range(100000):
        try:
            sys.stdout.buffer.write(bytes(1080 * 1080 * 4)); sys.stdout.flush()
        except BrokenPipeError:
            os._exit(0)
        if i % 300 == 0:
            sys.stderr.write("frame %d/100000\\n" % i); sys.stderr.flush()
        time.sleep(0.05)
else:
    time.sleep(60)
"""


class Processes(Base):
    def setUp(self):
        self.pids = os.path.join(self.tmp, "pids")
        if os.path.exists(self.pids):
            os.remove(self.pids)
        p = mock.patch.object(SH, "tool_cmd", lambda *a: [sys.executable, "-c", FAKE_TOOL, self.pids] + [str(x) for x in a] + [S.audiolab.FFMPEG])
        p.start()
        self.addCleanup(p.stop)

    def alive(self):
        time.sleep(0.5)
        with open(self.pids) as f:
            out = []
            for pid in f.read().split():
                try:
                    os.kill(int(pid), 0)
                    out.append(int(pid))
                except ProcessLookupError:
                    pass
        return out

    def test_cancelling_a_render_is_a_cancel_and_leaves_nothing_running(self):
        job = S.Job("lyric-video", {})
        seen = []

        def stop():
            while not (job.proc and "rendering" in job.detail):
                time.sleep(0.05)
            time.sleep(1)
            seen.append(job.proc)
            job.cancel = True
            S.stop_process(job.proc)
        t = threading.Thread(target=stop, daemon=True)
        t.start()
        with self.assertRaises(S.Cancelled):
            SH.render(job, self.sid, "1:1", 0.0, 20.0, "minimal", "lyric-video", "x")
        t.join()
        self.assertIsNotNone(seen[0].returncode)
        self.assertEqual(self.alive(), [])

    def test_a_tool_that_hangs_is_stopped(self):
        with self.assertRaisesRegex(RuntimeError, "did not finish"):
            SH.run_tool(None, "hang", timeout=1)
        self.assertEqual(self.alive(), [])


@unittest.skipUnless(os.environ.get("LAB_SLOW") == "1" and SH.uv_bin(), "set LAB_SLOW=1 to render a video (needs uv)")
class Render(Base):
    def test_square_clip_renders_and_validates(self):
        job = S.Job("lyric-video", {"song": self.sid, "size": "1:1", "start": "14", "end": "20", "align": "never"})
        SH.job_lyric_video(job)
        c = job.result["clip"]
        self.assertTrue(c["ok"], c["checks"])
        self.assertEqual((c["probe"]["video"]["width"], c["probe"]["video"]["height"]), (1080, 1080))
        self.assertEqual(c["leaks"], [])
        self.assertNotIn("yue", c["file"].lower())
        self.assertEqual(c["title"], "Test Song")
        self.assertTrue(os.path.exists(os.path.join(self.d, "share", c["file"])))

    def test_the_poster_comes_from_inside_the_clip(self):
        job = S.Job("lyric-video", {"song": self.sid, "size": "1:1", "start": "2", "end": "6.5"})    # the first line starts at 7.0
        SH.job_lyric_video(job)
        self.assertTrue(os.path.exists(os.path.join(self.d, "share", job.result["clip"]["name"] + ".png")))


if __name__ == "__main__":
    unittest.main()
