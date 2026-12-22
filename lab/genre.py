"""Genre atlas and DNA profiles: browse lab/data/genres.json, score a song against a genre or a profile built from your
own songs, guess a song's genre from its analysis, and prefill Create. No model: everything works from analysis.json
(tools/analyze_track.py) and the editorial atlas.

Scoring compares nine parts, each 0..1 (shown 0-100):
  tempo     the song's BPM against the target range (half / double time allowed at a small cost)
  swing     groove.offbeat_position against feel.offbeat (0.5 straight, 0.667 triplet), as tools/groove_match.py
  groove    the measured 16-step kick / snare / hat / bass grids against the genre's grids (best variant, best beat phase)
  harmony   minor tonic, chord colour (7ths, 9ths, sus), chord changes per bar, and the chords as Roman numerals
            against the genre's progressions
  tone      the seven-band tonal balance relative to the Mid band (dna.bands)
  balance   drum and bass stems against the vocal stem, in dB
  loudness  integrated LUFS and loudness range
  emotion   mean valence / arousal on emotion.py's -1..1 scales (and the path shape, against a profile)
  form      section order and song length in bars
classify adds what the audio tagger heard (dna.hears) and ranks every genre.
"""
import json, math, os, re, time, zlib

S = None
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DATA = os.path.join(HERE, "data", "genres.json")
OUT = os.path.join(ROOT, "outputs")
SONGS = os.path.join(OUT, "songs")
PROFILES = os.path.join(OUT, "profiles")

PARTS = ("tempo", "swing", "groove", "harmony", "tone", "balance", "loudness", "emotion", "form")
MATCH_W = {"tempo": 1.0, "swing": 1.0, "groove": 1.5, "harmony": 1.0, "tone": 1.0, "balance": 0.75, "loudness": 0.5,
           "emotion": 1.0, "form": 0.5}
# classify leans on what separates genres in this library: tempo, groove, what the tagger hears, then harmony and tone.
# Loudness and balance are mostly mastering choices, form is mostly the studio's own templates: kept light.
CLASSIFY_W = {"tempo": 1.6, "swing": 1.0, "groove": 1.6, "harmony": 0.8, "tone": 0.8, "balance": 0.4, "loudness": 0.2,
              "emotion": 0.8, "form": 0.2, "tags": 2.4}
BAND_NAMES = ["Sub", "Bass", "Low-mid", "Mid", "Presence", "Brilliance", "Air"]
BAND_HZ = ["below 60 Hz", "60-250 Hz", "250-500 Hz", "500 Hz-2 kHz", "2-4 kHz", "4-8 kHz", "above 8 kHz"]
GRID_MAP = (("kick", "kick"), ("snare", "snare/clap"), ("hat", "hats/shaker"), ("bass", "bass"))   # atlas row, analysis row
GRID_W = {"kick": 1.5, "snare": 1.0, "hat": 1.0, "bass": 1.5}
GENERIC_TAGS = {"Music", "Musical instrument", "Speech", "Silence", "Inside, small room", "Sound effect"}
SECTION_TAGS = ["Intro", "Verse", "Pre-Chorus", "Chorus", "Hook", "Bridge", "Drop", "Build", "Breakdown", "Solo",
                "Interlude", "Outro"]
TEMPLATES = ("pop", "hiphop", "edm", "edmi", "rock", "ballad", "folk", "devo", "cine", "instr")   # web/data.js
MASTERS = ("streaming", "loud", "warm", "club", "transparent", "cinematic")                       # audiolab.PRESETS


def register(studio):
    global S, OUT, SONGS, PROFILES
    S = studio
    OUT = getattr(S, "OUT", OUT)
    SONGS = getattr(S, "SONGS", SONGS)
    PROFILES = os.path.join(OUT, "profiles")
    FILES["profiles"] = PROFILES


# ------------------------------------------------------------------------------------------------ data

_cache = {"mtime": None, "data": None}


def load_atlas(path=None):
    """the atlas dict {version, about, families, genres}; cached until the file changes"""
    p = path or DATA
    if path:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    mt = os.path.getmtime(p)
    if _cache["mtime"] != mt:
        with open(p, encoding="utf-8") as f:
            _cache["data"] = json.load(f)
        _cache["mtime"] = mt
    return _cache["data"]


def all_genres():
    return load_atlas()["genres"]


def slugify(s):
    return re.sub(r"[^a-z0-9]+", "-", str(s or "").lower()).strip("-")[:48]


def find_genre(key):
    """a genre by slug, name or aka (case and punctuation ignored); None when unknown"""
    want = slugify(key)
    if not want:
        return None
    gs = all_genres()
    for g in gs:
        if g["slug"] == want:
            return g
    for g in gs:
        if slugify(g["name"]) == want or want in [slugify(a) for a in g.get("aka", [])]:
            return g
    return None


def _need_genre(key):
    g = find_genre(key)
    if not g:
        raise ValueError("unknown genre: %s" % key)
    return g


def patterns(g):
    """the genre's main grids plus its named variants, each with its own cycle length and tempo"""
    spb = g["feel"].get("steps_per_beat", 4)
    out = [{"name": "Main", "note": g["feel"].get("note", ""), "steps": g.get("steps", 16), "steps_per_beat": spb,
            "tempo": g["tempo"], "grids": g["grids"]}]
    for v in g.get("variants", []):
        out.append({"name": v["name"], "note": v.get("note", ""), "steps": v.get("steps", g.get("steps", 16)),
                    "steps_per_beat": v.get("steps_per_beat", spb), "tempo": v.get("tempo") or g["tempo"],
                    "grids": v["grids"]})
    return out


# ------------------------------------------------------------------------------------------------ music helpers

PC = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
DEG = ["I", "bII", "II", "bIII", "III", "IV", "#IV", "V", "bVI", "VI", "bVII", "VII"]
NUMERAL = {"I": 0, "II": 2, "III": 4, "IV": 5, "V": 7, "VI": 9, "VII": 11}
EXT_RE = re.compile(r"(maj7|maj9|m7|m9|7|9|11|13|6|sus|add)")


def parse_chord(name):
    """'F#m7/A' -> (6, 'min', True); None for no-chord marks"""
    m = re.match(r"^([A-G])([#b]?)(.*)$", str(name or "").strip())
    if not m:
        return None
    pc = (PC[m.group(1)] + (1 if m.group(2) == "#" else -1 if m.group(2) == "b" else 0)) % 12
    rest = m.group(3).split("/")[0]
    if rest.startswith("dim") or rest.startswith("°") or "m7b5" in rest:
        q = "dim"
    elif rest.startswith("m") and not rest.startswith("maj"):
        q = "min"
    else:
        q = "maj"
    return pc, q, bool(EXT_RE.search(rest))


def parse_key(key):
    """'Bm' / 'B minor' / 'F#' -> (11, True); None when unreadable"""
    m = re.match(r"^\s*([A-G])([#b]?)\s*(m(?:in(?:or)?)?\b|maj(?:or)?\b|)?", str(key or ""))
    if not m:
        return None
    pc = (PC[m.group(1)] + (1 if m.group(2) == "#" else -1 if m.group(2) == "b" else 0)) % 12
    return pc, (m.group(3) or "").startswith("m") and not (m.group(3) or "").startswith("maj")


def roman_of(tonic, chord):
    """Roman numeral of a chord against a tonic pitch class (major-scale numerals with explicit flats)"""
    c = parse_chord(chord)
    if not c:
        return None
    lab = DEG[(c[0] - tonic) % 12]
    return lab.lower() if c[1] in ("min", "dim") else lab


def parse_roman(tok):
    """'bVImaj7' -> 'bVI', 'iiø7' -> 'ii', 'I5' -> 'I'; None for words"""
    m = re.match(r"^([b#]?)(VII|VI|IV|V|III|II|I|vii|vi|iv|v|iii|ii|i)(.*)$", tok.strip())
    if not m:
        return None
    pc = (NUMERAL[m.group(2).upper()] + (1 if m.group(1) == "#" else -1 if m.group(1) == "b" else 0)) % 12
    lab = DEG[pc]
    return lab.lower() if m.group(2).islower() else lab


def roman_hist_of_progressions(progs):
    """weights of each numeral over a genre's listed progressions (each progression counts once)"""
    h = {}
    for p in progs:
        s = p["roman"] if isinstance(p, dict) else str(p)
        s = re.sub(r"\(.*?\)", "", s)
        toks = [parse_roman(t) for t in re.split(r"\s*[–\-|,]\s*|\s+", s) if t.strip()]
        toks = [t for t in toks if t]
        for t in toks:
            h[t] = h.get(t, 0.0) + 1.0 / len(toks)
    return _norm_hist(h)


def _norm_hist(h):
    s = sum(h.values())
    return {k: v / s for k, v in h.items()} if s else {}


def hist_cos(a, b):
    if not a or not b:
        return 0.0
    keys = set(a) | set(b)
    num = sum(a.get(k, 0) * b.get(k, 0) for k in keys)
    na = math.sqrt(sum(v * v for v in a.values()))
    nb = math.sqrt(sum(v * v for v in b.values()))
    return num / na / nb if na and nb else 0.0


def _cos(a, b):
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(x * x for x in b))
    return sum(x * y for x, y in zip(a, b)) / na / nb if na and nb else 0.0


def grid_sim(measured, template):
    """similarity 0..1 of a measured 16-step grid (relative onset strengths, never zero) to a template (velocities with
    rests). Half raw cosine, half cosine after removing the measured grid's noise floor, best phase over whole beats."""
    if not measured or not template or len(measured) != len(template):
        return None
    if max(template) <= 0:
        return 1.0 - min(1.0, sum(measured) / len(measured))          # template rests the whole bar
    srt = sorted(measured)
    floor = srt[len(srt) // 4]
    clean = [max(0.0, x - floor) for x in measured]
    best = 0.0
    for k in range(0, len(template), 4):
        t = template[k:] + template[:k]
        c = 0.5 * _cos(measured, t) + 0.5 * (_cos(clean, t) if max(clean) > 0 else 0.0)
        best = max(best, c)
    return best


def pattern_str(grid):
    return " ".join("X" if v >= 0.75 else "x" if v >= 0.35 else "." for v in grid)


def _clip(x, lo=0.0, hi=1.0):
    return max(lo, min(hi, x))


def _mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def _sd(xs):
    xs = [x for x in xs if x is not None]
    if len(xs) < 2:
        return 0.0
    m = sum(xs) / len(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))


def _r(x, n=2):
    return None if x is None else round(x, n)


def section_tag(name):
    n = str(name or "").lower()
    if "pre" in n and ("chorus" in n or "hook" in n):
        return "Pre-Chorus"
    for words, tag in ((("chorus", "refrain", "sthayi", "mukhda", "pallavi", "matla"), "Chorus"), (("hook",), "Hook"),
                       (("drop",), "Drop"), (("build", "riser"), "Build"), (("breakdown",), "Breakdown"),
                       (("bridge", "middle 8", "laggi"), "Bridge"), (("solo", "taan"), "Solo"),
                       (("intro", "alap", "alaap", "prelude"), "Intro"), (("outro", "coda", "end", "tihai"), "Outro"),
                       (("interlude", "instrumental", "break"), "Interlude"),
                       (("verse", "tappa", "antara", "stanza", "charanam", "couplet", "anupallavi", "rap"), "Verse")):
        if any(w in n for w in words):
            return tag
    return "Verse"


FORM_CLASS = {"Intro": "I", "Verse": "V", "Pre-Chorus": "B", "Chorus": "C", "Hook": "C", "Drop": "C", "Bridge": "B",
              "Build": "B", "Breakdown": "X", "Solo": "X", "Interlude": "X", "Outro": "O"}


def _collapse(seq):
    out = []
    for s in seq:
        if not out or out[-1] != s:
            out.append(s)
    return out


def _lcs(a, b):
    m = [[0] * (len(b) + 1) for _ in range(len(a) + 1)]
    for i in range(len(a)):
        for j in range(len(b)):
            m[i + 1][j + 1] = m[i][j] + 1 if a[i] == b[j] else max(m[i][j + 1], m[i + 1][j])
    return m[-1][-1]


def form_sim(a, b):
    """a, b: [(tag, bars)] -> (order similarity, length similarity)"""
    ca = _collapse([FORM_CLASS.get(t, "V") for t, _ in a])
    cb = _collapse([FORM_CLASS.get(t, "V") for t, _ in b])
    order = 2.0 * _lcs(ca, cb) / (len(ca) + len(cb)) if ca and cb else 0.0
    la, lb = sum(x for _, x in a), sum(x for _, x in b)
    length = _clip(1 - abs(math.log(la / lb)) / math.log(2)) if la > 0 and lb > 0 else 0.0
    return order, length


# ------------------------------------------------------------------------------------------------ song features

def _song_path(sid):
    sid = str(sid or "").strip()
    if not sid:
        raise ValueError("choose a song")
    if sid.startswith("analysis:"):
        return os.path.join(OUT, "analysis", os.path.basename(sid[9:]), "analysis.json")
    if not re.fullmatch(r"[0-9A-Za-z_-]+", sid):
        raise ValueError("bad song id")
    d = S.song_dir(sid) if S else os.path.join(SONGS, sid)
    return os.path.join(d, "analysis.json")


def load_analysis(sid):
    p = _song_path(sid)
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (IOError, OSError, ValueError):
        raise ValueError("song %s has no analysis yet: run Analyze emotion first" % sid)


def _song_meta(sid):
    try:
        with open(os.path.join(SONGS, os.path.basename(sid), "meta.json"), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _tag_means(a):
    tot, n = {}, 0
    for w in a.get("tags") or []:
        n += 1
        for t in w.get("tags", []):
            tot[t["label"]] = tot.get(t["label"], 0.0) + float(t.get("score") or 0)
    return {k: v / n for k, v in tot.items()} if n else {}


def resample_path(traj, n=24):
    """an emotion trajectory [{t, v, a}] -> n points [t 0..1, v, a] (mean of each window)"""
    pts = [p for p in traj or [] if p.get("v") is not None and p.get("a") is not None]
    if len(pts) < 2:
        return []
    t0, t1 = pts[0]["t"], pts[-1]["t"]
    span = (t1 - t0) or 1.0
    out = []
    for i in range(n):
        lo, hi = t0 + span * i / n, t0 + span * (i + 1) / n
        w = [p for p in pts if lo <= p["t"] <= hi] or [min(pts, key=lambda p: abs(p["t"] - (lo + hi) / 2))]
        out.append([round((i + 0.5) / n, 3), round(_mean([p["v"] for p in w]), 3), round(_mean([p["a"] for p in w]), 3)])
    return out


def features(a):
    """everything the scorers need, from one analysis.json dict"""
    g = a.get("groove") or {}
    bpm = g.get("bpm") or a.get("score_tempo")
    f = {"title": a.get("title"), "duration": a.get("duration"), "bpm": bpm, "meter": g.get("meter") or a.get("meter"),
         "offbeat": g.get("offbeat_position"), "grids": {}}
    if g.get("grid_steps", 16) == 16:
        for row, key in GRID_MAP:
            grid = (g.get(key) or {}).get("grid")
            if isinstance(grid, list) and len(grid) == 16:
                f["grids"][row] = [float(x) for x in grid]
    # harmony: durations of each chord, read against the key's tonic
    chords = [c for c in a.get("chords") or [] if parse_chord(c[2])]
    key = parse_key(a.get("key"))
    if not key and chords:
        dur = {}
        for t0, t1, n in chords:
            dur[n] = dur.get(n, 0) + (t1 - t0)
        top = parse_chord(max(dur, key=dur.get))
        key = (top[0], top[1] == "min")
    f["key"], f["minor"] = a.get("key"), (1.0 if key and key[1] else 0.0) if key else None
    if chords and key:
        total = sum(t1 - t0 for t0, t1, _ in chords) or 1.0
        f["ext"] = sum(t1 - t0 for t0, t1, n in chords if parse_chord(n)[2]) / total
        changes = sum(1 for i in range(1, len(chords)) if chords[i][2] != chords[i - 1][2])
        bars = total * (bpm or 100) / 240.0
        f["changes"] = changes / bars if bars else None
        h = {}
        for t0, t1, n in chords:
            r = roman_of(key[0], n)
            h[r] = h.get(r, 0.0) + (t1 - t0)
        f["roman"] = _norm_hist(h)
        f["loops"] = []
        for lp in (a.get("harmony") or {}).get("loops") or []:
            rs = [roman_of(key[0], c.strip()) for c in re.split(r"\s*[–-]\s*", lp.get("loop", ""))]
            if rs and all(rs):
                f["loops"].append({"roman": " – ".join(rs), "chords": lp.get("loop"), "count": lp.get("count", 1)})
    else:
        f.update({"ext": None, "changes": None, "roman": {}, "loops": []})
    m = a.get("meters") or {}
    b = m.get("bands")
    f["bands"] = [round(x - b[3], 1) for x in b] if isinstance(b, list) and len(b) == 7 and None not in b else None
    f["lufs"], f["lra"] = m.get("lufs"), m.get("lra")
    st = a.get("stem_levels") or {}
    v = st.get("vocals")
    f["vocal_db"] = v
    f["drums_vs_vocal"] = (st.get("drums") - v) if v is not None and st.get("drums") is not None else None
    f["bass_vs_vocal"] = (st.get("bass") - v) if v is not None and st.get("bass") is not None else None
    s = a.get("stats") or {}
    f["valence"], f["arousal"] = s.get("v_mean"), s.get("a_mean")
    f["path"] = resample_path(a.get("trajectory"))
    secs = []
    for x in a.get("sections") or []:
        bars = (x["t1"] - x["t0"]) * (bpm or 100) / 240.0
        if bars > 0.5:
            secs.append((section_tag(x.get("section")), round(bars, 1)))
    f["form"] = secs
    f["tags"] = _tag_means(a)
    return f


# ------------------------------------------------------------------------------------------------ targets

def target_from_genre(g):
    d, fe = g["dna"], g["feel"]
    compound = "/8" in g["meter"] or fe.get("steps_per_beat") == 3
    grids = []
    for p in patterns(g):
        if p["steps"] == 16 and p["steps_per_beat"] == 4:
            grids.append((p["name"], {k: p["grids"][k] for k, _ in GRID_MAP if k in p["grids"]}))
    return {"kind": "genre", "slug": g["slug"], "name": g["name"], "tempo": g["tempo"], "compound": compound,
            "offbeat": fe["offbeat"], "half_time": bool(fe.get("half_time")), "grids": grids,
            "minor": d["minor"], "ext": d["ext"], "changes": d["changes"],
            "roman": roman_hist_of_progressions(g["harmony"]["progressions"]),
            "progressions": [p["roman"] for p in g["harmony"]["progressions"]],
            "bands": d["bands"], "drums_vs_vocal": d["drums_vs_vocal"], "bass_vs_vocal": d["bass_vs_vocal"],
            "lufs": g["production"]["lufs"], "lra": d["lra"], "master": d.get("master"),
            "valence": g["emotion"]["valence"], "arousal": g["emotion"]["arousal"], "path": None,
            "form": [(s["name"], s["bars"]) for s in g["form"]["sections"]], "hears": d["hears"],
            "template": "genre:%s" % g["slug"] if grids else None,
            "steps_note": None if grids else "%s cycle of %d steps: not comparable with the 16-step 4/4 analysis grid"
                                             % (g["meter"], g.get("steps", 16))}


def target_from_profile(p):
    return {"kind": "profile", "slug": p["slug"], "name": p["name"], "tempo": p["tempo"]["range"], "compound": False,
            "offbeat": p["swing"]["offbeat"], "half_time": False,
            "grids": [("Profile", p["grids"])] if p.get("grids") else [],
            "minor": p["harmony"]["minor"], "ext": p["harmony"]["ext"], "changes": p["harmony"]["changes"],
            "roman": p["harmony"]["roman"], "progressions": [x["roman"] for x in p["harmony"]["loops"][:4]],
            "bands": p["tonal_balance"]["bands"], "drums_vs_vocal": p["stem_balance"]["drums_vs_vocal"],
            "bass_vs_vocal": p["stem_balance"]["bass_vs_vocal"], "lufs": p["loudness"]["lufs"],
            "lra": p["loudness"]["lra_range"], "master": None,
            "valence": p["emotion"]["valence"], "arousal": p["emotion"]["arousal"], "path": p["emotion"]["path"],
            "form": [(s["name"], s["bars"]) for s in p["form"]["sections"]], "hears": [t["label"] for t in p["tags"][:6]],
            "steps_note": None, "template": "song:%s" % p["songs"][0] if p.get("songs") else None}


# ------------------------------------------------------------------------------------------------ part scores

def score_tempo(f, t):
    lo, hi, typ = t["tempo"]
    b = f.get("bpm")
    if not b:
        return None, "no tempo measured", {}
    mults = [(1.0, 1.0), (2.0, 0.9), (0.5, 0.9)] + ([(1.5, 0.85), (2 / 3.0, 0.85), (3.0, 0.8)] if t["compound"] else [])
    best = (0.0, 1.0, b)
    for m, w in mults:
        x = b * m
        if lo <= x <= hi:
            edge = hi if x >= typ else lo
            s = 1 - 0.3 * abs(math.log(x / typ)) / (abs(math.log(edge / typ)) or 1)
        else:
            s = 0.7 * _clip(1 - min(abs(math.log(x / lo)), abs(math.log(x / hi))) / 0.12)
        if s * w > best[0]:
            best = (s * w, m, x)
    s, m, x = best
    how = "" if m == 1 else " (counted as %s time: %d BPM)" % ("double" if m > 1 else "half", round(x))
    return s, "%d BPM against %d-%d, usually %d%s" % (round(b), lo, hi, typ, how), {"got": round(b, 1), "want": typ,
                                                                                         "range": [lo, hi]}


def score_swing(f, t):
    o = f.get("offbeat")
    if o is None:
        return None, "no swing measured", {}
    s = _clip(1 - abs(o - t["offbeat"]) / 0.12)
    return s, "off-beat at %.2f against %.2f" % (o, t["offbeat"]), {"got": round(o, 3), "want": t["offbeat"]}


def score_groove(f, t):
    if not t["grids"]:
        return None, t.get("steps_note") or "no 16-step pattern to compare", {}
    if not f["grids"]:
        return None, "no step grid measured", {}
    best = None
    for name, gr in t["grids"]:
        rows = {}
        for row, _ in GRID_MAP:
            if row in gr and row in f["grids"]:
                rows[row] = grid_sim(f["grids"][row], gr[row])
        if not rows:
            continue
        s = sum(rows[k] * GRID_W[k] for k in rows) / sum(GRID_W[k] for k in rows)
        if best is None or s > best[0]:
            best = (s, name, rows, gr)
    if best is None:
        return None, "no comparable rows", {}
    s, name, rows, gr = best
    # raw cosine of these grids sits around 0.55 for unrelated patterns and 0.95 for the same one: stretch that
    sc = _clip((s - 0.55) / 0.38)
    return sc, "closest pattern: %s (%s)" % (name, ", ".join("%s %d" % (k, round(100 * v)) for k, v in rows.items())), \
        {"variant": name, "rows": {k: round(v, 2) for k, v in rows.items()},
         "want": {k: pattern_str(gr[k]) for k in rows}, "got": {k: pattern_str(f["grids"][k]) for k in rows}}


def score_harmony(f, t):
    if f.get("minor") is None or f.get("changes") is None:
        return None, "no chords detected", {}
    parts = {"minor": 1 - abs(f["minor"] - t["minor"]),
             "colour": _clip(1 - abs((f["ext"] or 0) - t["ext"]) / 0.5),
             "changes": _clip(1 - abs(f["changes"] - t["changes"]) / 1.5),
             "chords": hist_cos(f["roman"], t["roman"])}
    s = 0.25 * parts["minor"] + 0.15 * parts["colour"] + 0.2 * parts["changes"] + 0.4 * parts["chords"]
    top = sorted(f["roman"].items(), key=lambda kv: -kv[1])[:4]
    return s, "%s key, %.1f chord changes a bar, mostly %s" % ("minor" if f["minor"] else "major", f["changes"],
                                                                ", ".join(k for k, _ in top)), \
        {k: round(v, 2) for k, v in parts.items()}


def score_tone(f, t):
    if not f.get("bands"):
        return None, "no band meter", {}
    diff = [g - w for g, w in zip(f["bands"], t["bands"])]
    s = _clip(1 - sum(abs(x) for i, x in enumerate(diff) if i != 3) / 6 / 8)
    i = max((j for j in range(7) if j != 3), key=lambda j: abs(diff[j]))
    return s, "largest gap: %s %+.0f dB" % (BAND_NAMES[i], diff[i]), {"got": f["bands"], "want": t["bands"],
                                                                       "diff": [round(x, 1) for x in diff]}


def score_balance(f, t):
    if f.get("drums_vs_vocal") is None or f.get("vocal_db") is None or f["vocal_db"] < -45:
        return None, "no vocal stem level (instrumental, or stems not split)", {}
    dd = f["drums_vs_vocal"] - t["drums_vs_vocal"]
    bd = (f["bass_vs_vocal"] - t["bass_vs_vocal"]) if f.get("bass_vs_vocal") is not None else 0.0
    s = _clip(1 - (abs(dd) + abs(bd)) / 2 / 10)
    return s, "drums %+.0f dB, bass %+.0f dB against the vocal" % (f["drums_vs_vocal"], f["bass_vs_vocal"] or 0), \
        {"drums_diff": round(dd, 1), "bass_diff": round(bd, 1)}


def score_loudness(f, t):
    if f.get("lufs") is None:
        return None, "no loudness meter", {}
    sl = _clip(1 - abs(f["lufs"] - t["lufs"]) / 6)
    lo, hi = t["lra"]
    lra = f.get("lra")
    sr = 1.0 if lra is None or lo <= lra <= hi else _clip(1 - min(abs(lra - lo), abs(lra - hi)) / 6)
    return 0.6 * sl + 0.4 * sr, "%.1f LUFS (target %d), LRA %s (target %s-%s)" % (
        f["lufs"], t["lufs"], "?" if lra is None else "%.1f" % lra, lo, hi), {"lufs": round(sl, 2), "lra": round(sr, 2)}


def score_emotion(f, t):
    if f.get("valence") is None or t.get("valence") is None:
        return None, "no emotion path", {}
    d = math.hypot(f["valence"] - t["valence"], f["arousal"] - t["arousal"])
    s = _clip(1 - d / 0.6)
    extra = {"dv": round(f["valence"] - t["valence"], 2), "da": round(f["arousal"] - t["arousal"], 2)}
    if t.get("path") and f.get("path") and len(t["path"]) == len(f["path"]):
        rm = math.sqrt(sum((p[1] - q[1]) ** 2 + (p[2] - q[2]) ** 2 for p, q in zip(f["path"], t["path"])) / len(f["path"]))
        ps = _clip(1 - rm / 0.6)
        extra["path"] = round(ps, 2)
        s = 0.5 * s + 0.5 * ps
    return s, "valence %+.2f, arousal %+.2f against %+.2f, %+.2f" % (f["valence"], f["arousal"], t["valence"],
                                                                      t["arousal"]), extra


def score_form(f, t):
    if not f.get("form"):
        return None, "no sections", {}
    order, length = form_sim(f["form"], t["form"])
    return 0.6 * order + 0.4 * length, "%d sections, %d bars against %d sections, %d bars" % (
        len(f["form"]), sum(b for _, b in f["form"]), len(t["form"]), sum(b for _, b in t["form"])), \
        {"order": round(order, 2), "length": round(length, 2)}


def score_tags(f, t):
    tags = {k: v for k, v in f["tags"].items() if k not in GENERIC_TAGS}
    if not tags:
        return None, "no tagger output", {}
    top = sorted(tags.values(), reverse=True)[:12]
    mass = sum(top) or 1.0
    hit = sum(tags.get(l, 0.0) for l in t["hears"])
    heard = sorted([l for l in t["hears"] if tags.get(l, 0) >= 0.02], key=lambda l: -tags[l])
    return _clip(1.6 * hit / mass), ("hears " + ", ".join(heard[:3])) if heard else "the tagger hears none of its labels", \
        {"heard": heard}


SCORERS = {"tempo": score_tempo, "swing": score_swing, "groove": score_groove, "harmony": score_harmony,
           "tone": score_tone, "balance": score_balance, "loudness": score_loudness, "emotion": score_emotion,
           "form": score_form}


def score_parts(f, t, with_tags=False):
    out = {}
    for k, fn in SCORERS.items():
        s, note, extra = fn(f, t)
        out[k] = {"score": None if s is None else round(100 * s, 1), "note": note, **extra}
    if with_tags:
        s, note, extra = score_tags(f, t)
        out["tags"] = {"score": None if s is None else round(100 * s, 1), "note": note, **extra}
    return out


def total(parts, weights):
    num = sum(parts[k]["score"] * w for k, w in weights.items() if k in parts and parts[k]["score"] is not None)
    den = sum(w for k, w in weights.items() if k in parts and parts[k]["score"] is not None)
    return round(num / den, 1) if den else None


# ------------------------------------------------------------------------------------------------ advice

def _fmt_roman(progs):
    return "; ".join(progs[:2])


def advice(f, t, parts):
    out = []
    say = lambda part, text: out.append({"part": part, "text": text})
    nm = t["name"]
    p = parts
    if p["tempo"]["score"] is not None and p["tempo"]["score"] < 80:
        lo, hi, typ = t["tempo"]
        say("tempo", "Move the tempo toward %d BPM (%s sits at %d-%d; this song is at %d). Set it in Create, or regenerate "
                     "with the BPM in the style line." % (typ, nm, lo, hi, round(f["bpm"])))
    if p["swing"]["score"] is not None and p["swing"]["score"] < 80:
        o, w = f["offbeat"], t["offbeat"]
        if o < w:
            say("swing", "Swing the off-beats more: they land at %.2f of the beat, %s wants %.2f. In the groove tool set "
                         "swing to %d%%; in the style line describe the feel (\"light swing\", \"swung\", \"lilting\")." % (
                o, nm, w, round(100 * w)))
        else:
            say("swing", "Straighten the off-beats: they land at %.2f, %s wants %.2f. Use swing %d%% in the groove tool, "
                         "or ask for \"straight sixteenths\"." % (o, nm, w, round(100 * w)))
    g = p["groove"]
    if g["score"] is not None and g["score"] < 70:
        worst = min(g["rows"], key=g["rows"].get)
        tid = t.get("template") or "genre:%s" % t["slug"]
        say("groove", "The %s pattern is the furthest off: you play %s, %s plays %s (one bar, X = accent). Rebuild the "
                      "drums and bass with the groove tool on template %s%s." % (
                          worst, g["got"][worst], nm, g["want"][worst], tid,
                          "" if g["variant"] in ("Main", "Profile") else " (variant: %s)" % g["variant"]))
    h = p["harmony"]
    if h["score"] is not None and h["score"] < 75:
        if h.get("minor", 1) < 0.5:
            say("harmony", "%s usually sits in %s; this song is in %s. Try %s." % (
                nm, "a minor key" if t["minor"] >= 0.5 else "a major key", "minor" if f["minor"] else "major",
                _fmt_roman(t["progressions"])))
        if h.get("chords", 1) < 0.6:
            say("harmony", "The chord loop is unlike %s: typical loops are %s." % (nm, _fmt_roman(t["progressions"])))
        if h.get("changes", 1) < 0.6:
            say("harmony", "Change chords %s: %.1f a bar here, about %.1f in %s%s." % (
                "less often" if f["changes"] > t["changes"] else "more often", f["changes"], t["changes"], nm,
                " (a drone or pedal, mostly)" if t["changes"] < 0.3 else ""))
        if h.get("colour", 1) < 0.6:
            say("harmony", "%s: about %d%% of chords carry sevenths, ninths or suspensions, here %d%%." % (
                "Add colour" if t["ext"] > (f["ext"] or 0) else "Use plainer triads", round(100 * t["ext"]),
                round(100 * (f["ext"] or 0))))
    tn = p["tone"]
    if tn["score"] is not None and tn["score"] < 80:
        idx = sorted((j for j in range(7) if j != 3), key=lambda j: -abs(tn["diff"][j]))[:2]
        bits = ["%s (%s) %s by %d dB" % (BAND_NAMES[j], BAND_HZ[j], "down" if tn["diff"][j] > 0 else "up",
                                         abs(round(tn["diff"][j]))) for j in idx if abs(tn["diff"][j]) >= 2.5]
        if bits:
            say("tone", "Against the mids, bring " + " and ".join(bits) + " to sit like %s." % nm)
    b = p["balance"]
    if b["score"] is not None and b["score"] < 80:
        bits = []
        if abs(b["drums_diff"]) >= 2.5:
            bits.append("drums %s %d dB" % ("down" if b["drums_diff"] > 0 else "up", abs(round(b["drums_diff"]))))
        if abs(b["bass_diff"]) >= 2.5:
            bits.append("bass %s %d dB" % ("down" if b["bass_diff"] > 0 else "up", abs(round(b["bass_diff"]))))
        if bits:
            up = b["drums_diff"] <= -2.5 or b["bass_diff"] <= -2.5
            say("balance", "Against the vocal, move the " + " and the ".join(bits) + " in Remix." + (
                " Get there by lowering the vocal and the other stems rather than pushing these up, so the sum does "
                "not clip before mastering." if up else ""))
    lo = p["loudness"]
    if lo["score"] is not None and lo["score"] < 80:
        txt = "Master to about %d LUFS (now %.1f)" % (t["lufs"], f["lufs"])
        if t.get("master"):
            txt += " with the %s preset" % t["master"]
        if lo.get("lra", 1) < 1 and f.get("lra") is not None:
            txt += "; the loudness range is %.1f LU, %s expects %s-%s: %s" % (
                f["lra"], nm, t["lra"][0], t["lra"][1],
                "more contrast between sections" if f["lra"] < t["lra"][0] else "less contrast, or a firmer limiter")
        say("loudness", txt + ".")
    e = p["emotion"]
    if e["score"] is not None and e["score"] < 75:
        bits = []
        if abs(e["dv"]) >= 0.15:
            if e["dv"] < 0:
                bits.append("brighter (%smore top end, lighter lyric images)" % ("" if not f.get("minor") else
                                                                                "a major-key chorus or major IV, "))
            else:
                bits.append("darker (%ssofter highs, a lower register, longing in the words)" % (
                    "minor chords, " if f.get("minor") == 0 else "flat-six and flat-seven chords, "))
        if abs(e["da"]) >= 0.15:
            bits.append("more intense (denser drums, louder chorus, higher vocal range)" if e["da"] < 0 else
                        "calmer (fewer drum hits, more space, softer delivery)")
        if bits:
            say("emotion", "To feel like %s, make it %s. The Arc tool can push the arousal section by section." % (
                nm, " and ".join(bits)))
        elif e.get("path") is not None and e["path"] < 0.7:
            say("emotion", "The average mood is right but the shape is not: build and release where the profile does "
                           "(Arc → like a profile song).")
    fm = p["form"]
    if fm["score"] is not None and fm["score"] < 70:
        plan = " · ".join("%s %d" % (n, b) for n, b in t["form"])
        say("form", "%s is usually laid out as %s (%d bars); this song has %d bars in %d sections." % (
            nm, plan, sum(b for _, b in t["form"]), round(sum(b for _, b in f["form"])), len(f["form"])))
    return out


# ------------------------------------------------------------------------------------------------ endpoints

def get_genres(params):
    q = str(params.get("q") or "").strip().lower()
    fam = str(params.get("family") or "").strip().lower()
    atlas = load_atlas()
    rows = []
    for g in atlas["genres"]:
        if fam and g["family"].lower() != fam:
            continue
        if q:
            strong = " ".join([g["slug"], g["name"], g["family"]] + g["aka"] + g["tags"]).lower()
            weak = " ".join(g["instruments"]["core"] + g["instruments"]["colour"] + g["emotion"]["words"] +
                            [g["origin"], g["vocals"]] + g["harmony"]["scales_or_ragas"] + g["lyrics"]["themes"] +
                            g["lyrics"]["languages"]).lower()
            terms = q.split()
            if not all(t in strong or t in weak for t in terms):
                continue
            rank = sum(2 if t in strong else 1 for t in terms) + (3 if q in g["name"].lower() else 0)
        else:
            rank = 0
        rows.append((rank, {"slug": g["slug"], "name": g["name"], "family": g["family"], "tempo": g["tempo"],
                            "meter": g["meter"], "emotion": g["emotion"], "tags": g["tags"]}))
    if q:
        rows.sort(key=lambda r: -r[0])
    return {"genres": [r for _, r in rows], "families": atlas["families"]}


def get_genre(params):
    g = _need_genre(params.get("slug") or params.get("genre"))
    return dict(g, patterns=patterns(g))


def _profile_path(slug):
    s = slugify(slug)
    if not s:
        raise ValueError("choose a profile")
    return os.path.join(PROFILES, s + ".json")


def load_profile(slug):
    try:
        with open(_profile_path(slug), encoding="utf-8") as f:
            return json.load(f)
    except (IOError, OSError, ValueError):
        raise ValueError("unknown profile: %s" % slug)


def get_profiles(params):
    out = []
    if os.path.isdir(PROFILES):
        for fn in sorted(os.listdir(PROFILES)):
            if fn.endswith(".json"):
                try:
                    with open(os.path.join(PROFILES, fn), encoding="utf-8") as f:
                        p = json.load(f)
                    out.append({"slug": p["slug"], "name": p["name"], "songs": p["songs"], "created": p["created"],
                                "summary": p.get("summary", ""), "genre": p.get("genre")})
                except Exception:
                    continue
    out.sort(key=lambda p: -(p["created"] or 0))
    return {"profiles": out}


def _target(params):
    if params.get("profile"):
        return target_from_profile(load_profile(params["profile"]))
    if params.get("genre"):
        return target_from_genre(_need_genre(params["genre"]))
    raise ValueError("choose a genre or a profile to compare with")


def match_features(f, t):
    parts = score_parts(f, t)
    return {"score": total(parts, MATCH_W), "parts": parts, "advice": advice(f, t, parts),
            "target": {"kind": t["kind"], "slug": t["slug"], "name": t["name"]},
            "measured": {"bpm": _r(f["bpm"], 1), "offbeat": f["offbeat"], "key": f["key"], "lufs": f["lufs"],
                         "lra": f["lra"], "valence": f["valence"], "arousal": f["arousal"],
                         "loops": [x["roman"] for x in f.get("loops", [])[:3]]}}


def get_match(params):
    f = features(load_analysis(params.get("song")))
    return dict(match_features(f, _target(params)), song=params.get("song"))


def _why(parts):
    good = sorted([(k, v) for k, v in parts.items() if v["score"] is not None and v["score"] >= 70],
                  key=lambda kv: -kv[1]["score"] * CLASSIFY_W.get(kv[0], 0))
    bad = sorted([(k, v) for k, v in parts.items() if v["score"] is not None and v["score"] < 40],
                 key=lambda kv: kv[1]["score"] / max(0.01, CLASSIFY_W.get(kv[0], 0)))
    bits = ["%s: %s" % (k, v["note"]) for k, v in good[:3]]
    if bad:
        bits.append("but %s: %s" % (bad[0][0], bad[0][1]["note"]))
    return "; ".join(bits)


def classify_features(f, n=5):
    rows = []
    for g in all_genres():
        t = target_from_genre(g)
        parts = score_parts(f, t, with_tags=True)
        rows.append({"slug": g["slug"], "name": g["name"], "family": g["family"], "score": total(parts, CLASSIFY_W),
                     "why": _why(parts), "parts": {k: v["score"] for k, v in parts.items()}})
    rows.sort(key=lambda r: -(r["score"] or 0))
    return rows[:n]


def confidence(top):
    """high: a clear winner that fits well; low: the best fit is weak or several genres tie"""
    if not top or top[0]["score"] is None:
        return "low"
    s1 = top[0]["score"]
    s2 = top[1]["score"] if len(top) > 1 and top[1]["score"] is not None else 0
    if s1 >= 75 and s1 - s2 >= 8:
        return "high"
    if s1 >= 62 and s1 - s2 >= 4:
        return "medium"
    return "low"


def _listen_genre(sid):
    if not sid or sid.startswith("analysis:"):
        return None
    try:
        with open(os.path.join(SONGS, os.path.basename(sid), "listen.json"), encoding="utf-8") as fh:
            return (json.load(fh) or {}).get("genre")
    except Exception:
        return None


def get_classify(params):
    sid = params.get("song")
    f = features(load_analysis(sid))
    top = classify_features(f, int(params.get("n") or 5))
    lg = _listen_genre(sid)
    out = {"top": top, "measured": {"bpm": _r(f["bpm"], 1), "offbeat": f["offbeat"], "key": f["key"]},
           "confidence": confidence(top)}
    if lg and lg.get("primary"):
        names = [lg["primary"]] + list(lg.get("sub") or [])
        hit = None
        for nmx in names:
            want = "-%s-" % slugify(nmx)                    # whole words: "Rap" is not "Trap"
            hit = find_genre(nmx) or next((g for g in all_genres() if want != "--" and (
                want in "-%s-" % slugify(g["name"]) or "-%s-" % slugify(g["name"]) in want)), None)
            if hit:
                break
        entry = {"slug": hit["slug"] if hit else None, "name": hit["name"] if hit else lg["primary"], "score": None,
                 "source": "listen", "why": "the listening model calls it %s%s" % (
                     lg["primary"], (" (also " + ", ".join(lg.get("sub") or []) + ")") if lg.get("sub") else "")}
        if hit:
            entry["score"] = total(score_parts(f, target_from_genre(hit), with_tags=True), CLASSIFY_W)
        out["top"].append(entry)
        out["listen"] = lg
    return out


def build_profile(name, songs, genre=None):
    name = str(name or "").strip()
    if not name:
        raise ValueError("give the profile a name")
    if isinstance(songs, str):
        songs = [s for s in re.split(r"[,\s]+", songs) if s]
    songs = [str(s) for s in songs or []]
    if not songs:
        raise ValueError("choose at least one analysed song")
    g = _need_genre(genre) if genre else None
    feats, missing = [], []
    for sid in songs:
        try:
            feats.append((sid, features(load_analysis(sid))))
        except ValueError:
            missing.append(sid)
    if missing:
        raise ValueError("no analysis for: %s (analyse them first)" % ", ".join(missing))
    F = [f for _, f in feats]
    bpms = [f["bpm"] for f in F if f["bpm"]]
    offs = [f["offbeat"] for f in F if f["offbeat"] is not None]
    # a swing reading far from the rest is a measurement slip (the meter misses the beat): leave it out of the mean
    if len(offs) >= 3:
        med = sorted(offs)[len(offs) // 2]
        offs = [o for o in offs if abs(o - med) <= 0.1] or offs
    grids = {}
    for row, _ in GRID_MAP:
        rows = [f["grids"][row] for f in F if row in f["grids"]]
        if rows:
            grids[row] = [round(sum(r[i] for r in rows) / len(rows), 3) for i in range(16)]
    roman = {}
    for f in F:
        for k, v in (f.get("roman") or {}).items():
            roman[k] = roman.get(k, 0.0) + v
    loops = {}
    for f in F:
        for lp in f.get("loops") or []:
            loops[lp["roman"]] = loops.get(lp["roman"], 0) + lp["count"]
    lras = [f["lra"] for f in F if f["lra"] is not None]
    if not lras:
        raise ValueError("no loudness measured in: %s (silent songs, or an old analysis: analyse them again)" % ", ".join(songs))
    bands = [f["bands"] for f in F if f["bands"]]
    paths = [f["path"] for f in F if f["path"]]
    tags = {}
    for f in F:
        for k, v in f["tags"].items():
            if k not in GENERIC_TAGS:
                tags[k] = tags.get(k, 0.0) + v / len(F)
    # form: the song whose section order is closest to all the others (the medoid)
    forms = [(sid, f["form"]) for sid, f in feats if f["form"]]
    medoid = max(forms, key=lambda sf: sum(sum(form_sim(sf[1], o[1])) for o in forms)) if forms else (None, [])
    keys = {}
    for f in F:
        if f["key"]:
            keys[f["key"]] = keys.get(f["key"], 0) + 1
    slug = slugify(name)
    if re.search(r"[^\W\d_a-zA-Z]", name):             # a name in another script leaves little or nothing in the slug
        slug = ("%s-%08x" % (slug[:39], zlib.crc32(name.encode("utf-8")))).strip("-")
    p = {"slug": slug, "name": name, "created": time.time(), "genre": g["slug"] if g else None,
         "songs": songs, "titles": {sid: (_song_meta(sid).get("title") or f["title"]) for sid, f in feats},
         "tempo": {"range": [math.floor(min(bpms)) - 2, math.ceil(max(bpms)) + 2, round(_mean(bpms))] if bpms else
                   (g["tempo"] if g else [80, 120, 100]), "mean": _r(_mean(bpms), 1), "sd": _r(_sd(bpms), 1)},
         "swing": {"offbeat": _r(_mean(offs), 3) if offs else (g["feel"]["offbeat"] if g else 0.5), "sd": _r(_sd(offs), 3)},
         "grids": grids,
         "grid_patterns": {k: pattern_str(v) for k, v in grids.items()},
         "harmony": {"minor": _r(_mean([f["minor"] for f in F]), 2) if any(f["minor"] is not None for f in F) else 0.5,
                     "ext": _r(_mean([f["ext"] for f in F]) or 0.0, 2),
                     "changes": _r(_mean([f["changes"] for f in F]) or 0.0, 2),
                     "roman": {k: round(v, 3) for k, v in _norm_hist(roman).items()},
                     "loops": [{"roman": k, "count": v} for k, v in sorted(loops.items(), key=lambda kv: -kv[1])[:6]],
                     "keys": [k for k, _ in sorted(keys.items(), key=lambda kv: -kv[1])]},
         "tonal_balance": {"bands": [round(sum(b[i] for b in bands) / len(bands), 1) for i in range(7)] if bands else
                           [0] * 7, "sd": [round(_sd([b[i] for b in bands]), 1) for i in range(7)] if bands else [0] * 7,
                           "names": BAND_NAMES},
         "stem_balance": {"drums_vs_vocal": _r(_mean([f["drums_vs_vocal"] for f in F]) or 0.0, 1),
                          "bass_vs_vocal": _r(_mean([f["bass_vs_vocal"] for f in F]) or 0.0, 1)},
         "loudness": {"lufs": _r(_mean([f["lufs"] for f in F]), 1),
                      "lra": _r(_mean([f["lra"] for f in F]), 1),
                      "lra_range": [_r(min(lras) - 1, 1), _r(max(lras) + 1, 1)]},
         "emotion": {"valence": _r(_mean([f["valence"] for f in F]), 2), "arousal": _r(_mean([f["arousal"] for f in F]), 2),
                     "valence_sd": _r(_sd([f["valence"] for f in F]), 2), "arousal_sd": _r(_sd([f["arousal"] for f in F]), 2),
                     "path": [[paths[0][i][0], round(_mean([pp[i][1] for pp in paths]), 3),
                               round(_mean([pp[i][2] for pp in paths]), 3)] for i in range(len(paths[0]))] if paths else []},
         "form": {"from": medoid[0], "sections": [{"name": n, "bars": int(round(b))} for n, b in medoid[1]],
                  "bars_mean": _r(_mean([sum(b for _, b in f["form"]) for f in F if f["form"]]), 1)},
         "tags": [{"label": k, "score": round(v, 3)} for k, v in sorted(tags.items(), key=lambda kv: -kv[1])[:10]]}
    p["summary"] = profile_summary(p)
    return p


def profile_summary(p):
    t, h, e = p["tempo"], p["harmony"], p["emotion"]
    try:
        import emotion as _emo
        mood = _emo.word(e["valence"], e["arousal"])
    except Exception:
        mood = ""
    off = p["swing"]["offbeat"]
    sw = "straight" if off < 0.52 else "light swing" if off < 0.57 else "swung" if off < 0.63 else "shuffle"
    loop = h["loops"][0]["roman"] if h["loops"] else ""
    return "%d song%s · %d-%d BPM (mean %s) · %s %.2f · %s · %s%s · %s LUFS, LRA %s%s" % (
        len(p["songs"]), "" if len(p["songs"]) == 1 else "s", t["range"][0] + 2, t["range"][1] - 2, t["mean"], sw, off,
        "minor" if h["minor"] >= 0.5 else "major", "loop " + loop if loop else "no steady loop",
        (" · " + mood) if mood else "", p["loudness"]["lufs"], p["loudness"]["lra"],
        (" · near " + p["genre"]) if p.get("genre") else "")


def post_profile_build(body):
    p = build_profile(body.get("name"), body.get("songs"), body.get("genre"))
    os.makedirs(PROFILES, exist_ok=True)
    path = _profile_path(p["slug"])
    if S:
        S.write_json(path, p)
    else:
        with open(path + ".tmp", "w", encoding="utf-8") as fh:
            json.dump(p, fh, ensure_ascii=False, indent=1)
        os.replace(path + ".tmp", path)
    return {"profile": p["slug"], "summary": p["summary"]}


def post_profile_delete(body):
    path = _profile_path(body.get("profile"))
    if not os.path.exists(path):
        raise ValueError("unknown profile: %s" % body.get("profile"))
    os.remove(path)
    return {"ok": True}


def _fill_language(prompt, language, default):
    lang = (language or default or "").strip()
    if "{language}" in prompt:
        prompt = prompt.replace("{language}", lang) if lang else prompt.replace("{language}, ", "")
    return prompt.strip(", ")


def get_suggest(params):
    topic = str(params.get("topic") or "").strip()
    language = str(params.get("language") or "").strip()
    if params.get("profile"):
        p = load_profile(params["profile"])
        g = find_genre(p.get("genre")) if p.get("genre") else None
        bpm = int(round(p["tempo"]["mean"] or p["tempo"]["range"][2]))
        keys = [_key_words(k) for k in p["harmony"]["keys"]] or (g["dna"]["keys"] if g else [])
        if g:
            style = _fill_language(g["prompt"], language, g["lyrics"]["languages"][0])
            style = re.sub(r"\b\d{2,3} BPM\b", "%d BPM" % bpm, style)
            if keys:
                style = re.sub(r"\b[A-G][#b]? (major|minor)\b", keys[0], style)
        else:
            words = [t["label"].lower() for t in p["tags"][:4]]
            style = ", ".join(([language] if language else []) + words + ["%d BPM" % bpm] + keys[:1])
        off = p["swing"]["offbeat"]
        if off >= 0.55 and "swing" not in style and "swung" not in style:
            style += ", light swing"
        structure = p["form"]["sections"] or ([{"name": s["name"], "bars": s["bars"]} for s in g["form"]["sections"]]
                                              if g else [])
        tips = (g["lyrics"]["tips"] if g else []) + ["Profile loop: %s." % p["harmony"]["loops"][0]["roman"]
                                                     if p["harmony"]["loops"] else "No steady chord loop in these songs."]
        res = {"style": style, "bpm": bpm, "keys": keys, "structure": structure,
               "template": g["dna"]["template"] if g else "pop",
               "master_preset": g["dna"]["master"] if g else _preset_for_lufs(p["loudness"]["lufs"]),
               "source": {"kind": "profile", "slug": p["slug"], "name": p["name"]}}
    else:
        g = _need_genre(params.get("genre"))
        style = _fill_language(g["prompt"], language, g["lyrics"]["languages"][0] if "{language}" in g["prompt"] else "")
        structure = [{"name": s["name"], "bars": s["bars"], "label": s["label"]} for s in g["form"]["sections"]]
        tips = list(g["lyrics"]["tips"]) + ["Structure: %s" % g["lyrics"]["structure"]]
        res = {"style": style, "bpm": g["tempo"][2], "keys": list(g["dna"]["keys"]), "structure": structure,
               "template": g["dna"]["template"], "master_preset": g["dna"]["master"],
               "source": {"kind": "genre", "slug": g["slug"], "name": g["name"]}}
    if g:
        if topic:
            tips.insert(0, "Topic “%s”: %s songs usually come at it through %s." % (
                topic, g["name"], "; ".join(g["lyrics"]["themes"][:3])))
        tips.append("Language: %s" % g["lyrics"]["language"])
        tips.append("Avoid: %s" % g["pitfalls"][0])
        res["avoid"] = g["pitfalls"]
    elif topic:
        tips.insert(0, "Topic “%s”: keep the images concrete and the hook short." % topic)
    res["lyric_tips"] = tips
    if res["template"] not in TEMPLATES:
        res["template"] = "pop"
    if res["master_preset"] not in MASTERS:
        res["master_preset"] = "streaming"
    return res


def _key_words(k):
    pk = parse_key(k)
    if not pk:
        return k
    m = re.match(r"^\s*([A-G][#b]?)", k)
    return "%s %s" % (m.group(1), "minor" if pk[1] else "major")


def _preset_for_lufs(l):
    if l is None:
        return "streaming"
    return "loud" if l > -10 else "club" if l > -12 else "streaming" if l > -15 else "warm"


KIT_ROWS = {"kick": "kick", "snare": "snare/clap", "hat": "hats/shaker", "perc": "perc", "bass": "bass"}


def kit_templates():
    """Every atlas pattern (main grid and named variants) as a groove template in lab/kits.py's shape. `steps_per_beat`
    says how many steps make one counted beat (4 = sixteenths, 3 = compound eighths, 2 = adi tala halves, 1 = one matra
    per step) and `bpm` counts those beats, so a sequencer that plays steps_per_beat steps per beat keeps the cycle at
    the right speed."""
    out = []
    for g in all_genres():
        for i, p in enumerate(patterns(g)):
            t = p["tempo"]
            out.append({"id": "genre:%s" % g["slug"] + ("" if i == 0 else ":" + slugify(p["name"])),
                        "name": g["name"] + ("" if i == 0 else " · " + p["name"]), "kind": "genre",
                        "bpm": t[2] if isinstance(t, list) and len(t) > 2 else None, "swing": g["feel"]["offbeat"],
                        "meter": g["meter"], "steps": p["steps"], "steps_per_beat": p["steps_per_beat"],
                        "grids": {KIT_ROWS[k]: [float(x) for x in v] for k, v in p["grids"].items() if k in KIT_ROWS},
                        "stem_levels": {}, "note": p["note"]})
    return out


def CAPS():
    try:
        a = load_atlas()
        n, fams = len(a["genres"]), a["families"]
    except Exception as e:
        n, fams = 0, ["atlas unreadable: %s" % e]
    return {"installed": True, "model": None, "genres": n, "families": fams,
            "profiles": len(get_profiles({})["profiles"]),
            "parts": list(PARTS),
            "license": "no model: an editorial genre atlas (lab/data/genres.json, written for the studio) and arithmetic "
                       "on analysis.json",
            "limits": "Scores come from the analysis meters only (tempo, step grids, chords, bands, stems, loudness, "
                      "emotion, sections, audio tags). Groove is compared only for 16-step 4/4 patterns; tala and "
                      "12/8 cycles are scored on tempo, swing and the rest."}


GET = {"genres": get_genres, "genre": get_genre, "profiles": get_profiles, "match": get_match,
       "classify": get_classify, "suggest": get_suggest}
POST = {"profile-build": post_profile_build, "profile-delete": post_profile_delete}
FILES = {"profiles": PROFILES}
