"""Tests for lab/kits.py (stdlib unittest + ffmpeg; no model runs unless LAB_SLOW=1).
Run: python3 -m unittest tests.test_lab_kits -v"""
import array, contextlib, io, json, math, os, random, runpy, shutil, subprocess, sys, tempfile, threading, unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import audiolab  # noqa: E402
from lab import kits  # noqa: E402

SR = kits.SR
SAANJH = os.path.join(ROOT, "outputs", "analysis", "saanjh", "analysis.json")
GRIDS = {"kick": [1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0],
         "snare/clap": [0, 0, 0, 0, 1, 0, 0, 0.5, 0, 0, 0.5, 0, 1, 0, 0, 0],
         "hats/shaker": [1, 0.5, 1, 0.5] * 4,
         "bass": [1, 0, 0, 1, 0, 0, 1, 0, 0, 0, 1, 0, 0, 1, 0, 0]}
ABC = """X:1
M:4/4
L:1/16
Q:1/4=120
V: Vocal clef=treble name="Vocal Melody" snm="Vocal"
K:Am
% intro
V: Vocal
"Am"z16|"F"z16|
% verse
V: Vocal
"Am"A4A4A4A4|"F"A4A4A4A4|
% chorus
V: Vocal
"C"c4c4c4c4|"G"B4B4B4B4|"C"c4c4c4c4|"G"B4B4B4B4|
"""


def template(**kw):
    t = {"id": "t", "name": "test groove", "kind": "song", "bpm": 120, "swing": 0.5, "steps": 16, "meter": "4/4",
         "grids": {k: [float(v) for v in g] for k, g in GRIDS.items()}, "stem_levels": {},
         "thresholds": {"kick": 0.6, "snare/clap": 0.3, "hats/shaker": 0.3, "bass": 0.45, "perc": 0.3}}
    t.update(kw)
    return t


def burst(at, n, hz=180.0, tau=0.04, amp=0.8, total=None):
    """a decaying sine 'drum' starting at sample `at` in a buffer of `total` samples"""
    x = kits._zeros(total or at + n)
    for i in range(n):
        x[at + i] = amp * math.sin(2 * math.pi * hz * i / SR) * math.exp(-i / (tau * SR))
    return x


def clicks(path, times, dur, hz=60.0, stereo=True):
    """a drum-stem stand-in: a low thump at each time"""
    x = kits._zeros(int(dur * SR))
    for t in times:
        a = int(t * SR)
        for i in range(min(int(0.12 * SR), len(x) - a)):
            x[a + i] += 0.8 * math.sin(2 * math.pi * hz * i / SR) * math.exp(-i / (0.03 * SR)) * min(1.0, i / 48.0)
    kits.write_wav(path, x)
    return path


class Scratch(unittest.TestCase):
    """every test gets private kit and song folders, so the real library is never touched"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="kits-test-")
        self._saved = (kits.KITS, kits.SONGS, kits.GENRES)
        kits.KITS = os.path.join(self.tmp, "kits")
        kits.SONGS = os.path.join(self.tmp, "songs")
        kits.GENRES = os.path.join(self.tmp, "genres.json")
        os.makedirs(kits.KITS)
        os.makedirs(kits.SONGS)
        kits._JSON_CACHE.clear()

    def tearDown(self):
        kits.KITS, kits.SONGS, kits.GENRES = self._saved
        kits._JSON_CACHE.clear()
        shutil.rmtree(self.tmp, ignore_errors=True)


class OneShots(unittest.TestCase):
    def test_single_hit_is_found_and_measured(self):
        hits = kits.slice_hits(burst(int(0.05 * SR), int(0.4 * SR), total=SR))
        self.assertEqual(len(hits), 1)
        h = hits[0]
        self.assertEqual(h["onsets_in_take"], 1)
        self.assertGreater(h["sep_db"], 35)
        self.assertLess(abs(h["centroid_hz"] - 180), 25)
        self.assertLess(h["attack_ms"], 5)
        self.assertTrue(0.1 < h["dur"] < 0.3)

    def test_two_hits_are_cut_apart(self):
        x = burst(int(0.05 * SR), int(0.3 * SR), total=SR)
        y = burst(int(0.55 * SR), int(0.3 * SR), hz=220.0, total=SR)
        hits = kits.slice_hits(array.array("f", [a + b for a, b in zip(x, y)]))
        self.assertEqual([h["onsets_in_take"] for h in hits], [2, 2])
        self.assertTrue(all(h["sep_db"] > 30 for h in hits))
        self.assertTrue(all(len(h["samples"]) < 0.5 * SR for h in hits))      # each slice holds one hit only

    def test_overlapping_hits_and_silence_are_rejected(self):
        spec = kits.PIECES["conga_lo"]
        x = burst(0, int(0.5 * SR), tau=0.1, total=SR)                         # a ringing drum ...
        y = burst(int(0.1 * SR), int(0.5 * SR), tau=0.1, total=SR)             # ... hit again while it still rings
        hits = kits.slice_hits(array.array("f", [a + b for a, b in zip(x, y)]))
        self.assertEqual(kits.rate_hit(hits[0], spec)[1], "runs into the next sound")
        self.assertEqual(kits.slice_hits(kits._zeros(SR)), [])
        quiet = kits.slice_hits(burst(100, int(0.3 * SR), amp=0.003, total=SR))
        self.assertEqual(kits.rate_hit(quiet[0], spec)[1], "silent")

    def test_ghost_after_a_loud_hit_is_rejected(self):
        x = burst(int(0.02 * SR), int(0.2 * SR), total=SR)
        y = burst(int(0.6 * SR), int(0.2 * SR), amp=0.05, total=SR)
        hits = kits.slice_hits(array.array("f", [a + b for a, b in zip(x, y)]))
        self.assertEqual(len(hits), 2)
        self.assertIsNone(kits.rate_hit(hits[0], kits.PIECES["conga_lo"])[1])
        self.assertEqual(kits.rate_hit(hits[1], kits.PIECES["conga_lo"])[1], "echo or ghost of a louder hit")

    def test_rating_prefers_the_right_sound(self):
        rng = random.Random(3)
        kick = kits.slice_hits(kits.finish_hit(kits.synth_piece("kick", rng)))[0]
        hat = kits.slice_hits(kits.finish_hit(kits.synth_piece("hat", rng)))[0]
        self.assertIsNone(kits.rate_hit(kick, kits.PIECES["kick"])[1])
        self.assertGreater(kits.rate_hit(kick, kits.PIECES["kick"])[0], 0.9)
        score, reject, _ = kits.rate_hit(hat, kits.PIECES["kick"])
        self.assertIn("wrong sound", reject)
        self.assertLess(score, 0.7)

    def test_choose_hits_keeps_similar_round_robin_partners(self):
        c = lambda s, hz, d, rej=None: {"score": s, "centroid_hz": hz, "dur": d, "sep_db": 40, "peak_db": -3, "reject": rej}   # noqa: E731
        got = kits.choose_hits([c(0.9, 200, 0.3), c(0.95, 210, 0.32), c(0.99, 900, 0.3), c(1.0, 205, 0.3, "silent"),
                                c(0.85, 190, 0.28)], variants=3)
        self.assertEqual([x["score"] for x in got], [0.99])                    # the best has no similar partner
        got = kits.choose_hits([c(0.9, 200, 0.3), c(0.95, 210, 0.32), c(0.85, 190, 0.28), c(0.5, 205, 0.3)], variants=3)
        self.assertEqual([x["score"] for x in got], [0.95, 0.9, 0.85])
        self.assertEqual(kits.choose_hits([c(1.0, 200, 0.3, "silent")]), [])

    def test_finish_hit_is_trimmed_faded_and_normalised(self):
        y = kits.finish_hit(burst(0, int(0.5 * SR)), max_len=0.2)
        self.assertEqual(len(y), int(0.2 * SR))
        self.assertAlmostEqual(max(max(y), -min(y)), 0.891, places=3)          # -1 dBFS
        self.assertEqual(y[0], 0.0)
        self.assertLess(abs(y[-1]), 1e-4)

    def test_centroid_and_clip_io(self):
        x = array.array("f", [math.sin(2 * math.pi * 1000 * i / SR) for i in range(8192)])
        self.assertLess(abs(kits.spectral_centroid(x) - 1000), 15)
        d = tempfile.mkdtemp()
        try:
            f = kits.write_pcm24(os.path.join(d, "a.wav"), x)
            back = kits.read_clip(f)
            self.assertEqual(len(back), len(x))
            self.assertLess(max(abs(a - b) for a, b in zip(x, back)), 1e-5)
            self.assertEqual(len(kits.read_f32(f)), len(x))                    # ffmpeg reads the same file
        finally:
            shutil.rmtree(d)


class BassNote(Scratch):
    def note(self, hz, sec=1.2):
        return array.array("f", [0.7 * (math.sin(2 * math.pi * hz * i / SR) + 0.4 * math.sin(4 * math.pi * hz * i / SR))
                                 * math.exp(-i / (0.6 * SR)) * min(1.0, i / 96.0) for i in range(int(sec * SR))])

    def test_pitch_and_repitch(self):
        for hz in (41.2, 55.0, 82.41):
            f0, clarity, steady = kits.pitch_of(self.note(hz))
            self.assertAlmostEqual(f0, hz, delta=0.4)
            self.assertTrue(steady and clarity > 0.9)
        up = kits.repitch(self.note(41.2), 92.5 / 41.2)
        self.assertAlmostEqual(kits.pitch_of(up)[0], 92.5, delta=0.8)
        slide = array.array("f", [0.7 * math.sin(2 * math.pi * (60 + 40.0 * i / SR) * i / SR) for i in range(SR)])
        self.assertFalse(kits.pitch_of(slide)[2])                               # a slide is not a usable note
        self.assertEqual(kits.pitch_of(kits._zeros(SR)), (0.0, 0.0, False))

    def test_kit_bass_note_is_played_at_the_chord_roots(self):
        d = os.path.join(kits.KITS, "with-bass")
        os.makedirs(d)
        kits.write_pcm24(os.path.join(d, "bass.wav"), kits.finish_hit(self.note(41.2)))
        kits.write_pcm24(os.path.join(d, "kick.wav"), kits.finish_hit(burst(0, 9600, hz=60.0)))
        with open(os.path.join(d, "kit.json"), "w") as f:
            json.dump({"slug": "with-bass", "name": "With bass", "source": "generated", "pieces": [
                {"name": "kick", "file": "kick.wav", "variants": ["kick.wav"]},
                {"name": "bass", "file": "bass.wav", "variants": ["bass.wav"], "f0": [41.2]}]}, f)
        kit = kits.load_kit("with-bass")
        self.assertNotIn("bass", [p for _, p, _ in kits.plan_groove(template(), 0.5, [], [("verse", 0.0)], 4.0, 0.0, kits.playable(kit))["hits"]])
        plan = {"hits": [(0.0, "kick", 1.0)], "bass": [(0.5, 55.0, 1.0, 0.8), (2.0, 82.41, 1.0, 0.8)], "info": {}}
        beat = kits.render_beat(plan, kit, 4.0, os.path.join(self.tmp, "w"))
        self.assertEqual(beat["bass_kind"], "sampled")
        x = kits.read_f32(beat["bass"])
        self.assertAlmostEqual(kits.pitch_of(x[int(0.5 * SR):int(1.5 * SR)])[0], 55.0, delta=0.6)      # A1, from an E1 sample
        self.assertAlmostEqual(kits.pitch_of(x[int(2.0 * SR):int(3.0 * SR)])[0], 82.41, delta=0.9)     # E2
        self.assertLess(max(abs(v) for v in x[:int(0.45 * SR)]), 1e-4)                                 # nothing before the first note
        synth = kits.render_beat(plan, kits.load_kit("synth"), 4.0, os.path.join(self.tmp, "w2"))
        self.assertEqual(synth["bass_kind"], "computed")


class KitStore(Scratch):
    def test_synth_kit_is_always_listed(self):
        ks = kits.get_kits({})["kits"]
        self.assertEqual(ks[0]["slug"], "synth")
        self.assertEqual(ks[0]["source"], "synth")
        self.assertEqual([p["name"] for p in ks[0]["pieces"]], kits.DEFAULT_PIECES)
        for p in ks[0]["pieces"]:
            self.assertTrue(p["url"].startswith("/files/x/kits/synth/"))
            self.assertTrue(os.path.exists(os.path.join(kits.KITS, "synth", os.path.basename(p["url"]))))
            self.assertEqual(p["peak_db"], -1.0)
            self.assertGreater(p["dur"], 0.02)
            lo, hi = kits.PIECES[p["name"]]["centroid"]
            self.assertTrue(0.4 * lo <= p["centroid_hz"] <= 2.0 * hi, p)
            self.assertEqual(len(p["variants"]), 3)
        samples = kits.kit_samples(kits.load_kit("synth"))
        self.assertEqual(sorted(samples), sorted(kits.DEFAULT_PIECES))

    def test_generated_kits_are_listed_and_deleted(self):
        d = os.path.join(kits.KITS, "my-kit")
        os.makedirs(d)
        kits.write_pcm24(os.path.join(d, "kick.wav"), kits.finish_hit(burst(0, 4800)))
        json.dump({"slug": "my-kit", "name": "My kit", "style": "dry", "source": "generated", "created": 5.0,
                   "pieces": [{"name": "kick", "file": "kick.wav", "variants": ["kick.wav"], "dur": 0.1, "peak_db": -1.0,
                               "centroid_hz": 180.0}]}, open(os.path.join(d, "kit.json"), "w"))
        os.makedirs(os.path.join(kits.KITS, ".work-half-done"))                 # an unfinished kit is not listed
        ks = kits.get_kits({})["kits"]
        self.assertEqual([k["slug"] for k in ks], ["synth", "my-kit"])
        self.assertEqual(ks[1]["pieces"][0]["url"], "/files/x/kits/my-kit/kick.wav")
        self.assertEqual(kits.playable(kits.load_kit("my-kit")), ["kick", "shaker", "clap"])
        self.assertEqual(kits.post_kit_delete({"kit": "my-kit"}), {"ok": True})
        self.assertFalse(os.path.exists(d))
        for bad in ("synth", "nope", "../songs", ""):
            with self.assertRaises(ValueError):
                kits.post_kit_delete({"kit": bad})
        with self.assertRaises(ValueError):
            kits.load_kit("nope")

    def test_caps(self):
        c = kits.CAPS()
        self.assertIsInstance(c["installed"], bool)
        self.assertIn("Stability AI Community License", c["license"])
        self.assertEqual(sorted(c["models"]), ["magenta", "music", "sfx"])
        for m in c["models"].values():
            self.assertIsInstance(m["installed"], bool)
        self.assertEqual(sorted(kits.JOBS), ["candy", "groove", "kit", "layer"])
        self.assertEqual((sorted(kits.GET), sorted(kits.POST)), (["kits", "templates"], ["kit-delete"]))


class FirstUse(Scratch):
    def test_two_requests_can_make_the_synth_kit_at_once(self):
        errors, got = [], []

        def ask():
            try:
                got.append(kits.get_kits()["kits"][0]["slug"])
            except Exception as e:
                errors.append(repr(e))
        for _ in range(4):
            shutil.rmtree(os.path.join(kits.KITS, "synth"), ignore_errors=True)
            ts = [threading.Thread(target=ask) for _ in range(3)]
            [t.start() for t in ts]
            [t.join() for t in ts]
        self.assertEqual((errors, got), ([], ["synth"] * 12))

    def test_sections_and_chords_use_one_clock(self):
        """A song sung from a score runs ahead of it: the chords must move by the same time as the stored sections."""
        import songstudio as S
        abc = ABC.replace('"Am"z16|"F"z16|', 'z16|"F"z16|', 1)          # a bar of rest: the audio starts at the first chord
        d = os.path.join(kits.SONGS, "s")
        os.makedirs(d)
        with open(os.path.join(d, "score.abc"), "w") as f:
            f.write(abc)
        verse = S.score_sections(abc)[1]["t"]
        self.assertEqual(verse, 2.0)
        for engine in ("yue2", "ace_music", None):
            tm = kits.song_timing(d, {"engine": engine})
            self.assertIn(round(verse + tm["offset"], 1), [round(c[0], 1) for c in tm["chords"]], engine)
            self.assertEqual(kits.song_timing(d, {"engine": engine, "lead": 1.7})["offset"], 1.7)      # measured on the take
        self.assertEqual(kits.song_timing(d, {"engine": "ace_step"})["offset"], 0.0)


class Templates(Scratch):
    def analysis(self):
        return {"title": "Ref", "score_tempo": 93.0, "meter": "4/4", "stem_levels": {"vocals": -27, "drums": -15, "bass": -18},
                "groove": dict({k: {"grid": g, "pattern": ""} for k, g in GRIDS.items()}, bpm=92.25, offbeat_position=0.593, meter="4/4")}

    def test_song_templates_and_missing_genres(self):
        d = os.path.join(kits.SONGS, "20260101-000000-aaaa")
        os.makedirs(d)
        json.dump(self.analysis(), open(os.path.join(d, "analysis.json"), "w"))
        json.dump({"title": "My reference"}, open(os.path.join(d, "meta.json"), "w"))
        os.makedirs(os.path.join(kits.SONGS, "20260101-000000-bbbb"))           # a song without analysis is skipped
        ts = kits.get_templates({})["templates"]                                # works without lab/data/genres.json
        self.assertEqual(len(ts), 1)
        t = ts[0]
        self.assertEqual((t["id"], t["name"], t["kind"], t["bpm"], t["swing"], t["steps"]),
                         ("song:20260101-000000-aaaa", "My reference", "song", 92.25, 0.593, 16))
        self.assertEqual(sorted(t["grids"]), sorted(GRIDS))
        self.assertEqual(kits.load_template("song:20260101-000000-aaaa")["stem_levels"]["drums"], -15)
        self.assertEqual(kits.load_template("20260101-000000-aaaa")["id"], "song:20260101-000000-aaaa")
        for bad in ("", "song:20260101-000000-bbbb", "genre:nope"):
            with self.assertRaises(ValueError):
                kits.load_template(bad)

    def test_genre_grids_in_several_shapes(self):
        g16 = [1, 0, 0, 0] * 4
        data = {"genres": [
            {"slug": "afro-house", "name": "Afro house", "tempo": [118, 126, 122], "meter": "4/4", "feel": "light swing, off-beat 0.56",
             "grids": {"kick": g16, "snare": [0, 0, 0, 0, 1, 0, 0, 0] * 2, "hat": [0, 0, 1, 0] * 4, "perc": [0, 0, 0, 1] * 4, "bass": g16}},
            {"slug": "bhangra", "name": "Bhangra", "tempo": [90, 110], "feel": {"type": "swing", "offbeat": 0.62},
             "grids": {"chaal": {"kick": g16, "snare": g16, "hat": g16, "bass": g16},
                       "half time": {"kick": [1, 0, 0, 0, 0, 0, 0, 0] * 2, "snare": g16}}},
            {"slug": "broken", "name": "Broken", "grids": {"kick": [1, 0, 1]}},
            {"name": "no slug", "grids": {"kick": g16}}]}
        json.dump(data, open(kits.GENRES, "w"))
        ts = {t["id"]: t for t in kits.genre_templates()}
        self.assertEqual(sorted(ts), ["genre:afro-house", "genre:bhangra", "genre:bhangra:half-time"])
        a = ts["genre:afro-house"]
        self.assertEqual((a["kind"], a["bpm"], a["swing"], a["steps"]), ("genre", 122, 0.56, 16))
        self.assertEqual(sorted(a["grids"]), ["bass", "hats/shaker", "kick", "perc", "snare/clap"])
        self.assertEqual((ts["genre:bhangra"]["bpm"], ts["genre:bhangra"]["swing"]), (100.0, 0.62))
        self.assertIn("genre:bhangra:half-time", [t["id"] for t in kits.get_templates({})["templates"]])
        self.assertEqual(kits.load_template("genre:afro-house")["name"], "Afro house")
        json.dump({"not": "a genre list"}, open(kits.GENRES, "w"))
        kits._JSON_CACHE.clear()
        self.assertEqual(kits.genre_templates(), [])

    def test_atlas_templates_keep_every_variant_and_their_beat_length(self):
        if not os.path.exists(kits.ATLAS_GENRES):
            self.skipTest("no genre atlas")
        kits.GENRES = kits.ATLAS_GENRES
        from lab import genre
        want = genre.kit_templates()
        got = kits.genre_templates()
        self.assertEqual([t["id"] for t in got], [t["id"] for t in want])        # main grids and every named variant
        self.assertGreater(len(got), len({t["id"].split(":")[1] for t in got}))
        for t in got:
            self.assertEqual(t["thresholds"]["kick"], 0.15)
            self.assertEqual(len(t["grids"]["kick"]), t["steps"])
            self.assertEqual(kits.steps_per_beat(t), t["steps_per_beat"])
        listed = [t for t in kits.get_templates({})["templates"] if t["kind"] == "genre"]
        self.assertEqual(len(listed), len(want))
        self.assertTrue(all("steps_per_beat" in t for t in listed))
        self.assertEqual(kits.load_template(want[-1]["id"])["id"], want[-1]["id"])

    def test_steps_per_beat_fallbacks(self):
        self.assertEqual(kits.steps_per_beat({"steps": 16}), 4)
        self.assertEqual(kits.steps_per_beat({"steps": 12}), 3)
        self.assertEqual(kits.steps_per_beat({"steps": 6}), 3)
        self.assertEqual(kits.steps_per_beat({"steps": 16, "steps_per_beat": 1}), 1)
        self.assertEqual(kits.steps_per_beat({"grids": {"kick": [1, 0, 0] * 4}}), 3)

    def test_swing_words(self):
        self.assertEqual(kits._swing_of("straight"), 0.5)
        self.assertEqual(kits._swing_of("shuffle"), 0.667)
        self.assertEqual(kits._swing_of({"type": "swing"}), 0.58)
        self.assertEqual(kits._swing_of(0.6), 0.6)
        self.assertEqual(kits._swing_of(None), 0.5)


class Planner(unittest.TestCase):
    def plan(self, **kw):
        args = dict(beat=0.5, chords=[(0.0, 8.0, "Am"), (8.0, 16.0, "F")], sections=[("intro", 0.0), ("verse", 4.0), ("chorus", 8.0), ("outro", 12.0)],
                    dur=16.0, offset=0.0, pieces=kits.DEFAULT_PIECES, humanize=0.0, fills=False, seed=1)
        args.update(kw)
        return kits.plan_groove(template(**args.pop("tpl", {})), **args)

    def test_swing_positions(self):
        self.assertEqual(kits.step_pos(0, 0.593), 0.0)
        self.assertAlmostEqual(kits.step_pos(2, 0.593), 0.593)
        self.assertAlmostEqual(kits.step_pos(1, 0.6), 0.3)
        self.assertEqual([kits.step_pos(k, 0.5) for k in range(4)], [0.0, 0.25, 0.5, 0.75])
        self.assertAlmostEqual(kits.step_pos(1, 0.6, spb=3), 1 / 3.0)            # triple feel is never swung

    def test_hits_follow_the_grid_inside_the_sung_sections(self):
        p = self.plan()
        kicks = [t for t, piece, _ in p["hits"] if piece == "kick"]
        self.assertEqual(kicks, [4.0 + 0.5 * i for i in range(16)])              # every beat from the verse to the outro
        self.assertEqual((p["info"]["groove_from"], p["info"]["groove_to"]), (4.0, 12.0))
        claps = [t for t, piece, _ in p["hits"] if piece == "clap"]
        self.assertEqual(claps, [4.5 + i for i in range(8)])                     # steps 4 and 12: beats 2 and 4
        self.assertTrue(all(0.0 < v <= 1.0 for _, _, v in p["hits"]))
        used = {piece for _, piece, _ in p["hits"]}
        self.assertEqual(used, {"kick", "clap", "dagga", "tilli", "shaker", "conga_lo", "conga_hi"})

    def test_swing_moves_the_off_beats_only(self):
        p = self.plan(swing=0.6)
        sh = sorted(t for t, piece, _ in p["hits"] if piece == "shaker")
        first_beat = [round(t - 4.0, 4) for t in sh if 4.0 <= t < 4.5]
        self.assertEqual(first_beat, [0.0, 0.15, 0.3, 0.4])                      # 0, .3, .6, .8 of a 0.5 s beat
        self.assertEqual(p["info"]["swing"], 0.6)

    def test_offset_seed_and_humanize(self):
        late = self.plan(offset=-0.14)                                           # beats 140 ms after the nominal grid
        self.assertAlmostEqual(min(t for t, piece, _ in late["hits"] if piece == "kick") % 0.5, 0.14, places=4)
        a, b, c = self.plan(humanize=6.0, seed=5), self.plan(humanize=6.0, seed=5), self.plan(humanize=6.0, seed=6)
        self.assertEqual(a["hits"], b["hits"])
        self.assertNotEqual(a["hits"], c["hits"])
        exact = {round(t, 3) for t, piece, _ in self.plan()["hits"] if piece == "tilli"}
        moved = sorted(t for t, piece, _ in a["hits"] if piece == "tilli")
        self.assertTrue(any(round(t, 3) not in exact for t in moved))
        self.assertTrue(all(min(abs(t - e) for e in exact) < 0.02 for t in moved))   # never more than 2 sigma away

    def test_fills_and_kit_roles(self):
        p = self.plan(fills=True)
        self.assertEqual(p["info"]["fills"], 2)                                  # into the chorus and into the outro
        roll = [(round(t, 3), piece) for t, piece, _ in p["hits"] if 7.5 <= t < 8.0 and piece in ("tilli", "dagga")]
        self.assertEqual(roll, [(7.5, "tilli"), (7.625, "tilli"), (7.75, "dagga"), (7.875, "tilli")])
        self.assertFalse([1 for t, piece, _ in p["hits"] if 7.5 <= t < 8.0 and piece == "shaker"])
        small = self.plan(pieces=["kick", "snare", "hat"])
        self.assertEqual({piece for _, piece, _ in small["hits"]}, {"kick", "snare", "hat"})

    def test_bass_follows_the_chords(self):
        p = self.plan()
        self.assertTrue(p["bass"])
        for t, hz, length, vel in p["bass"]:
            self.assertAlmostEqual(hz, 55.0 if t < 8.0 else 87.31, places=1)      # A1 then F2
            self.assertTrue(0.08 <= length <= 0.45)
        quiet = [v for t, _, _, v in p["bass"] if t < 4.0]
        loud = [v for t, _, _, v in p["bass"] if 4.0 <= t < 12.0]
        self.assertLess(max(quiet), min(loud))                                   # the intro only hints at the bass
        self.assertEqual(self.plan(bass=False)["bass"], [])

    def test_genre_template_with_a_perc_grid(self):
        grids = dict(GRIDS, perc=[0, 0, 0.8, 0] * 4)
        p = self.plan(tpl={"grids": grids, "thresholds": {k: 0.15 for k in ("kick", "snare/clap", "hats/shaker", "bass", "perc")}})
        congas = [round(t, 3) for t, piece, _ in p["hits"] if piece.startswith("conga") and 4.0 <= t < 5.0]
        self.assertEqual(congas, [4.25, 4.75])


class OddCycles(unittest.TestCase):
    """non-16-step cycles play at the right speed: steps_per_beat steps per counted beat"""
    def plan(self, grids, steps, spb, **kw):
        t = template(grids=grids, steps=steps, steps_per_beat=spb, swing=kw.pop("tpl_swing", 0.5),
                     thresholds={k: 0.15 for k in ("kick", "snare/clap", "hats/shaker", "bass", "perc")})
        args = dict(beat=0.5, chords=[(0.0, 40.0, "Am")], sections=[("verse", 0.0)], dur=24.0, offset=0.0,
                    pieces=kits.DEFAULT_PIECES, humanize=0.0, fills=False, seed=1)
        args.update(kw)
        return kits.plan_groove(t, **args)

    def test_tala_cycle_has_one_step_per_beat(self):
        z = [0.0] * 16
        p = self.plan({"kick": [1.0] + z[1:], "snare/clap": z, "hats/shaker": z, "bass": z, "perc": z}, 16, 1)
        kicks = [t for t, piece, _ in p["hits"] if piece == "kick"]
        self.assertEqual(kicks, [0.0, 8.0, 16.0])                                # 16 beats per cycle at 0.5 s a beat
        self.assertEqual(p["info"]["steps_per_beat"], 1)
        self.assertFalse([1 for _, piece, _ in p["hits"] if piece == "clap"])     # no 4/4 backbeat added

    def test_compound_12_8_spans_four_beats(self):
        z = [0.0] * 12
        p = self.plan({"kick": [1.0] + z[1:], "snare/clap": z, "hats/shaker": [1.0] * 12, "bass": z, "perc": z}, 12, 3, dur=4.0)
        self.assertEqual([t for t, piece, _ in p["hits"] if piece == "kick"], [0.0, 2.0])
        sh = sorted(round(t, 4) for t, piece, _ in p["hits"] if piece == "shaker" and t < 0.5)
        self.assertEqual(sh, [0.0, 0.1667, 0.3333])                              # three even eighths per beat

    def test_eighth_note_grid_swings_its_off_beat(self):
        z = [0.0] * 8
        p = self.plan({"kick": [1.0] + z[1:], "snare/clap": z, "hats/shaker": [1.0] * 8, "bass": z, "perc": z}, 8, 2,
                      dur=2.0, swing=0.6)
        sh = sorted(round(t, 4) for t, piece, _ in p["hits"] if piece == "shaker" and t < 1.0)
        self.assertEqual(sh, [0.0, 0.3, 0.5, 0.8])
        self.assertEqual([t for t, piece, _ in p["hits"] if piece == "kick"], [0.0])

    def test_scoring_rotates_by_one_beat_of_the_cycle(self):
        a = [1, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0]
        b = a[3:] + a[:3]                                                         # the same 12/8 bar, one beat later
        self.assertAlmostEqual(kits._best_cos(a, b, 3), 1.0)
        self.assertLess(kits._best_cos(a, b, 4), 0.5)


class Scoring(unittest.TestCase):
    def test_match_is_100_against_itself(self):
        if not os.path.exists(SAANJH):
            self.skipTest("no reference analysis")
        a = json.load(open(SAANJH))
        self.assertEqual(kits.match(a, a)["score"], 100.0)
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        import groove_match
        self.assertEqual(groove_match.match(a, a)["score"], 100.0)

    def test_pattern_score(self):
        t = template(swing=0.6)
        same = {k: {"grid": g} for k, g in t["grids"].items()}
        s = kits.pattern_score(t, dict(same, bpm=120, offbeat_position=0.6))
        self.assertEqual(s["score"], 100.0)
        other = dict(same, kick={"grid": [0, 0, 1, 0] * 4}, bpm=120, offbeat_position=0.5)
        s2 = kits.pattern_score(t, other)
        self.assertEqual(s2["kick"], 0.0)
        self.assertLess(s2["score"], 75)


class Rendering(Scratch):
    def test_rendered_beat_matches_its_template(self):
        t = template()
        plan = kits.plan_groove(t, 0.5, [(0.0, 16.0, "Am")], [("verse", 0.0)], 16.0, 0.0, kits.DEFAULT_PIECES, humanize=3.0, seed=2)
        beat = kits.render_beat(plan, kits.load_kit("synth"), 16.0, os.path.join(self.tmp, "work"), seed=2)
        self.assertEqual(beat["fallback"], [])
        for f in (beat["drums"], beat["bass"]):
            self.assertAlmostEqual(audiolab.duration(f), 16.0, delta=0.05)
            self.assertGreater(audiolab.stats(f)["rms"], -40)
        self.assertFalse([f for f in os.listdir(os.path.join(self.tmp, "work")) if f.endswith(".f32")])
        g = kits.measure_pattern(beat["drums"], beat["bass"], 0.5, 0.0)
        kick = g["kick"]["grid"]
        self.assertTrue(all(kick[i] > 0.5 for i in (0, 4, 8, 12)), kick)        # four on the floor, as planned
        self.assertTrue(all(kick[i] < 0.4 for i in range(16) if i % 4), kick)
        s = kits.pattern_score(t, g)
        self.assertGreater(s["kick"], 0.9)
        self.assertGreater(s["score"], 75)
        eighths = template(grids=dict(GRIDS, **{"hats/shaker": [1.0, 0.0, 1.0, 0.0] * 4}))
        swung = kits.plan_groove(eighths, 0.5, [], [("verse", 0.0)], 16.0, 0.0, kits.DEFAULT_PIECES, swing=0.62, humanize=0.0, bass=False)
        beat = kits.render_beat(swung, kits.load_kit("synth"), 16.0, os.path.join(self.tmp, "work2"))
        self.assertAlmostEqual(kits.measure_pattern(beat["drums"], None, 0.5, 0.0)["offbeat_position"], 0.62, delta=0.03)

    def test_missing_piece_falls_back_to_the_synth_one(self):
        d = os.path.join(kits.KITS, "thin")
        os.makedirs(d)
        kits.write_pcm24(os.path.join(d, "kick.wav"), kits.finish_hit(burst(0, 9600, hz=60.0)))
        json.dump({"slug": "thin", "name": "Thin", "source": "generated",
                   "pieces": [{"name": "kick", "file": "kick.wav", "variants": ["kick.wav"]}]}, open(os.path.join(d, "kit.json"), "w"))
        kit = kits.load_kit("thin")
        plan = kits.plan_groove(template(), 0.5, [], [("verse", 0.0)], 4.0, 0.0, kits.playable(kit), bass=False, seed=1)
        beat = kits.render_beat(plan, kit, 4.0, os.path.join(self.tmp, "w2"))
        self.assertIn("kick", beat["pieces"])
        self.assertEqual(sorted(beat["fallback"]), ["clap", "shaker"])
        self.assertIsNone(beat["bass"])

    def test_beat_phase_finds_the_real_downbeats(self):
        f = clicks(os.path.join(self.tmp, "drums.wav"), [0.14 + 0.5 * i for i in range(40)], 21.0)
        shift, conf, n = kits.beat_phase(f, 0.5, 0.0)
        self.assertLess(abs(shift - 0.14), 0.008)
        self.assertGreater(conf, 0.9)
        self.assertGreaterEqual(n, 30)
        shift2, _, _ = kits.beat_phase(f, 0.5, 1.4)                             # nominal lead of 1.4 s: 1.4 % 0.5 = 0.4
        self.assertLess(abs(((shift2 - 0.14 - 0.4 + 0.25) % 0.5) - 0.25), 0.008)
        quiet = clicks(os.path.join(self.tmp, "few.wav"), [1.0, 2.0], 5.0)
        self.assertEqual(kits.beat_phase(quiet, 0.5, 0.0)[1], 0.0)              # too few onsets: no claim


class Candy(Scratch):
    SECS = [("intro", 0.0), ("verse", 10.0), ("chorus", 20.0), ("verse", 30.0), ("chorus", 40.0), ("outro", 50.0)]

    def test_plan_puts_risers_before_and_impacts_on_the_chorus(self):
        p1 = kits.plan_candy(self.SECS, 60.0, 2.0, density=1)
        self.assertEqual([(x["kind"], x["t"]) for x in p1], [("impact", 20.0), ("riser", 20.0), ("impact", 40.0), ("riser", 40.0)])
        self.assertEqual({x["dur"] for x in p1 if x["kind"] == "riser"}, {4.0})   # two bars
        p2 = kits.plan_candy(self.SECS, 60.0, 2.0, density=2)
        self.assertIn(("downlifter", 30.0), [(x["kind"], x["t"]) for x in p2])    # where the first chorus ends
        self.assertIn(("downlifter", 50.0), [(x["kind"], x["t"]) for x in p2])
        self.assertIn(("reverse", 10.0), [(x["kind"], x["t"]) for x in p2])       # into the first verse
        p3 = kits.plan_candy(self.SECS, 60.0, 2.0, density=3)
        self.assertEqual([x["t"] for x in p3 if x["kind"] == "ambience"], [0.0, 50.0])
        only = kits.plan_candy(self.SECS, 60.0, 2.0, kinds=["impact"], density=3)
        self.assertEqual({x["kind"] for x in only}, {"impact"})
        amb = kits.plan_candy(self.SECS, 60.0, 2.0, kinds=["ambience"], density=1)
        self.assertEqual(len(amb), 2)
        shifted = kits.plan_candy(self.SECS, 60.0, 2.0, density=1, shift=0.14)
        self.assertEqual(shifted[0]["t"], 20.14)
        nochorus = kits.plan_candy([("intro", 0.0), ("verse", 10.0), ("bridge", 20.0)], 30.0, 2.0, density=1)
        self.assertEqual(sorted({x["t"] for x in nochorus}), [10.0, 20.0])

    def test_effects_land_on_the_boundaries(self):
        rng = random.Random(4)
        samples = {}
        for k in ("riser", "impact", "downlifter", "reverse"):
            samples[k] = kits.write_wav(os.path.join(self.tmp, k + ".wav"), kits.synth_fx(k, kits.CANDY[k]["seconds"], rng), codec="pcm_f32le")
        placed = kits.plan_candy(self.SECS, 60.0, 2.0, density=2)
        bus = os.path.join(self.tmp, "fx.wav")
        used = kits.render_fx_bus(placed, samples, 60.0, bus, -18.0)
        self.assertEqual(len(used), len(placed))
        self.assertAlmostEqual(audiolab.duration(bus), 60.0, delta=0.05)
        check = kits.check_fx(placed, samples, 60.0, self.tmp, -18.0)
        self.assertEqual(len(check), len(placed))
        for c in check:
            if c["kind"] in ("riser", "reverse"):
                self.assertTrue(0 <= c["peak_ms_before_boundary"] <= 150, c)       # peaks just before the downbeat
            else:
                self.assertTrue(-10 <= c["onset_ms_after_boundary"] <= 30, c)      # starts on it
        x = kits.read_f32(bus, sr=8000)
        rms = lambda a, b: math.sqrt(sum(v * v for v in x[int(a * 8000):int(b * 8000)]) / ((b - a) * 8000))   # noqa: E731
        self.assertGreater(rms(19.0, 20.0), 4 * rms(16.0, 17.0))                   # the riser rises
        self.assertEqual(rms(12.0, 15.0), 0.0)                                     # nothing where nothing was planned

    def test_downlifter_that_swells_in_still_starts_on_the_boundary(self):
        # like a generated whoosh: 1 s of swell, then the fall; shorter than the two-bar slot it is given
        n = int(4.0 * SR)
        rng = random.Random(9)
        x = kits._zeros(n)
        for i in range(n):
            t = i / float(SR)
            x[i] = rng.uniform(-1, 1) * 0.5 * (t if t < 1.0 else math.exp(-(t - 1.0) / 0.8))
        f = kits.write_wav(os.path.join(self.tmp, "down.wav"), x, codec="pcm_f32le")
        placed = [{"kind": "downlifter", "t": 10.0, "dur": 5.0}]
        check = kits.check_fx(placed, {"downlifter": f}, 20.0, self.tmp, -18.0)
        self.assertTrue(-10 <= check[0]["onset_ms_after_boundary"] <= 60, check)


class Layers(unittest.TestCase):
    def chord(self, midi, seconds=6.0, sr=4000):
        return array.array("f", [sum(math.sin(2 * math.pi * 440 * 2 ** ((m - 69) / 12.0) * i / sr) for m in midi) / len(midi)
                                 for i in range(int(seconds * sr))])

    def test_chroma_and_transposition(self):
        c_major = kits.chroma(self.chord([48, 52, 55, 60]), frames=3)
        top = sorted(range(12), key=lambda i: -c_major[i])[:3]
        self.assertEqual((top[0], sorted(top)), (0, [0, 4, 7]))                            # C (twice), then E and G
        self.assertGreater(kits.tonalness(c_major), 0.2)
        e_flat = kits.chroma(self.chord([51, 55, 58, 63]), frames=3)                       # the same chord 3 semitones up
        shift, fit, fit0 = kits.best_shift(c_major, e_flat)
        self.assertEqual(shift, -3)
        self.assertGreater(fit, 0.95)
        self.assertLess(fit0, 0.5)
        self.assertEqual(kits.best_shift(c_major, c_major)[0], 0)
        rng = random.Random(1)
        noise = array.array("f", [rng.uniform(-1, 1) for _ in range(24000)])
        self.assertLess(kits.tonalness(kits.chroma(noise, frames=3)), 0.08)                # noise is not tuned

    def test_chords_to_pianoroll(self):
        self.assertEqual(kits.chord_pitches("Am"), [45, 48, 52])
        self.assertEqual(kits.chord_pitches("F#m7"), [54, 57, 61])
        self.assertEqual(kits.chord_pitches("C"), [48, 52, 55])
        self.assertEqual(kits.chord_pitches("N.C."), [])
        d = tempfile.mkdtemp()
        try:
            f = kits.pianoroll([(0.0, 2.0, "C"), (2.0, 4.0, "Am")], 0.0, 4.0, 0.0, os.path.join(d, "roll.json"))
            roll = json.load(open(f))
            self.assertEqual((len(roll), len(roll[0])), (100, 128))
            self.assertEqual((roll[0][52], roll[1][52], roll[0][45]), (2, 1, 0))            # onset, then sustain
            self.assertEqual((roll[50][45], roll[51][45], roll[50][55]), (2, 1, 0))         # chord change at 2 s
        finally:
            shutil.rmtree(d)

    def test_engine_choice(self):
        self.assertEqual(kits.pick_layer_engine("soft rain on a window", None), "sfx")
        self.assertEqual(kits.pick_layer_engine("warm pad", "magenta"), "magenta")
        self.assertIn(kits.pick_layer_engine("warm analog pad", "auto"), ("music", "sfx"))
        with self.assertRaises(ValueError):
            kits.pick_layer_engine("pad", "suno")


class Jobs(Scratch):
    """the job runners end to end on a made-up song in a scratch library (synth kit / synth effects: no model, no lock)"""

    def setUp(self):
        Scratch.setUp(self)
        import songstudio as S
        self.S = S
        self._songs = S.SONGS
        S.SONGS = kits.SONGS
        self.sid = "20260101-000000-test"
        d = os.path.join(kits.SONGS, self.sid)
        os.makedirs(os.path.join(d, "stems"))
        dur, beat, lead = 16.0, 0.5, 0.11                       # the band plays 110 ms after the nominal grid
        subprocess.run([audiolab.FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=%d,volume=-18dB" % dur,
                        "-ac", "2", "-ar", "48000", os.path.join(d, "stems", "vocals.wav")], check=True)
        subprocess.run([audiolab.FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=660:duration=%d,volume=-30dB" % dur,
                        "-ac", "2", "-ar", "48000", os.path.join(d, "stems", "other.wav")], check=True)
        clicks(os.path.join(d, "stems", "drums.wav"), [lead + beat * i for i in range(int(dur / beat) - 1)], dur)
        audiolab.remix([(n, os.path.join(d, "stems", n + ".wav")) for n in ("vocals", "other", "drums")], {}, os.path.join(d, "song.wav"))
        json.dump([{"name": n, "file": "stems/%s.wav" % n, "rms": -20.0} for n in ("vocals", "other", "drums")],
                  open(os.path.join(d, "stems", "stems.json"), "w"))
        with open(os.path.join(d, "score.abc"), "w") as f:
            f.write(ABC)
        json.dump({"id": self.sid, "title": "Test song", "engine": "ace_step", "project": "Scratch", "has_stems": True,
                   "tools_used": ["htdemucs"], "sections": [{"name": "intro", "t": 0.0}, {"name": "verse", "t": 4.0}, {"name": "chorus", "t": 8.0}],
                   "stems": [{"name": "vocals"}], "bpm": 120}, open(os.path.join(d, "meta.json"), "w"))
        os.makedirs(os.path.join(kits.SONGS, "ref"))
        json.dump(Templates.analysis(None), open(os.path.join(kits.SONGS, "ref", "analysis.json"), "w"))

    def tearDown(self):
        self.S.SONGS = self._songs
        Scratch.tearDown(self)

    def test_groove_job_with_the_synth_kit(self):
        job = self.S.Job("groove", {"song": self.sid, "template": "song:ref", "kit": "synth", "project": "Lab tests"})
        kits.job_groove(job)
        new = job.result["song"]
        self.assertNotEqual(new, self.sid)
        d = os.path.join(kits.SONGS, new)
        meta = json.load(open(os.path.join(d, "meta.json")))
        self.assertEqual(meta["title"], "Test song · groove")
        self.assertEqual((meta["parent"], meta["kind"], meta["kit"], meta["project"]), (self.sid, "groove", "synth", "Lab tests"))
        self.assertEqual(meta["tools_used"], ["htdemucs", "mel_band_roformer"])       # the synth kit adds no model
        self.assertFalse(meta["has_stems"])
        self.assertIn("no model", meta["note"])
        self.assertAlmostEqual(audiolab.duration(os.path.join(d, "song.wav")), 16.0, delta=0.1)
        self.assertAlmostEqual(meta["meters"]["lufs"], -11.5, delta=0.6)
        al = job.result["align"]
        self.assertEqual(al["source"], "drums (kick)")
        self.assertLess(abs(al["shift_ms"] - 110), 8)                                 # locked to the song's own kick
        self.assertGreater(job.result["groove_score"]["kick"], 0.8)
        self.assertGreater(job.result["groove_score"]["score"], 70)
        self.assertTrue(os.path.exists(os.path.join(d, "groove.json")))
        self.assertFalse([f for f in os.listdir(os.path.join(kits.SONGS, self.sid)) if f.startswith(".groove")])
        self.assertTrue(os.path.exists(os.path.join(kits.SONGS, self.sid, "song.wav")))   # the parent is untouched

    def test_import_mix_tool(self):
        def tool(*args):
            out = io.StringIO()
            with mock.patch.object(sys, "argv", ["import_mix.py"] + list(args)), contextlib.redirect_stdout(out):
                runpy.run_path(os.path.join(ROOT, "tools", "import_mix.py"), run_name="__main__")
            return out.getvalue().strip()
        self.S.update_meta(self.sid, {"masters": [{"file": "master-warm.wav"}], "rights_flags": ["cover"]})
        d = os.path.join(kits.SONGS, tool(self.sid, os.path.join(kits.SONGS, self.sid, "song.wav"), "Beat swap", "made by hand"))
        with open(os.path.join(d, "meta.json")) as f:
            meta = json.load(f)
        self.assertEqual((meta["title"], meta["parent"], meta["kind"], meta["note"]), ("Beat swap", self.sid, "remix", "made by hand"))
        self.assertEqual((meta["has_stems"], meta["stems"], meta.get("masters")), (False, [], None))
        self.assertIn("rights", meta)
        for f in ("song.wav", "song.m4a", "score.abc", "peaks.json"):
            self.assertTrue(os.path.exists(os.path.join(d, f)), f)
        before = sorted(os.listdir(kits.SONGS))
        with self.assertRaises(RuntimeError):
            tool(self.sid, os.path.join(self.tmp, "nope.wav"), "x")
        self.assertEqual(sorted(os.listdir(kits.SONGS)), before)                      # no empty song left behind

    def test_candy_job_with_computed_effects(self):
        job = self.S.Job("candy", {"song": self.sid, "source": "synth", "density": 1, "seed": 3})
        kits.job_candy(job)
        meta = json.load(open(os.path.join(kits.SONGS, job.result["song"], "meta.json")))
        self.assertEqual(meta["title"], "Test song · ear candy")
        self.assertEqual(meta["tools_used"], ["htdemucs"])
        self.assertEqual([(x["kind"], round(x["t"], 2)) for x in job.result["placed"]], [("impact", 8.11), ("riser", 8.11)])
        for c in job.result["check"]:
            if c["kind"] == "riser":
                self.assertTrue(0 <= c["peak_ms_before_boundary"] <= 150, c)
        for bad in ({"song": self.sid, "kinds": ["laser"]}, {"kinds": ["riser"]}):
            with self.assertRaises(ValueError):
                kits.job_candy(self.S.Job("candy", dict(bad, source="synth")))

    def test_layer_job_tunes_a_pad_to_the_song(self):
        calls = []

        def fake_generate(job, engine, prompt, seconds, out, seed, log_path, label, options=None, audio=None):
            # stands in for the sound model: an E flat minor-ish pad, three semitones away from the song's A/E
            calls.append((engine, prompt, round(seconds, 1)))
            x = array.array("f", [0.2 * (math.sin(2 * math.pi * 523.25 * i / SR) + math.sin(2 * math.pi * 783.99 * i / SR))
                                  for i in range(int(seconds * SR))])
            kits.write_wav(out, x)
        saved = (kits.generate, kits.need_engine)
        kits.generate, kits.need_engine = fake_generate, lambda e: kits.ENGINES[e]
        try:
            job = self.S.Job("layer", {"song": self.sid, "prompt": "warm analog pad", "start": 4, "end": 12, "engine": "music", "seed": 1})
            kits.job_layer(job)
        finally:
            kits.generate, kits.need_engine = saved
        info = job.result["layer"]
        self.assertEqual(calls[0][0], "music")
        self.assertIn("warm analog pad", calls[0][1])
        self.assertIn("A minor", calls[0][1])                                        # the song's key goes into the prompt
        self.assertEqual((info["start"], info["end"], info["engine"]), (4.0, 12.0, "music"))
        self.assertEqual(info["tuning"]["shift"], -3)                                # C+G moved onto the song's A+E
        self.assertGreater(info["tuning"]["fit_after"], info["tuning"]["fit_before"] + 0.3)
        d = os.path.join(kits.SONGS, job.result["song"])
        meta = json.load(open(os.path.join(d, "meta.json")))
        self.assertEqual(meta["title"], "Test song · layer")
        self.assertEqual(meta["tools_used"], ["htdemucs", "stable_audio"])
        x = kits.read_f32(os.path.join(d, "song.wav"), sr=8000, af="bandpass=f=440:width_type=h:w=30")
        y = kits.read_f32(os.path.join(kits.SONGS, self.sid, "song.wav"), sr=8000, af="bandpass=f=440:width_type=h:w=30")
        self.assertAlmostEqual(len(x), len(y), delta=800)                            # same length as the parent

    def test_groove_reads_only_this_songs_stems(self):
        secret = os.path.join(kits.SONGS, "20260101-000000-othr")
        os.makedirs(secret)
        for name in (os.path.join(secret, "song.wav"), os.path.join(self.tmp, "analysis.json")):
            open(name, "w").close()
        for bad in ({"keep": ["vocals", "../../20260101-000000-othr/song"]}, {"keep": "../song"}, {"keep": ["cowbell"]},
                    {"template": os.path.join(self.tmp, "analysis.json")}):
            with mock.patch.object(kits, "build_groove", side_effect=AssertionError("started")), \
                    self.assertRaises(ValueError, msg=str(bad)):
                kits.job_groove(self.S.Job("groove", dict({"song": self.sid, "template": "song:ref"}, **bad)))

    def test_layer_is_tuned_whatever_rate_the_model_writes(self):
        def fake_generate(job, engine, prompt, seconds, out, seed, log_path, label, options=None, audio=None):
            subprocess.run([audiolab.FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", "aevalsrc='0.2*sin(2*PI*523.25*t)"
                            "+0.2*sin(2*PI*783.99*t)':d=%g:s=44100" % seconds, "-ac", "2", out], check=True)
        job = self.S.Job("layer", {"song": self.sid, "prompt": "pad", "start": 4, "end": 12, "engine": "music", "seed": 1})
        with mock.patch.object(kits, "generate", fake_generate), mock.patch.object(kits, "need_engine", lambda e: kits.ENGINES[e]):
            kits.job_layer(job)
        t = job.result["layer"]["tuning"]
        self.assertEqual(t["shift"], -3)
        self.assertGreater(t["fit_after"], 0.6)                                      # C+G landed on the song's A+E

    def test_work_folders_are_where_the_studio_sweeps(self):
        seen = []

        def stop(d, meta, tpl, kit, out, work, **k):
            seen.append(work)
            raise RuntimeError("stop here")
        with mock.patch.object(kits, "build_groove", stop), self.assertRaises(RuntimeError):
            kits.job_groove(self.S.Job("groove", {"song": self.sid, "template": "song:ref"}))
        self.assertEqual((os.path.dirname(seen[0]), os.path.basename(seen[0])[:6]), (kits.SONGS, ".work-"))
        self.assertFalse(os.path.exists(seen[0]))

    def test_bad_input_is_a_value_error(self):
        for kind, params in (("groove", {"song": self.sid, "template": "song:nope"}), ("groove", {"song": self.sid, "template": "song:ref", "kit": "nope"}),
                             ("layer", {"song": self.sid}), ("layer", {"song": self.sid, "prompt": "pad", "start": 3, "end": 4}),
                             ("layer", {"song": self.sid, "prompt": "pad", "engine": "suno"}), ("kit", {"style": "dry"}),
                             ("kit", {"name": "x", "pieces": ["Kick Drum!"]})):
            with self.assertRaises(ValueError, msg=str((kind, params))):
                kits.JOBS[kind](self.S.Job(kind, params))

    @unittest.skipUnless(os.environ.get("LAB_SLOW") == "1", "model run: set LAB_SLOW=1")
    def test_kit_job_makes_real_one_shots(self):
        j = self.S.run_inline("kit", {"name": "slow test", "style": "dry, close mic", "pieces": ["kick", "clap"], "takes": 2, "seed": 7})
        kit = kits.load_kit(j.result["kit"])
        self.assertEqual(kit["source"], "generated")
        for p in kit["pieces"]:
            x = kits.read_clip(os.path.join(kits.KITS, kit["slug"], p["file"]))
            hits = kits.slice_hits(x)
            self.assertEqual(len(hits), 1)                                           # a real one-shot: one onset
            self.assertAlmostEqual(max(max(x), -min(x)), 0.891, places=2)


if __name__ == "__main__":
    unittest.main()
