"""Raga and taal lenses (lab/raga.py + lab/data/ragas.json + lab/data/taals.json). Fast: no model, no audio.
Raga matching is checked on synthetic pitch contours sung from each raga's own aroha, avaroha and pakad; the taal
lens on synthetic onset curves played from each theka."""
import array, json, math, os, random, shutil, subprocess, sys, tempfile, unittest, wave

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from lab import raga as R  # noqa: E402

DB = R.raga_db()
TDB = R.taal_db()
BY = {r["slug"]: r for r in DB["ragas"]}


# ------------------------------------------------------------------------------------------- synthesis

def sing(raga, sa_midi=50.0, seed=0, phrases=40, cents_sd=8.0, vibrato=True):
    """A 50 fps f0 contour of someone singing in a raga: phrases drawn from its aroha, avaroha and pakad, each ending
    on Sa, Pa or the vadi, with vibrato, small pitch noise, short glides and gaps."""
    rnd = random.Random(seed)
    pool = [raga["aroha"], raga["avaroha"]] + list(raga.get("pakad") or [])
    ends = [p for p in (R.parse_swara("S"), R.parse_swara(raga.get("vadi") or "S")) if p]
    if 7 in R.raga_pcs(raga):
        ends.append((7, 0))
    hz = [0.0] * 25
    for k in range(phrases):
        ph = R.parse_phrase(rnd.choice(pool))
        if rnd.random() < 0.5:
            ph = ph + R.parse_phrase(rnd.choice(pool))
        ph = ph + [rnd.choice(ends)]
        prev = None
        for pc, octv in ph:
            m = sa_midi + pc + 12 * octv
            dur = rnd.choice([0.18, 0.24, 0.3, 0.4, 0.6, 0.9])
            n = int(dur * 50)
            if prev is not None:                         # a short glide from the previous note
                for j in range(3):
                    hz.append(440.0 * 2 ** ((prev + (m - prev) * (j + 1) / 4.0 - 69) / 12.0))
            off = rnd.gauss(0, cents_sd) / 100.0
            for j in range(n):
                vib = 0.25 * math.sin(2 * math.pi * 5.5 * j / 50.0) if (vibrato and n > 20) else 0.0
                hz.append(440.0 * 2 ** ((m + off + vib + rnd.gauss(0, 0.03) - 69) / 12.0))
            prev = m
        hz += [0.0] * rnd.choice([15, 20, 30])
    return hz


def drone_chroma(sa_pc, strength=0.9):
    sus = [0.1] * 12
    sus[sa_pc] = strength
    sus[(sa_pc + 7) % 12] = strength * 0.7
    return {"sustain": sus, "mean": [1.0 / 12] * 12, "low": [1.0 / 12] * 12, "frames": 100}


def play(theka, matra_frames, cycles=24, seed=0, noise=0.15, fps=R.FPS, swing=0.0):
    """Two onset-strength curves (bass, treble) at fps for a theka played `cycles` times, with jitter and noise."""
    rnd = random.Random(seed)
    n = int(len(theka) * cycles * matra_frames + fps)
    low, high = [0.0] * n, [0.0] * n
    for c in range(cycles):
        for j, bol in enumerate(theka):
            b, t = R.bol_weights(bol)
            pos = (c * len(theka) + j) * matra_frames + (swing * matra_frames if j % 2 else 0)
            i = int(round(pos + rnd.gauss(0, 0.7))) + fps // 2
            if 0 <= i < n:
                low[i] += b * rnd.uniform(0.8, 1.1)
                high[i] += t * rnd.uniform(0.8, 1.1)
    for arr in (low, high):
        for i in range(n):
            arr[i] = max(0.0, arr[i] + abs(rnd.gauss(0, noise)) * 0.3)
    return low, high


# ----------------------------------------------------------------------------------------------- data

class TestData(unittest.TestCase):
    def test_raga_fields(self):
        self.assertGreaterEqual(len(DB["ragas"]), 30)
        self.assertEqual(len(DB["thaats"]), 10)
        slugs = [r["slug"] for r in DB["ragas"]]
        self.assertEqual(len(slugs), len(set(slugs)))
        thaats = {t["slug"] for t in DB["thaats"]}
        for r in DB["ragas"]:
            for k in ("name", "notes", "aroha", "avaroha", "vadi", "samvadi", "pakad", "time", "slot", "mood"):
                self.assertTrue(r.get(k), "%s lacks %s" % (r["slug"], k))
            self.assertTrue(r.get("thaat") in thaats or r.get("closest_thaat") in thaats, r["slug"])
            notes = set(r["notes"])
            self.assertIn("S", notes, r["slug"])
            self.assertTrue(set(r.get("weak", [])) <= notes, r["slug"])
            self.assertTrue(set(r.get("aroha_skip", [])) <= notes, r["slug"])
            self.assertIn(r["vadi"], notes, r["slug"])
            self.assertIn(r["samvadi"], notes, r["slug"])
            for text in [r["aroha"], r["avaroha"]] + r["pakad"]:
                toks = [t for t in text.replace(",", " ").split()]
                for t in toks:
                    p = R.parse_swara(t)
                    self.assertIsNotNone(p, "%s: bad swara %r" % (r["slug"], t))
                    self.assertIn(R.SW[p[0]], notes, "%s: %s uses %s" % (r["slug"], text, t))
            if r.get("thaat") and not r.get("light"):
                # a raga's notes stay inside its thaat, except named extras (both Ma / both Ni ragas)
                extra = notes - set(next(t for t in DB["thaats"] if t["slug"] == r["thaat"])["notes"])
                self.assertLessEqual(len(extra), 2, "%s: %s outside %s" % (r["slug"], extra, r["thaat"]))

    def test_thaat_scales(self):
        west = {"bilawal": (0, 2, 4, 5, 7, 9, 11), "kalyan": (0, 2, 4, 6, 7, 9, 11), "kafi": (0, 2, 3, 5, 7, 9, 10),
                "asavari": (0, 2, 3, 5, 7, 8, 10), "bhairavi": (0, 1, 3, 5, 7, 8, 10)}
        for t in DB["thaats"]:
            self.assertEqual(len(t["notes"]), 7)
            if t["slug"] in west:
                self.assertEqual(tuple(sorted(R.raga_pcs(t))), west[t["slug"]])

    def test_taal_fields(self):
        slugs = {t["slug"] for t in TDB["taals"]}
        for s in ("teentaal", "ektaal", "jhaptaal", "rupak", "dadra", "keherwa", "deepchandi", "bhangra-chaal"):
            self.assertIn(s, slugs)
        for t in TDB["taals"]:
            self.assertEqual(sum(t["vibhag"]), t["matras"], t["slug"])
            self.assertEqual(len(t["theka"]), t["matras"], t["slug"])
            self.assertEqual(len(t["marks"]), len(t["vibhag"]), t["slug"])
            for b in t["theka"]:
                self.assertIn(b, TDB["bols"], "%s: unknown bol %s" % (t["slug"], b))
            self.assertTrue(t.get("western"))
            self.assertEqual(len(t["laya"]), 2)


# ----------------------------------------------------------------------------------------------- pitch

class TestPitch(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(R.parse_swara("N."), (11, -1))
        self.assertEqual(R.parse_swara("S'"), (0, 1))
        self.assertEqual(R.parse_swara("M"), (6, 0))
        self.assertIsNone(R.parse_swara("X"))
        self.assertEqual(R.parse_pitch("C#"), 1)
        self.assertEqual(R.parse_pitch("Bb minor"), 10)
        self.assertEqual(R.parse_pitch("F#m"), 6)

    def test_tuning_and_hist(self):
        hz = sing(BY["bhupali"], sa_midi=48.3, seed=3)          # 30 cents sharp of C
        f = R.pitch_features(hz)
        self.assertAlmostEqual(f["offset"], 30, delta=8)
        h = R.rotate(f["hist12"], 0)
        for p in (0, 2, 4, 7, 9):
            self.assertGreater(h[p], 0.05)
        self.assertLess(sum(h[p] for p in (1, 3, 5, 6, 8, 10, 11)), 0.04)

    def test_note_events(self):
        hz = [0.0] * 10 + [261.63] * 20 + [293.66] * 20 + [0.0] * 30 + [329.63] * 15
        notes = R.note_events(hz)
        self.assertEqual([n["midi"] for n in notes], [60, 62, 64])
        self.assertEqual([n["phrase"] for n in notes], [0, 0, 1])


class TestRagaMatch(unittest.TestCase):
    def check(self, slug, sa_midi=50, seed=1, tonic=None, drone=True):
        hz = sing(BY[slug], sa_midi=sa_midi, seed=seed)
        f = R.pitch_features(hz)
        ch = drone_chroma(int(sa_midi) % 12) if drone else None
        return R.analyze(f, ch, None, tonic)

    def test_known_ragas_with_tonic(self):
        """Given Sa, the raga sung is ranked first or tied at the top with a raga of the same notes."""
        for slug in ("yaman", "bhupali", "malkauns", "bhairav", "todi", "marwa", "kafi", "khamaj", "bhairavi",
                     "durga", "hamsadhwani", "puriya-dhanashree", "kirwani", "darbari-kanada", "desh", "bihag"):
            doc = self.check(slug, sa_midi=49, tonic=1)
            names = [t["slug"] for t in doc["top"]]
            same = [t["slug"] for t in doc["top"] if t["score"] >= doc["top"][0]["score"] - 3]
            self.assertIn(slug, same + names[:1], "%s -> %s" % (slug, [(t["slug"], t["score"]) for t in doc["top"]]))

    def test_tonic_estimate_with_drone(self):
        for slug, sa in (("yaman", 50), ("malkauns", 45), ("bhairav", 52), ("kafi", 47), ("bhupali", 54)):
            doc = self.check(slug, sa_midi=sa, seed=2)
            self.assertEqual(doc["tonic"]["pc"], sa % 12, "%s: %s" % (slug, doc["tonic"]["candidates"][:3]))

    def test_pentatonic_rotations_need_the_tonic(self):
        """Bhupali, Durga and Malkauns share one note set (rotations): the drone decides which one it is."""
        for slug in ("bhupali", "durga", "malkauns"):
            doc = self.check(slug, sa_midi=50, seed=4)
            self.assertEqual(doc["tonic"]["pc"], 2)
            self.assertEqual(doc["top"][0]["slug"], slug, [(t["slug"], t["score"]) for t in doc["top"]])

    def test_foreign_notes_counted(self):
        """Yaman sung with a strong shuddh Ma: Yaman drops, and the evidence says why."""
        f = R.pitch_features(sing(BY["yaman"], sa_midi=48, seed=5))
        h = R.rotate(f["hist12"], 0)
        clean = R.match_raga(h, BY["yaman"])
        h = [v * 0.88 for v in h]
        h[5] += 0.12                                               # 12% shuddh Ma
        dirty = R.match_raga(h, BY["yaman"])
        self.assertTrue(any("Ma is sung" in a for a in dirty["against"]), dirty["against"])
        self.assertLess(dirty["score"], clean["score"] - 15)
        ranked = R.rank_ragas(h)
        self.assertNotEqual(ranked[0]["slug"], "yaman")
        self.assertIn(ranked[0]["slug"], ("yaman-kalyan", "kedar", "bihag", "maru-bihag", "bilawal"),
                      [(m["slug"], m["score"]) for m in ranked[:3]])

    def test_low_confidence_verdict_for_mixed_scale(self):
        """Major and minor melodies over one Sa: no raga fits, so the verdict names the closest thaat/scale."""
        rnd = random.Random(9)
        hz = []
        for k in range(60):
            for _ in range(6):
                pc = rnd.choice([0, 2, 3, 4, 5, 7, 8, 9, 10, 11])
                hz += [440.0 * 2 ** ((48 + pc - 69) / 12.0)] * 15
            hz += [0.0] * 15
        doc = R.analyze(R.pitch_features(hz), drone_chroma(0), None, 0)
        self.assertEqual(doc["confidence"], "low")
        self.assertIn("Closest", doc["verdict"])

    def test_doc_shape(self):
        doc = self.check("bageshree", sa_midi=50, tonic="D")
        self.assertEqual(len(doc["hist12"]), 12)
        self.assertEqual(len(doc["hist72"]), 72)
        self.assertAlmostEqual(sum(doc["hist12"]), 1.0, places=2)
        self.assertEqual(doc["tonic"]["source"], "user")
        self.assertEqual(len(doc["top"]), 3)
        for t in doc["top"]:
            for k in ("slug", "name", "score", "confidence", "evidence", "parts", "aroha", "vadi"):
                self.assertIn(k, t)
        self.assertIn("western", doc["scale"])
        json.dumps(doc)


# ------------------------------------------------------------------------------------------------- ABC

ABC = """X:1
T:
M:4/4
L:1/16
Q:1/4=90
V: Vocal clef=treble name="Vocal"
V: Ins clef=treble name="Ins"
K:C#m
% verse
V: Vocal
"C#m"c3dd2c2c2c2c2c2|"C#m"c4z12|
V: Ins
Z2|
% chorus
V: Vocal
g3cc2z4B2^B2d2|z8gfgf=gfgf|
V: Ins
C2G2c4-c8|
"""


class TestABC(unittest.TestCase):
    def test_key_signature(self):
        sig, key = R.key_signature("C#m")
        self.assertEqual(sorted(sig), ["c", "d", "f", "g"])
        self.assertEqual(key, (1, "min"))
        self.assertEqual(R.key_signature("F")[0], {"b": -1})
        self.assertEqual(R.key_signature("Am")[0], {})
        self.assertEqual(R.key_signature("D dor")[0], {})

    def test_parse(self):
        sc = R.parse_abc(ABC)
        self.assertEqual(sc["qpm"], 90)
        v = sc["voices"]["Vocal"]
        notes = [e for e in v if e["midi"] is not None]
        self.assertEqual(notes[0]["midi"], 73)                     # c in C#m = C#5
        self.assertEqual(notes[1]["midi"], 75)                     # d = D#
        self.assertAlmostEqual(notes[0]["dur"], 0.75)              # 3 sixteenths = 3/4 beat
        self.assertEqual(notes[0]["section"], "verse")
        bar2 = [e for e in v if e["section"] == "chorus" and e["midi"] is not None]
        self.assertEqual(bar2[4]["midi"], 72)                      # ^B = B# = C
        nat = [e for e in bar2 if e["midi"] in (79, 80)]
        self.assertIn(79, [e["midi"] for e in nat])                # =g natural
        self.assertIn(80, [e["midi"] for e in nat])                # g = G# from the key
        ins = sc["voices"]["Ins"]
        self.assertAlmostEqual(sum(e["dur"] for e in ins if e["section"] == "verse"), 8.0)   # Z2 = two bars
        tied = [e for e in ins if e["tie"]]
        self.assertEqual(len(tied), 1)

    def test_score_features(self):
        f = R.score_features(ABC)
        self.assertGreater(f["held_s"], 3)
        self.assertEqual(len(f["hist12"]), 12)
        self.assertGreater(f["hist12"][1], 0.4)                    # C# dominates the line


# ------------------------------------------------------------------------------------------------ taal

def taal(slug):
    return next(t for t in TDB["taals"] if t["slug"] == slug)


class TestTaal(unittest.TestCase):
    def detect(self, slug, matra_frames, level_div, seed=0, cycles=20, **kw):
        t = taal(slug)
        low, high = play(t["theka"], matra_frames, cycles=cycles, seed=seed, **kw)
        beat = matra_frames * level_div
        bpm = 60.0 * R.FPS / beat
        return R.detect_taal(low, high, bpm), t

    def test_teentaal_beat_matras(self):
        res, t = self.detect("teentaal", 40, 1)                    # 150 matras a minute, one per beat
        self.assertEqual(res["taal"]["slug"], "teentaal", res["candidates"][:3])
        sam = res["sams"][0] * R.FPS
        self.assertLess(abs((sam - R.FPS // 2) % (16 * 40)), 3, res["sams"][:3])

    def test_keherwa_half_beats(self):
        res, _ = self.detect("keherwa", 30, 2, seed=1)            # 100 BPM, matras on eighths
        self.assertIn(res["taal"]["slug"], ("keherwa", "dhol-keherwa"), res["candidates"][:3])
        self.assertEqual(res["taal"]["pulse"], "half")

    def test_dadra_thirds(self):
        res, _ = self.detect("dadra", 22, 3, seed=2)
        self.assertEqual(res["taal"]["slug"], "dadra", res["candidates"][:3])

    def test_rupak_seven(self):
        res, _ = self.detect("rupak", 36, 1, seed=3)
        self.assertEqual(res["taal"]["slug"], "rupak", res["candidates"][:3])
        self.assertEqual(res["taal"]["matras"], 7)

    def test_jhaptaal_ten(self):
        res, _ = self.detect("jhaptaal", 36, 1, seed=4)
        self.assertEqual(res["taal"]["slug"], "jhaptaal", res["candidates"][:3])

    def test_sam_rotation(self):
        """Start the recording on matra 9 of teentaal: the sam must still be found on matra 1."""
        t = taal("teentaal")
        th = t["theka"][8:] + t["theka"][:8]
        low, high = play(th, 40, cycles=20, seed=5)
        res = R.detect_taal(low, high, 60.0 * R.FPS / 40)
        self.assertEqual(res["taal"]["slug"], "teentaal")
        first = res["sams"][0] * R.FPS - R.FPS // 2               # frames from the first stroke
        self.assertLess(abs(first - 8 * 40) % (16 * 40), 3, res["sams"][:2])

    def test_cycle_shape(self):
        res, t = self.detect("deepchandi", 40, 1, seed=6)
        self.assertEqual(len(res["cycle"]), res["taal"]["matras"])
        c = res["cycle"][0]
        for k in ("i", "bol", "mark", "vibhag", "expected", "measured"):
            self.assertIn(k, c)
        self.assertEqual(res["cycle"][0]["mark"], "X") if res["taal"]["slug"] != "rupak" else None
        json.dumps(res)

    def test_no_pulse(self):
        rnd = random.Random(1)
        low = [abs(rnd.gauss(0, 1)) for _ in range(3000)]
        high = [abs(rnd.gauss(0, 1)) for _ in range(3000)]
        res = R.detect_taal(low, high, 100.0)
        self.assertIn(res["confidence"], ("low", "medium"))


class TestJobs(unittest.TestCase):
    """The taal job on a synthetic 100 BPM keherwa in a throwaway library."""

    def setUp(self):
        import songstudio as S
        self.S = S
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)
        for obj, name, val in ((S, "SONGS", self.d), (R, "S", S)):
            self.addCleanup(setattr, obj, name, getattr(obj, name))
            setattr(obj, name, val)
        self.song = os.path.join(self.d, "a")
        os.makedirs(self.song)

    def taal(self, bpm, score=None):
        S, sr = self.S, 8000
        S.write_json(os.path.join(self.song, "meta.json"), {"id": "a", "title": "a", "bpm": bpm})
        if score:
            with open(os.path.join(self.song, "score.abc"), "wb") as f:
                f.write(score.encode("latin-1"))
        rnd, x = random.Random(3), array.array("h", [0]) * (30 * sr)
        theka = [R.bol_weights(b) for b in taal("keherwa")["theka"]]
        for k in range(98):                                       # eighths at 100 BPM
            low, high = theka[k % len(theka)]
            for j in range(sr // 8):
                v = low * 0.6 * math.sin(2 * math.pi * 70 * j / sr) * math.exp(-j / (0.04 * sr))
                v += high * 0.3 * rnd.uniform(-1, 1) * math.exp(-j / (0.008 * sr))
                x[int(k * 0.3 * sr) + j] = int(max(-1, min(1, v)) * 32000)
        with wave.open(os.path.join(self.song, "song.wav"), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(sr)
            w.writeframes(x.tobytes())
        job = S.Job("taal", {"song": "a"})
        R.job_taal(job)
        return job.result["taal"], S.read_json(os.path.join(self.song, "taal.json"))

    def test_requested_tempo_is_not_a_measurement(self):
        """The model does not always play the BPM it was asked for: forcing it found the wrong taal."""
        for asked in (130, 140, "auto", "100 BPM"):
            slug, doc = self.taal(asked)
            self.assertIn(slug, ("keherwa", "dhol-keherwa"), asked)
            self.assertLess(abs(doc["bpm"] - 100), 2, asked)
            self.assertEqual(doc["bpm_source"], "estimated")

    def test_score_that_is_not_utf8(self):
        slug, _ = self.taal(None, "X:1\nT:caf\u00e9\nQ:1/4=100\nK:Am\n")
        self.assertIn(slug, ("keherwa", "dhol-keherwa"))
        self.assertEqual(R.declared_keys(self.song, {}), [("Am", "score")])

    def test_tool_timeout_stops_the_tool(self):
        uv, popen, procs = os.path.join(self.d, "uv"), subprocess.Popen, []
        with open(uv, "w") as f:
            f.write("#!/bin/sh\nexec sleep 60\n")
        os.chmod(uv, 0o755)
        self.addCleanup(setattr, R, "uv_bin", R.uv_bin)
        self.addCleanup(setattr, subprocess, "Popen", popen)
        R.uv_bin = lambda: uv
        subprocess.Popen = lambda *a, **k: procs.append(popen(*a, **k)) or procs[-1]
        with self.assertRaisesRegex(RuntimeError, "did not finish"):
            R.np_tool(self.S.Job("raga", {}), "f0_track.py", [], timeout=1)
        self.assertIsNotNone(procs[0].poll())


if __name__ == "__main__":
    unittest.main()
