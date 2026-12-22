"""Genre atlas (lab/genre.py + lab/data/genres.json): the whole data file is validated, and the scorers are checked on
synthetic analyses built from each genre's own data. Fast: no model, no audio."""
import json, os, random, re, shutil, sys, tempfile, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import emotion  # noqa: E402
from lab import genre as G  # noqa: E402

ATLAS = G.load_atlas()
GENRES = ATLAS["genres"]
BY = {g["slug"]: g for g in GENRES}
NAMES = ["C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B"]
ROWS = ("kick", "snare", "hat", "perc", "bass")
WORDS = {w for _, w in emotion.WORDS}
FEEL_TYPES = {"straight", "swing", "shuffle", "triplet", "free"}
SOUTH_ASIAN = ["bhangra", "punjabi-folk-tappe", "qawwali", "ghazal", "filmi-golden-era", "bollywood-romantic", "khayal",
               "dhrupad", "thumri", "carnatic-kriti", "bhajan", "kirtan", "sufi-rock", "indo-house", "desi-hip-hop",
               "garba", "lavani", "rabindra-sangeet", "vedic-chant"]
GLOBAL = ["afrobeats", "amapiano", "afro-house", "reggaeton", "trap", "drill", "boom-bap", "house", "techno", "trance",
          "drum-and-bass", "dubstep", "lo-fi", "rnb", "soul", "funk", "disco", "pop", "rock", "metal", "punk", "jazz",
          "blues", "country", "reggae", "dancehall", "k-pop", "synthwave", "ambient", "cinematic"]
# a guard, not a proof: the atlas must name no artists, composers, bands or films
REAL_NAMES = ["tagore", "nusrat", "rahman", "lata", "kishore", "rafi", "asha bhosle", "diljit", "sidhu", "aujla",
              "dhillon", "burna", "wizkid", "davido", "marley", "beatles", "daft punk", "skrillex", "bts", "blackpink",
              "elvis", "dylan", "hendrix", "ravi shankar", "zakir", "bhimsen", "jasraj", "subbulakshmi", "tyagaraja",
              "dikshitar", "kabir", "bulleh", "mirabai", "tulsidas", "surdas", "tansen", "guru nanak", "kendrick",
              "dilla", "kraftwerk", "moroder", "madonna", "michael jackson", "taylor swift", "drake", "beyonce",
              "sholay", "lagaan", "dilwale", "mughal-e-azam", "pakeezah", "panjabi mc", "daler", "gurdas", "babbu",
              "jagjit", "ghulam ali", "mehdi hassan", "abida", "farasat", "anees"]


def synth(g, bpm=None, offbeat=None):
    """an analysis.json-shaped dict for a song squarely in genre g"""
    d = g["dna"]
    bpm = bpm or g["tempo"][2]
    grids = {}
    if g["steps"] == 16 and g["feel"]["steps_per_beat"] == 4:
        for row, key in G.GRID_MAP:
            v = g["grids"][row]
            m = max(v) or 1
            grids[key] = {"grid": [round(0.12 + 0.88 * x / m, 3) for x in v]}
    tonic, minor = G.parse_key(d["keys"][0])
    prog = re.sub(r"\(.*?\)", "", g["harmony"]["progressions"][0]["roman"])
    toks = [t for t in (G.parse_roman(x) for x in re.split(r"\s*–\s*|\s+", prog) if x.strip()) if t]
    chords, t, bar = [], 0.0, 240.0 / bpm
    per = 1.0 / max(0.25, d["changes"]) if d["changes"] > 0 else 8
    for i in range(32):
        r = toks[i % len(toks)]
        pc = (tonic + G.DEG.index(r if r in G.DEG else r[:-len(r.lstrip("b#"))] + r.lstrip("b#").upper())) % 12
        nm = NAMES[pc] + ("m" if r[-1].islower() else "") + ("7" if i % 10 < d["ext"] * 10 else "")
        chords.append([round(t, 2), round(t + bar * per, 2), nm])
        t += bar * per
    secs, t = [], 0.0
    for s in g["form"]["sections"]:
        secs.append({"section": s["name"].lower(), "t0": t, "t1": t + s["bars"] * bar})
        t += s["bars"] * bar
    v, a, voc = g["emotion"]["valence"], g["emotion"]["arousal"], -22.0
    return {"title": g["name"], "duration": t, "key": NAMES[tonic] + ("m" if minor else ""), "meter": "4/4",
            "score_tempo": bpm,
            "groove": dict({"bpm": bpm, "grid_steps": 16,
                            "offbeat_position": g["feel"]["offbeat"] if offbeat is None else offbeat}, **grids),
            "harmony": {"loops": []}, "chords": chords, "sections": secs, "stats": {"v_mean": v, "a_mean": a},
            "trajectory": [{"t": i * 2.0, "v": v, "a": a} for i in range(30)],
            "meters": {"lufs": g["production"]["lufs"], "lra": sum(d["lra"]) / 2.0,
                       "bands": [x - 20 for x in d["bands"]]},
            "stem_levels": {"vocals": voc, "drums": voc + d["drums_vs_vocal"], "bass": voc + d["bass_vs_vocal"]},
            "tags": [{"t": 0, "tags": [{"label": "Music", "score": 0.8}] +
                      [{"label": lab, "score": 0.15} for lab in d["hears"]]}]}


def strings(v):
    if isinstance(v, str):
        yield v
    elif isinstance(v, dict):
        for x in v.values():
            yield from strings(x)
    elif isinstance(v, list):
        for x in v:
            yield from strings(x)


class AtlasData(unittest.TestCase):
    def test_top_level(self):
        self.assertGreaterEqual(len(GENRES), 40)
        slugs = [g["slug"] for g in GENRES]
        self.assertEqual(len(slugs), len(set(slugs)), "duplicated slugs")
        self.assertEqual(len({g["name"] for g in GENRES}), len(GENRES), "duplicated names")
        fams = set(ATLAS["families"])
        for g in GENRES:
            self.assertIn(g["family"], fams, g["slug"])
            self.assertEqual(g["slug"], G.slugify(g["slug"]), g["slug"])
        for s in SOUTH_ASIAN + GLOBAL:
            self.assertIn(s, BY, "missing genre " + s)

    def test_every_field_present_and_filled(self):
        need = {"slug", "name", "family", "aka", "tags", "origin", "tempo", "meter", "feel", "steps", "grids", "variants",
                "harmony", "melody", "form", "instruments", "vocals", "lyrics", "production", "emotion", "prompt",
                "pitfalls", "fusions", "dna"}
        sub = {"feel": {"type", "offbeat", "steps_per_beat", "note"},
               "harmony": {"scales_or_ragas", "progressions", "chord_colour"},
               "form": {"sections", "note"}, "instruments": {"core", "colour"},
               "lyrics": {"themes", "structure", "language", "languages", "tips"},
               "production": {"lufs", "low_end", "width", "tone", "signature_fx"},
               "emotion": {"valence", "arousal", "words"},
               "dna": {"minor", "ext", "changes", "bands", "drums_vs_vocal", "bass_vs_vocal", "lra", "hears", "keys",
                       "template", "master"}}
        for g in GENRES:
            self.assertFalse(need - set(g), (g["slug"], need - set(g)))
            for k, keys in sub.items():
                self.assertFalse(keys - set(g[k]), (g["slug"], k, keys - set(g[k])))

            def walk(v, path):
                self.assertNotIn(v, (None, "", [], {}), "empty field %s" % path)
                if isinstance(v, dict):
                    for kk, x in v.items():
                        walk(x, path + "." + kk)
                elif isinstance(v, list):
                    for i, x in enumerate(v):
                        walk(x, "%s[%d]" % (path, i))
            for k in need - {"variants"}:
                walk(g[k], g["slug"] + "." + k)

    def test_tempo_meter_feel(self):
        for g in GENRES:
            lo, hi, typ = g["tempo"]
            self.assertTrue(20 <= lo <= typ <= hi <= 320, (g["slug"], g["tempo"]))
            fe = g["feel"]
            self.assertIn(fe["type"], FEEL_TYPES, g["slug"])
            self.assertTrue(0.45 <= fe["offbeat"] <= 0.75, (g["slug"], fe["offbeat"]))
            if fe["type"] == "straight":
                self.assertLessEqual(fe["offbeat"], 0.53, g["slug"])
            if fe["type"] in ("shuffle", "triplet"):
                self.assertGreaterEqual(fe["offbeat"], 0.6, g["slug"])
            self.assertIn(fe["steps_per_beat"], (1, 2, 3, 4), g["slug"])
            if g["steps"] != 16 or fe["steps_per_beat"] != 4:
                self.assertGreater(len(fe["note"]), 60, "explain the cycle in feel.note: " + g["slug"])

    def test_grids(self):
        for g in GENRES:
            pats = G.patterns(g)
            self.assertEqual(len(pats), 1 + len(g["variants"]))
            for p in pats:
                self.assertTrue(p["name"], g["slug"])
                self.assertEqual(set(p["grids"]), set(ROWS), (g["slug"], p["name"]))
                for row in ROWS:
                    v = p["grids"][row]
                    self.assertEqual(len(v), p["steps"], (g["slug"], p["name"], row))
                    self.assertTrue(all(isinstance(x, (int, float)) and 0 <= x <= 1 for x in v), (g["slug"], row))
                self.assertTrue(any(any(v) for v in p["grids"].values()), (g["slug"], p["name"]))
        names = [(g["slug"], v["name"]) for g in GENRES for v in g["variants"]]
        self.assertEqual(len(names), len(set(names)))
        self.assertGreaterEqual(sum(1 for g in GENRES if g["variants"]), 40, "named variants where genres have them")

    def test_harmony_form_and_classical(self):
        for g in GENRES:
            self.assertTrue(G.roman_hist_of_progressions(g["harmony"]["progressions"]), g["slug"])
            for p in g["harmony"]["progressions"]:
                self.assertTrue(p["roman"] and p["note"], g["slug"])
            for s in g["form"]["sections"]:
                self.assertIn(s["name"], G.SECTION_TAGS, (g["slug"], s))
                self.assertTrue(s["label"] and 0 < s["bars"] <= 64, (g["slug"], s))
        for slug in ("khayal", "dhrupad", "thumri", "hindustani-instrumental", "carnatic-kriti", "carnatic-tillana"):
            g = BY[slug]
            ragas = g["harmony"]["scales_or_ragas"]
            self.assertTrue(all(re.search(r"\b[b#]?[1-7]\b", r) for r in ragas), "scale degrees for every raga: " + slug)
            self.assertTrue(re.search(r"\(\d+\)", g["meter"]), "tala with its cycle: " + slug)
            self.assertTrue(re.search(r"matra|tala|beat", g["feel"]["note"], re.I), slug)
            self.assertGreaterEqual(len(g["form"]["sections"]), 5, slug)

    def test_emotion_prompt_dna(self):
        for g in GENRES:
            e = g["emotion"]
            self.assertTrue(-1 <= e["valence"] <= 1 and -1 <= e["arousal"] <= 1, g["slug"])
            self.assertFalse(set(e["words"]) - WORDS, (g["slug"], set(e["words"]) - WORDS))
            p = g["prompt"]
            self.assertTrue("{language}" in p or p.startswith("instrumental"), g["slug"])
            self.assertRegex(p, r"\b\d{2,3} BPM\b", g["slug"])
            self.assertLess(len(p), 400, g["slug"])
            d = g["dna"]
            self.assertTrue(0 <= d["minor"] <= 1 and 0 <= d["ext"] <= 1 and 0 <= d["changes"] <= 8, g["slug"])
            self.assertEqual(len(d["bands"]), 7)
            self.assertEqual(d["bands"][3], 0, "bands are relative to the Mid band: " + g["slug"])
            self.assertTrue(d["lra"][0] < d["lra"][1], g["slug"])
            self.assertTrue(-24 <= g["production"]["lufs"] <= -5, g["slug"])
            self.assertIn(d["template"], G.TEMPLATES, g["slug"])
            self.assertIn(d["master"], G.MASTERS, g["slug"])
            self.assertTrue(all(G.parse_key(k) for k in d["keys"]), g["slug"])
            for f in g["fusions"]:
                self.assertIn(f["with"], BY, (g["slug"], f))
                self.assertNotEqual(f["with"], g["slug"])
                self.assertTrue(f["how"])

    def test_no_real_names(self):
        text = "\n".join(s.lower() for s in strings(ATLAS))
        for n in REAL_NAMES:
            self.assertIsNone(re.search(r"\b%s\b" % re.escape(n), text), "real name in the atlas: " + n)


class Helpers(unittest.TestCase):
    def test_chords_and_numerals(self):
        self.assertEqual(G.parse_chord("F#m7/A"), (6, "min", True))
        self.assertEqual(G.parse_chord("Bb"), (10, "maj", False))
        self.assertIsNone(G.parse_chord("N"))
        self.assertEqual(G.parse_key("Bm"), (11, True))
        self.assertEqual(G.parse_key("C# minor"), (1, True))
        self.assertEqual(G.parse_key("Eb major"), (3, False))
        self.assertEqual([G.roman_of(11, c) for c in ("Bm", "G", "Em", "F#")], ["i", "bVI", "iv", "V"])
        self.assertEqual([G.parse_roman(t) for t in ("bVImaj7", "iiø7", "I5", "#IV", "bV", "drone")],
                         ["bVI", "ii", "I", "#IV", "#IV", None])
        h = G.roman_hist_of_progressions([{"roman": "i – bVI – iv – V"}, {"roman": "I (drone)"}])
        self.assertAlmostEqual(sum(h.values()), 1.0)
        self.assertAlmostEqual(h["I"], 0.5)

    def test_grid_similarity(self):
        four = [1, 0, 0, 0] * 4
        meas = [0.15 + 0.85 * x for x in four]
        self.assertGreater(G.grid_sim(meas, four), 0.97)
        shifted = meas[4:] + meas[:4]
        self.assertAlmostEqual(G.grid_sim(shifted, four), G.grid_sim(meas, four))     # beat phase does not matter
        offbeat = [0, 0, 1, 0] * 4
        self.assertLess(G.grid_sim(meas, offbeat), 0.75)
        self.assertIsNone(G.grid_sim(meas, [1, 0, 0] * 4))

    def test_sections_and_form(self):
        self.assertEqual([G.section_tag(s) for s in ("intro", "tappa 1", "hook", "Pre-chorus", "alap", "outro")],
                         ["Intro", "Verse", "Hook", "Pre-Chorus", "Intro", "Outro"])
        a = [("Intro", 8), ("Verse", 16), ("Chorus", 8), ("Outro", 4)]
        self.assertEqual(G.form_sim(a, a), (1.0, 1.0))
        o, ln = G.form_sim(a, [("Verse", 72)])
        self.assertLess(o, 0.6)
        self.assertLess(ln, 1.0)


class Scoring(unittest.TestCase):
    def test_every_genre_classifies_as_itself(self):
        for g in GENRES:
            top = G.classify_features(G.features(synth(g)), 3)
            self.assertEqual(top[0]["slug"], g["slug"], (g["slug"], [(x["slug"], x["score"]) for x in top]))
            self.assertTrue(top[0]["why"])

    def test_noisy_analyses_stay_in_top3(self):
        rng = random.Random(7)
        for g in GENRES:
            a = synth(g)
            a["groove"]["bpm"] *= rng.uniform(0.95, 1.05)
            a["meters"]["bands"] = [x + rng.uniform(-3, 3) for x in a["meters"]["bands"]]
            a["stats"]["v_mean"] += rng.uniform(-0.15, 0.15)
            a["tags"][0]["tags"] = a["tags"][0]["tags"][:2]
            top = [x["slug"] for x in G.classify_features(G.features(a), 3)]
            self.assertIn(g["slug"], top, g["slug"])

    def test_match_self_and_parts(self):
        for g in GENRES:
            m = G.match_features(G.features(synth(g)), G.target_from_genre(g))
            self.assertEqual(set(m["parts"]), set(G.PARTS))
            self.assertGreaterEqual(m["score"], 88, (g["slug"], {k: v["score"] for k, v in m["parts"].items()}))
            for k, v in m["parts"].items():
                self.assertTrue(v["score"] is None or 0 <= v["score"] <= 100, (g["slug"], k))
                self.assertTrue(v["note"])

    def test_advice_names_the_fix(self):
        g = BY["punjabi-afro-fusion"]
        far = synth(BY["trap"], bpm=140, offbeat=0.5)
        m = G.match_features(G.features(far), G.target_from_genre(g))
        self.assertLess(m["score"], 60)
        parts = {a["part"] for a in m["advice"]}
        self.assertTrue({"tempo", "swing", "groove"} <= parts, parts)
        txt = " ".join(a["text"] for a in m["advice"])
        self.assertIn("94 BPM", txt)
        self.assertIn("genre:punjabi-afro-fusion", txt)
        self.assertLess(m["parts"]["tempo"]["score"], 40)
        near = G.match_features(G.features(synth(g, bpm=95)), G.target_from_genre(g))
        self.assertEqual([a for a in near["advice"] if a["part"] in ("tempo", "swing", "groove")], [])

    def test_half_time_counts(self):
        g = BY["trap"]
        full = G.score_tempo({"bpm": 140}, G.target_from_genre(g))[0]
        half = G.score_tempo({"bpm": 70}, G.target_from_genre(g))[0]
        off = G.score_tempo({"bpm": 100}, G.target_from_genre(g))[0]
        self.assertGreater(full, half)
        self.assertGreater(half, 0.8)
        self.assertLess(off, 0.3)

    def test_tala_has_no_grid_score(self):
        m = G.match_features(G.features(synth(BY["dhrupad"])), G.target_from_genre(BY["dhrupad"]))
        self.assertIsNone(m["parts"]["groove"]["score"])
        self.assertIn("cycle", m["parts"]["groove"]["note"])

    def test_missing_measures_are_skipped(self):
        a = synth(BY["house"])
        a["chords"], a["stem_levels"], a["tags"] = [], {}, []
        m = G.match_features(G.features(a), G.target_from_genre(BY["house"]))
        self.assertIsNone(m["parts"]["harmony"]["score"])
        self.assertIsNone(m["parts"]["balance"]["score"])
        self.assertGreater(m["score"], 85)
        self.assertEqual(G.classify_features(G.features(a), 1)[0]["slug"], "house")


class Endpoints(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.old = (G.SONGS, G.PROFILES, G.OUT, G.S)
        G.S, G.OUT = None, self.tmp
        G.SONGS = os.path.join(self.tmp, "songs")
        G.PROFILES = os.path.join(self.tmp, "profiles")
        for i, slug in enumerate(["punjabi-afro-fusion", "punjabi-afro-fusion", "afro-house"]):
            d = os.path.join(G.SONGS, "song%d" % i)
            os.makedirs(d)
            a = synth(BY[slug], bpm=92 + i if i < 2 else None)
            with open(os.path.join(d, "analysis.json"), "w") as f:
                json.dump(a, f)
            with open(os.path.join(d, "meta.json"), "w") as f:
                json.dump({"title": "Song %d" % i}, f)

    def tearDown(self):
        G.SONGS, G.PROFILES, G.OUT, G.S = self.old
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_genres_search_and_entry(self):
        r = G.GET["genres"]({})
        self.assertEqual(len(r["genres"]), len(GENRES))
        self.assertEqual(r["families"], ATLAS["families"])
        self.assertEqual(set(r["genres"][0]), {"slug", "name", "family", "tempo", "meter", "emotion", "tags"})
        q = [g["slug"] for g in G.GET["genres"]({"q": "dhol"})["genres"]]
        self.assertIn("bhangra", q)
        self.assertEqual({g["family"] for g in G.GET["genres"]({"family": "Punjabi"})["genres"]}, {"Punjabi"})
        self.assertEqual(G.GET["genres"]({"q": "zzzz"})["genres"], [])
        e = G.GET["genre"]({"slug": "Bhangra"})
        self.assertEqual(e["slug"], "bhangra")
        self.assertEqual(len(e["patterns"]), 1 + len(e["variants"]))
        self.assertRaises(ValueError, G.GET["genre"], {"slug": "nope"})

    def test_profile_build_match_suggest_delete(self):
        self.assertEqual(G.GET["profiles"]({}), {"profiles": []})
        self.assertRaises(ValueError, G.POST["profile-build"], {"name": "", "songs": ["song0"]})
        self.assertRaises(ValueError, G.POST["profile-build"], {"name": "x", "songs": ["song0", "missing"]})
        self.assertRaises(ValueError, G.POST["profile-build"], {"name": "x", "songs": ["song0"], "genre": "nope"})
        r = G.POST["profile-build"]({"name": "Dusk sound", "songs": ["song0", "song1"], "genre": "punjabi-afro-fusion"})
        self.assertEqual(r["profile"], "dusk-sound")
        p = G.load_profile("dusk-sound")
        for k in ("tempo", "swing", "grids", "harmony", "tonal_balance", "stem_balance", "loudness", "emotion", "form",
                  "tags", "summary"):
            self.assertIn(k, p)
        self.assertEqual(len(p["grids"]["kick"]), 16)
        self.assertEqual(p["harmony"]["loops"], [])
        self.assertTrue(p["emotion"]["path"])
        ps = G.GET["profiles"]({})["profiles"]
        self.assertEqual([x["slug"] for x in ps], ["dusk-sound"])
        self.assertEqual(ps[0]["songs"], ["song0", "song1"])
        near = G.GET["match"]({"song": "song1", "profile": "dusk-sound"})
        far = G.GET["match"]({"song": "song2", "profile": "dusk-sound"})
        self.assertGreater(near["score"], far["score"])
        self.assertGreater(near["score"], 85)
        s = G.GET["suggest"]({"profile": "dusk-sound", "language": "Punjabi"})
        self.assertTrue(s["style"].startswith("Punjabi"))
        self.assertIn("%d BPM" % s["bpm"], s["style"])
        self.assertTrue(s["structure"] and s["lyric_tips"])
        self.assertEqual(G.POST["profile-delete"]({"profile": "dusk-sound"}), {"ok": True})
        self.assertRaises(ValueError, G.POST["profile-delete"], {"profile": "dusk-sound"})
        self.assertRaises(ValueError, G.GET["match"], {"song": "song0", "profile": "dusk-sound"})

    def test_match_classify_suggest_genre(self):
        m = G.GET["match"]({"song": "song0", "genre": "punjabi-afro-fusion"})
        self.assertEqual(set(m["parts"]), set(G.PARTS))
        self.assertRaises(ValueError, G.GET["match"], {"song": "song0"})
        self.assertRaises(ValueError, G.GET["match"], {"song": "nosuch", "genre": "house"})
        self.assertRaises(ValueError, G.GET["match"], {"song": "../x", "genre": "house"})
        c = G.GET["classify"]({"song": "song2"})
        self.assertEqual(c["top"][0]["slug"], "afro-house")
        self.assertIn(c["confidence"], ("high", "medium", "low"))
        s = G.GET["suggest"]({"genre": "qawwali", "topic": "the beloved's door", "language": "Urdu"})
        for k in ("style", "bpm", "keys", "structure", "lyric_tips", "template", "master_preset"):
            self.assertIn(k, s)
        self.assertTrue(s["style"].startswith("Urdu,"))
        self.assertNotIn("{language}", s["style"])
        self.assertIn("beloved", s["lyric_tips"][0])
        inst = G.GET["suggest"]({"genre": "ambient"})
        self.assertNotIn("{language}", inst["style"])

    def test_listen_genre_is_added(self):
        with open(os.path.join(G.SONGS, "song0", "listen.json"), "w") as f:
            json.dump({"genre": {"primary": "Afro House", "sub": [], "fusion": []}}, f)
        top = G.GET["classify"]({"song": "song0"})["top"]
        self.assertEqual(top[-1]["source"], "listen")
        self.assertEqual(top[-1]["slug"], "afro-house")

    def test_listen_genre_matches_whole_words(self):
        """'Rap' used to be shown (and scored) as Trap, and a label in another script as the atlas's first genre."""
        for label, slug in (("Rap", None), ("भजन", None), ("Go", None), ("Hard Rock", "rock"), ("Hip-Hop", "desi-hip-hop")):
            with open(os.path.join(G.SONGS, "song0", "listen.json"), "w") as f:
                json.dump({"genre": {"primary": label, "sub": []}}, f)
            self.assertEqual(G.GET["classify"]({"song": "song0"})["top"][-1]["slug"], slug, label)

    def test_profile_names_in_other_scripts(self):
        """They could not be saved at all, or two of them ('हिंदी 2', 'ਪੰਜਾਬੀ 2') silently overwrote each other."""
        names = ["पंजाबी", "हिंदी 2", "ਪੰਜਾਬੀ 2", "Dusk 2"]
        slugs = [G.POST["profile-build"]({"name": n, "songs": ["song0"]})["profile"] for n in names]
        self.assertEqual(len(set(slugs)), 4)
        self.assertEqual(slugs[3], "dusk-2")
        self.assertEqual([G.load_profile(x)["name"] for x in slugs], names)
        self.assertEqual(G.POST["profile-build"]({"name": names[0], "songs": ["song1"]})["profile"], slugs[0])
        self.assertEqual(G.POST["profile-delete"]({"profile": slugs[1]}), {"ok": True})
        self.assertEqual(len(G.GET["profiles"]({})["profiles"]), 3)

    def measures(self, sid, change):
        path = os.path.join(G.SONGS, sid, "analysis.json")
        with open(path) as f:
            a = json.load(f)
        change(a)
        with open(path, "w") as f:
            json.dump(a, f)

    def test_songs_with_missing_meters(self):
        self.measures("song0", lambda a: a["meters"].update(bands=[-20, -20, -20, -20, -30, -40, None]))
        m = G.GET["match"]({"song": "song0", "genre": "bhangra"})          # an empty band (nothing above 6 kHz)
        self.assertIsNone(m["parts"]["tone"]["score"])
        self.measures("song1", lambda a: a.update(trajectory=[], stats={}))
        G.POST["profile-build"]({"name": "noemo", "songs": ["song1"]})
        self.assertGreater(G.GET["match"]({"song": "song2", "profile": "noemo"})["score"], 0)
        self.measures("song2", lambda a: a["meters"].update(lufs=None, lra=None))
        with self.assertRaisesRegex(ValueError, "no loudness measured"):
            G.POST["profile-build"]({"name": "silent", "songs": ["song2"]})

    def test_caps_files_kit_templates(self):
        c = G.CAPS()
        self.assertTrue(c["installed"])
        self.assertEqual(c["genres"], len(GENRES))
        self.assertIn("license", c)
        self.assertIn("profiles", G.FILES)
        ts = G.kit_templates()
        self.assertEqual(len(ts), sum(1 + len(g["variants"]) for g in GENRES))
        self.assertEqual(len({t["id"] for t in ts}), len(ts))
        for t in ts:
            self.assertTrue(all(len(v) == t["steps"] for v in t["grids"].values()), t["id"])
            self.assertIn("kick", t["grids"])


if __name__ == "__main__":
    unittest.main()
