"""Emotion arc as an input: arc presets, a section plan that follows an arc, a fit score against the measured path,
and stem automation that pushes a finished song toward an arc. No model: ffmpeg + emotion.py.

An arc is {"points": [[t, valence, arousal], ...]} with t normalised 0..1 (so one arc fits any duration) and
valence/arousal on emotion.py's absolute -1..1 scales.

arc-shape works the way an engineer rides faders. The arousal measure is 35% level, 25% onset rate, 20% brightness and
20% drum share, so each control segment gets one intensity x in [-1, 1] that moves: drums 6x dB, bass 5x, other /
guitar / piano 4.5x (density), vocals 3x (they stay forward when the band drops), and a high-shelf tilt above 2 kHz.
x is found by a closed loop on rendered audio (render -> measure -> correct), then the mix is mastered and the fit
is measured again on the master, because mastering shifts and compresses level.
"""
import json, math, os, re, shutil, tempfile, time

import emotion

S = None
DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")


def register(studio):
    global S
    S = studio


def CAPS():
    return {"installed": True, "model": None,
            "license": "no model: ffmpeg + the studio's rule-based valence/arousal measure (emotion.py)",
            "presets": [p["slug"] for p in PRESETS], "max_move_db": MAX_DB, "tilt_db": TILT_DB,
            "genre_forms": os.path.exists(os.path.join(DATA, "genres.json")),
            "limits": "arc-shape needs the 6-stem split (it runs it when missing). It moves level, drum share, "
                      "density and brightness; it cannot change chords, so valence only moves through brightness. "
                      "Each fader moves at most 6 dB x strength."}


# ------------------------------------------------------------------------------------------- arcs

PRESETS = [
    {"slug": "slow-burn", "name": "Slow burn",
     "desc": "Starts hushed, adds a little at a time, and only opens up in the last quarter.",
     "points": [[0, -0.25, -0.55], [0.2, -0.2, -0.45], [0.4, -0.1, -0.25], [0.6, 0.05, 0.05], [0.75, 0.2, 0.4],
                [0.88, 0.35, 0.75], [0.96, 0.35, 0.7], [1, 0.25, 0.4]]},
    {"slug": "wave", "name": "Wave",
     "desc": "Three swells, each a little higher than the last, with calm water between them.",
     "points": [[0, 0.0, -0.3], [0.12, 0.1, 0.1], [0.22, 0.25, 0.55], [0.36, 0.0, -0.15], [0.5, 0.3, 0.65],
                [0.64, 0.05, -0.1], [0.8, 0.35, 0.75], [0.92, 0.2, 0.2], [1, 0.1, -0.25]]},
    {"slug": "drop", "name": "Drop",
     "desc": "Build, pull everything away for a breath, then hit at full energy. Twice.",
     "points": [[0, -0.05, -0.25], [0.14, 0.0, 0.0], [0.27, 0.05, 0.4], [0.3, -0.1, -0.35], [0.34, -0.1, -0.4],
                [0.36, 0.3, 0.85], [0.55, 0.3, 0.8], [0.58, 0.0, -0.2], [0.66, 0.05, 0.1], [0.74, 0.1, 0.45],
                [0.77, -0.1, -0.4], [0.8, 0.35, 0.9], [0.94, 0.35, 0.85], [1, 0.1, -0.1]]},
    {"slug": "plateau-release", "name": "Plateau and release",
     "desc": "Gets to full energy early, holds it, then lets go in a long exhale.",
     "points": [[0, 0.05, -0.1], [0.1, 0.2, 0.5], [0.18, 0.25, 0.6], [0.7, 0.25, 0.6], [0.82, 0.3, 0.15],
                [1, 0.35, -0.45]]},
    {"slug": "rise", "name": "Rise",
     "desc": "One steady climb from still to intense, ending at the top.",
     "points": [[0, -0.2, -0.6], [0.5, 0.1, 0.1], [1, 0.4, 0.8]]},
    {"slug": "fall", "name": "Fall",
     "desc": "Opens at full energy and strips down, layer by layer, to a bare ending.",
     "points": [[0, 0.35, 0.75], [0.5, 0.1, 0.1], [1, -0.2, -0.55]]},
    {"slug": "journey-return", "name": "Journey and return",
     "desc": "Leaves a calm, content home, travels through tension, and comes back to where it began.",
     "points": [[0, 0.4, -0.35], [0.15, 0.3, -0.15], [0.35, -0.1, 0.3], [0.5, -0.35, 0.65], [0.62, -0.3, 0.6],
                [0.8, 0.15, 0.1], [1, 0.45, -0.35]]},
]
ALIASES = {"plateau-and-release": "plateau-release", "plateau": "plateau-release",
           "journey-and-return": "journey-return", "journey": "journey-return", "slowburn": "slow-burn"}


def _clamp(x, lo=-1.0, hi=1.0):
    return max(lo, min(hi, x))


def _mean(xs):
    return sum(xs) / len(xs) if xs else 0.0


def norm_points(raw):
    """[[t, v, a], ...] or [{t, v, a}, ...] -> sorted, clamped [[t, v, a]] with t in 0..1 (at least two points)."""
    pts = []
    for p in raw or []:
        try:
            if isinstance(p, dict):
                t, v, a = p["t"], p.get("v", p.get("valence", 0)), p.get("a", p.get("arousal", 0))
            else:
                t, v, a = p[0], p[1], p[2]
            pts.append([float(t), float(v), float(a)])
        except (KeyError, IndexError, TypeError, ValueError):
            raise ValueError("arc points must be [t, valence, arousal] with t from 0 to 1")
    if any(math.isnan(x) or math.isinf(x) for p in pts for x in p):
        raise ValueError("arc points must be finite numbers")
    if len(pts) < 2:
        raise ValueError("an arc needs at least two points")
    pts.sort(key=lambda p: p[0])
    if pts[-1][0] > 1.0 + 1e-6 or pts[0][0] < -1e-6:
        raise ValueError("arc time runs from 0 to 1 (it is stretched to the song's length)")
    return [[round(_clamp(t, 0.0, 1.0), 4), round(_clamp(v), 3), round(_clamp(a), 3)] for t, v, a in pts]


def arc_at(points, x):
    """(valence, arousal) of an arc at normalised time x, linear between points, held flat outside them."""
    if x <= points[0][0]:
        return points[0][1], points[0][2]
    for p, q in zip(points, points[1:]):
        if x <= q[0]:
            w = (x - p[0]) / (q[0] - p[0]) if q[0] > p[0] else 1.0
            return p[1] + (q[1] - p[1]) * w, p[2] + (q[2] - p[2]) * w
    return points[-1][1], points[-1][2]


def arc_mean(points, x0, x1, n=12):
    vs = [arc_at(points, x0 + (x1 - x0) * (i + 0.5) / n) for i in range(n)]
    return _mean([v for v, _ in vs]), _mean([a for _, a in vs])


def like_arc(sid, n=24):
    """The measured path of an analysed song as an arc: n time bins, lightly smoothed (3-bin triangle)."""
    d = S.song_dir(sid)
    an = S.read_json(os.path.join(d, "analysis.json"), None)
    if not an or not an.get("trajectory"):
        raise ValueError("song %s has no emotion analysis yet (run Analyse first)" % sid)
    pts, dur = an["trajectory"], float(an.get("duration") or 0) or an["trajectory"][-1]["t"] + emotion.WIN / 2
    n = max(4, min(n, len(pts)))
    bins = []
    for i in range(n):
        sel = [p for p in pts if i / float(n) <= p["t"] / dur < (i + 1) / float(n)]
        if sel:
            bins.append([(i + 0.5) / n, _mean([p["v"] for p in sel]), _mean([p["a"] for p in sel])])
    sm = []
    for i, b in enumerate(bins):
        lo, hi = bins[max(0, i - 1)], bins[min(len(bins) - 1, i + 1)]
        sm.append([b[0], 0.25 * lo[1] + 0.5 * b[1] + 0.25 * hi[1], 0.25 * lo[2] + 0.5 * b[2] + 0.25 * hi[2]])
    sm[0][0], sm[-1][0] = 0.0, 1.0
    meta = S.read_json(os.path.join(d, "meta.json"), {}) or {}
    title = meta.get("title") or an.get("title") or sid
    return {"slug": "like:" + sid, "name": "Like " + title, "song": sid,
            "desc": "The measured path of “%s” (%d:%02d)." % (title, int(dur) // 60, int(dur) % 60),
            "points": norm_points(sm)}


def arc_from(arc):
    """Accepts a preset slug, 'like:<song id>', {"points": [...]}, {"preset": slug}, a bare point list, or any of
    these as a JSON string. Returns {"slug", "name", "points"}."""
    if arc is None or arc == "":
        raise ValueError("choose an arc (a preset or your own points)")
    if isinstance(arc, str):
        s = arc.strip()
        if s[:1] in "[{":
            try:
                return arc_from(json.loads(s))
            except ValueError as e:
                if "arc" in str(e):
                    raise
                raise ValueError("the arc is not valid JSON")
        if s.startswith("like:"):
            return like_arc(s[5:])
        slug = re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")
        slug = ALIASES.get(slug, slug)
        for p in PRESETS:
            if p["slug"] == slug:
                return {"slug": p["slug"], "name": p["name"], "points": norm_points(p["points"])}
        raise ValueError("unknown arc preset: %s" % s)
    if isinstance(arc, list):
        return {"slug": "custom", "name": "Custom arc", "points": norm_points(arc)}
    if isinstance(arc, dict):
        if arc.get("points"):
            return {"slug": str(arc.get("slug") or "custom"), "name": str(arc.get("name") or "Custom arc")[:60],
                    "points": norm_points(arc["points"])}
        if arc.get("preset") or arc.get("slug"):
            return arc_from(str(arc.get("preset") or arc.get("slug")))
    raise ValueError("an arc is a preset name or {\"points\": [[t, valence, arousal], ...]}")


_LIKES = {}           # song folder -> (stamps of its analysis and meta, created, arc): reading 80 analyses takes 65 ms


def get_presets(params):
    out = [{"slug": p["slug"], "name": p["name"], "desc": p["desc"], "points": norm_points(p["points"])} for p in PRESETS]
    likes = []
    for sid in os.listdir(S.SONGS):
        d = os.path.join(S.SONGS, sid)
        if sid.startswith(".") or not os.path.exists(os.path.join(d, "analysis.json")):
            continue
        try:
            stamp = [(st.st_mtime_ns, st.st_size) for st in (os.stat(os.path.join(d, f)) for f in ("analysis.json", "meta.json"))]
            if d not in _LIKES or _LIKES[d][0] != stamp:
                a = like_arc(sid)
                _LIKES[d] = (stamp, (S.read_json(os.path.join(d, "meta.json"), {}) or {}).get("created") or 0, a)
            likes.append(_LIKES[d][1:])
        except Exception:
            continue
    out += [a for _, a in sorted(likes, key=lambda x: -x[0])]
    return {"presets": out}


# ------------------------------------------------------------------------------------------- fit

def song_bpm(d, meta, abc):
    an = S.read_json(os.path.join(d, "analysis.json"), {}) or {}
    bpm = (an.get("groove") or {}).get("bpm") or meta.get("bpm")
    if not bpm and abc:
        bpm = emotion.chords_from_abc(abc)[2]
    try:
        return float(bpm) or 100.0
    except (TypeError, ValueError):
        return 100.0


def slim(pts):
    return [{k: p[k] for k in ("t", "v", "a", "raw_a", "loud", "bright", "onsets", "harm") if k in p} for p in pts]


def measure(wav, drums_env=None, drums=None, chords=None, bpm=100.0, env=None):
    """Valence/arousal every second for an audio file. drums = the drum stem's file (for the drum-share term), or
    drums_env = its 20 Hz envelope when the stem only exists as an automation of another file."""
    env = env or emotion.envelopes(wav, {"drums": drums} if drums else None)
    if drums_env is not None:
        env = dict(env)
        env["stem:drums"] = drums_env
    return emotion.trajectory(env, chords, bpm, len(env["full"]) / float(env["_bps"])), env


NO_DRUMS = "measured without a drum stem (drum share assumed)"


def song_traj(sid):
    """(points, duration, source, meta) for a library song: the saved analysis when there is one (the path the Emotion
    view shows), else a measurement cached next to the song."""
    d, meta, _, abc = S.load_song(sid)
    wav = os.path.join(d, "song.wav")
    if not os.path.exists(wav):
        raise ValueError("this song has no audio")
    an = S.read_json(os.path.join(d, "analysis.json"), None)
    if an and an.get("trajectory"):
        return an["trajectory"], float(an.get("duration") or S.audiolab.duration(wav)), "analysis", meta
    st = os.stat(wav)
    stamp = [int(st.st_mtime), st.st_size]
    cp = os.path.join(d, "arc_traj.json")
    c = S.read_json(cp, None)
    drums = os.path.join(d, "stems", "drums.wav")
    drums = drums if os.path.exists(drums) else None
    if c and c.get("stamp") == stamp and c.get("points") and not (drums and c.get("source") == NO_DRUMS):
        return c["points"], c["duration"], c.get("source") or "measured", meta
    chords = emotion.chords_from_abc(abc)[0] if abc else None
    pts, env = measure(wav, drums=drums, chords=chords, bpm=song_bpm(d, meta, abc))
    dur = len(env["full"]) / float(env["_bps"])
    src = "measured" if drums else NO_DRUMS
    S.write_json(cp, {"stamp": stamp, "duration": round(dur, 2), "source": src, "points": slim(pts)})
    return pts, dur, src, meta


def song_sections(meta, duration, pts=None):
    """[(name, t0, t1)] from the score's sections, else the analysis' own segmentation, else four equal parts."""
    secs = [(str(x.get("name") or "section"), max(0.0, float(x.get("t") or 0))) for x in (meta.get("sections") or [])]
    secs = [x for x in secs if x[1] < duration - 1]
    if len(secs) < 2 and pts and pts[0].get("layers"):
        secs = emotion.segment(pts)
    if len(secs) < 2:
        secs = [("part %d" % (i + 1), duration * i / 4.0) for i in range(4)]
    secs.sort(key=lambda x: x[1])
    if secs[0][1] > 0.5:
        secs.insert(0, ("intro", 0.0))
    return [(n, t0, secs[i + 1][1] if i + 1 < len(secs) else duration) for i, (n, t0) in enumerate(secs)]


def _corr(a, b):
    n = len(a)
    if n < 3:
        return None
    ma, mb = _mean(a), _mean(b)
    sa = math.sqrt(sum((x - ma) ** 2 for x in a) / n)
    sb = math.sqrt(sum((y - mb) ** 2 for y in b) / n)
    if sa < 0.02 or sb < 0.02:
        return None
    return sum((x - ma) * (y - mb) for x, y in zip(a, b)) / (n * sa * sb)


def fit_points(pts, duration, arc_points, sections=None, series=True):
    """How closely a measured path follows an arc. score = 45% shape (arousal correlation, floored at 0) + 40%
    arousal level (1 - RMSE/0.6) + 15% valence level (1 - RMSE/0.6). A flat target scores shape by flatness."""
    if not pts:
        raise ValueError("the song is too short to measure (under %d s)" % int(emotion.WIN))
    t = [p["t"] for p in pts]
    got_v, got_a = [p["v"] for p in pts], [p["a"] for p in pts]
    tgt = [arc_at(arc_points, ti / duration) for ti in t]
    tv, ta = [x[0] for x in tgt], [x[1] for x in tgt]
    rmse_a = math.sqrt(_mean([(x - y) ** 2 for x, y in zip(ta, got_a)]))
    rmse_v = math.sqrt(_mean([(x - y) ** 2 for x, y in zip(tv, got_v)]))
    corr = _corr(ta, got_a)
    m = _mean(ta)
    flat = math.sqrt(_mean([(x - m) ** 2 for x in ta])) < 0.02
    if corr is not None:
        shape = max(0.0, corr)
    elif flat:
        g = _mean(got_a)
        shape = max(0.0, 1.0 - math.sqrt(_mean([(x - g) ** 2 for x in got_a])) / 0.25)
    else:
        shape = 0.0
    score = 100.0 * (0.45 * shape + 0.40 * max(0.0, 1 - rmse_a / 0.6) + 0.15 * max(0.0, 1 - rmse_v / 0.6))
    out = {"score": int(round(score)), "rmse_v": round(rmse_v, 3), "rmse_a": round(rmse_a, 3),
           "corr_a": None if corr is None else round(corr, 3),
           "mean_a": {"target": round(_mean(ta), 3), "got": round(_mean(got_a), 3)}, "sections": []}
    for name, t0, t1 in sections or []:
        idx = [i for i, ti in enumerate(t) if t0 <= ti < t1]
        if not idx:
            idx = [min(range(len(t)), key=lambda i: abs(t[i] - (t0 + t1) / 2.0))]
        a_t, a_g = _mean([ta[i] for i in idx]), _mean([got_a[i] for i in idx])
        out["sections"].append({"name": name, "t0": round(t0, 1), "t1": round(t1, 1), "target_a": round(a_t, 3),
                                "got_a": round(a_g, 3), "delta": round(a_g - a_t, 3),
                                "target_v": round(_mean([tv[i] for i in idx]), 3),
                                "got_v": round(_mean([got_v[i] for i in idx]), 3)})
    if series:
        out["series"] = {"t": t, "target_v": [round(x, 3) for x in tv], "target_a": [round(x, 3) for x in ta],
                         "got_v": got_v, "got_a": got_a}
    return out


def get_fit(params):
    sid = params.get("song") or ""
    pts, dur, src, meta = song_traj(sid)
    arc = params.get("arc")
    if arc in (None, ""):
        arc = meta.get("arc")
        if not arc:
            raise ValueError("this song has no arc yet: pass arc= or set one first")
    arc = arc_from(arc)
    out = fit_points(pts, dur, arc["points"], song_sections(meta, dur, pts))
    out.update({"song": sid, "arc": arc, "duration": round(dur, 1), "measured_from": src})
    return out


def post_set(body):
    sid = body.get("song") or ""
    if body.get("arc") in (None, "", False):
        S.update_meta(sid, lambda meta: meta.pop("arc", None))
        return {"ok": True, "song": sid, "arc": None}
    arc = dict(arc_from(body["arc"]), set=time.time())
    S.update_meta(sid, {"arc": arc})
    return {"ok": True, "song": sid, "arc": arc}


# ------------------------------------------------------------------------------------------ plan

# role -> (nominal energy 0..1 used to choose a form, sung, usual bars, most bars)
ROLES = {"Intro": (0.15, False, 4, 8), "Verse": (0.45, True, 8, 16), "Pre-Chorus": (0.65, True, 4, 8),
         "Chorus": (0.95, True, 8, 16), "Bridge": (0.35, True, 8, 8), "Interlude": (0.1, False, 4, 8),
         "Outro": (0.1, False, 4, 8)}
I, V, P, C, B, K, O = "Intro", "Verse", "Pre-Chorus", "Chorus", "Bridge", "Interlude", "Outro"
FORMS = {
    "verse-chorus": [I, V, C, V, C, B, C, O],
    "cold open": [C, V, C, V, B, C, O],
    "build": [I, V, V, P, C, V, P, C, C],
    "late bloom": [I, V, V, B, V, P, C, C],
    "drop": [I, V, P, K, C, C, K, V, P, K, C, C, O],
    "strip down": [C, C, V, C, V, B, V, O],
    "swells": [I, V, C, K, V, C, K, V, C, O],
    "arch": [I, V, P, C, C, V, O],
    "hold and release": [I, C, V, C, C, B, O, O],
}
ENERGY_HINT = {1: "voice and one soft instrument (pad or a plucked line), no drums",
               2: "light percussion or shaker, a few bass notes, plenty of space",
               3: "steady groove at half weight: kick and hat, bass in, one melodic layer",
               4: "full kit and bass, a rhythmic layer (guitar or keys), doubled vocal",
               5: "everything in: full kit with fills, driving bass, bright top layer, stacked vocals"}
DENSITY = {1: "sparse", 2: "light", 3: "medium", 4: "full", 5: "dense"}
SYLLABLES = {1: "long held notes, 5-7 syllables a line", 2: "unhurried, 6-8 syllables a line",
             3: "7-9 syllables a line", 4: "rhythmic, 8-11 syllables a line", 5: "busy and rhythmic, 9-12 syllables a line"}
ROLE_HINT = {"Intro": "instrumental: state the motif", "Verse": "tell the story",
             "Pre-Chorus": "build: rising melody, drum pickup into the chorus", "Chorus": "the hook: short lines that repeat",
             "Bridge": "contrast: new chords or half-time feel", "Interlude": "instrumental break",
             "Outro": "instrumental: let the motif go"}
SECTION_ALIASES = [("pre", P), ("build", P), ("rise", P), ("chorus", C), ("hook", C), ("refrain", C), ("drop", C),
                   ("mukhda", C), ("sthayi", C), ("pallavi", C), ("verse", V), ("antara", V), ("charanam", V),
                   ("couplet", V), ("sher", V), ("rap", V), ("boli", V), ("tappa", V), ("bridge", B), ("middle", B),
                   ("intro", I), ("alap", I), ("aalap", I), ("opening", I), ("outro", O), ("coda", O), ("ending", O),
                   ("tihai", O), ("fade", O), ("inter", K), ("break", K), ("solo", K), ("inst", K), ("sargam", K),
                   ("taan", K), ("jam", K), ("vamp", K)]


def energy_level(a):
    return 1 if a <= -0.45 else 2 if a <= -0.1 else 3 if a <= 0.25 else 4 if a <= 0.55 else 5


def bar_seconds(bpm, meter="4/4"):
    m = re.match(r"^\s*(\d+)\s*/\s*(\d+)\s*$", meter or "4/4")
    n, dn = (int(m.group(1)), int(m.group(2))) if m else (4, 4)
    if n < 1 or dn not in (2, 4, 8, 16):
        n, dn = 4, 4
    return n * (4.0 / dn) * 60.0 / float(bpm)


def role_of(name):
    s = re.sub(r"[^a-z]", "", str(name or "").lower())
    for key, role in SECTION_ALIASES:
        if key in s:
            return role
    return V


_GENRES = {}


def genre_entry(genre):
    """The genre's atlas entry from lab/data/genres.json (another module's file: may be missing or mid-edit)."""
    if not genre:
        return None
    try:
        path = os.path.join(DATA, "genres.json")
        stamp = (path, os.stat(path).st_mtime_ns)
        if _GENRES.get("stamp") != stamp:
            with open(path, encoding="utf-8") as f:
                _GENRES.update(data=json.load(f), stamp=stamp)
        data = _GENRES["data"]
    except Exception:
        return None
    items = data.get("genres") if isinstance(data, dict) else data
    if isinstance(items, dict):
        items = [dict(v, slug=v.get("slug") or k) for k, v in items.items() if isinstance(v, dict)]
    want = re.sub(r"[^a-z0-9]+", "-", str(genre).lower()).strip("-")
    for g in items or []:
        if not isinstance(g, dict):
            continue
        names = [g.get("slug"), g.get("name")] + list(g.get("aka") or [])
        if want in [re.sub(r"[^a-z0-9]+", "-", str(x).lower()).strip("-") for x in names if x]:
            return g
    return None


def parse_form(form):
    """A genre 'form' in any reasonable shape -> [(local name, bars)]: a list of {name|section, bars}, of [name,
    bars] pairs or of 'name 8' strings; a dict with sections/order (+ bars as a map or a parallel list); or one
    'intro 4, verse 8' string."""
    out = []
    if isinstance(form, dict):
        seq = form.get("sections") or form.get("order") or form.get("structure") or form.get("form") or []
        bars = form.get("bars")
        for i, (name, n) in enumerate(parse_form(seq)):
            b = bars.get(name, n) if isinstance(bars, dict) else (bars[i] if isinstance(bars, (list, tuple)) and i < len(bars) else n)
            out.append((name, int(b) if isinstance(b, (int, float)) and not isinstance(b, bool) else n))
        return out
    if isinstance(form, str):
        form = [x for x in re.split(r"[,;|>\n]|->|→", form) if x.strip()]
    for item in form or []:
        name, n = None, None
        if isinstance(item, dict):
            name = item.get("name") or item.get("section") or item.get("role") or item.get("part")
            n = item.get("bars") or item.get("length") or item.get("n")
        elif isinstance(item, (list, tuple)) and item:
            name, n = item[0], (item[1] if len(item) > 1 else None)
        elif isinstance(item, str):
            m = re.match(r"^\s*(.*?)[\s:x×(]*(\d+)?\s*(?:bars?)?\)?\s*$", item.strip())
            name, n = (m.group(1), m.group(2)) if m else (item, None)
        if isinstance(n, (list, tuple)) and n:
            n = n[-1] if len(n) > 2 else n[0]
        try:
            n = int(float(n)) if n not in (None, "") else None
        except (TypeError, ValueError):
            n = None
        if name and str(name).strip():
            out.append((str(name).strip(), n))
    return out


LENGTHS = {I: (2, 4, 8), O: (2, 4, 8), K: (2, 4, 8), P: (2, 4, 8), V: (4, 8, 12, 16), C: (4, 8, 12, 16), B: (4, 8)}


def fit_form(roles, total, weights=None, energy=None):
    """Give every section whole bars that add up to exactly 'total' (an even number). roles = [role]; weights =
    preferred bars per section index (default: the role's usual length); energy = the arc's arousal per bar, 0..1
    over its own range. Lengths come from each role's usual sizes (2-bar breaks and pickups, 4/8/12/16-bar verses
    and choruses) and are chosen by dynamic programming so that each role sits where the arc has that role's usual
    energy (chorus on the peaks, breaks in the dips) while staying near its usual length. Sections are dropped, or
    a verse + chorus added, when the song is much shorter or longer than the form.
    Returns ([(role, bars, index into the input)], mean squared distance between role energy and arc)."""
    items = [[r, float((weights or {}).get(i) or ROLES[r][2]), i] for i, r in enumerate(roles)]

    def lens(x):
        base = set(LENGTHS[x[0]])
        if total < 16:
            base.add(2)
        w = (weights or {}).get(x[2])
        if w:                                                   # a genre's own length, and half / double of it
            base.update(int(2 * round(v / 2.0)) for v in (w / 2.0, w, w * 2.0) if 2 <= v <= 32)
        return sorted(base)
    drop_order = [B, P, K, V, C, O, I]
    while len(items) > 1 and sum(lens(x)[0] for x in items) > total:
        for r in drop_order:
            idx = [k for k, x in enumerate(items) if x[0] == r]
            if len(idx) > (1 if r in (V, C) else 0):
                del items[idx[-1] if r != V else idx[len(idx) // 2]]
                break
        else:
            del items[-1]
    guard = 0
    while sum(lens(x)[-1] for x in items) < total and guard < 40:   # long song: another verse + chorus before the bridge
        guard += 1
        at = next((k for k, x in enumerate(items) if x[0] == B), max(1, len(items) - 1))
        items[at:at] = [[V, float(ROLES[V][2]), -1], [C, float(ROLES[C][2]), -1]]
    units = total // 2
    spread = 0.0
    if energy:
        m = _mean(energy)
        spread = math.sqrt(_mean([(v - m) ** 2 for v in energy]))
    w = min(1.0, spread / 0.2) ** 2 if energy else 0.0         # a flat arc says nothing about where sections go
    pre1, pre2 = [0.0], [0.0]
    for v in (energy or [0.5] * total):
        pre1.append(pre1[-1] + v)
        pre2.append(pre2[-1] + v * v)

    def err(b0, b1, nom):                                       # sum over bars of (energy - role energy)^2
        return (pre2[b1] - pre2[b0]) - 2 * nom * (pre1[b1] - pre1[b0]) + (b1 - b0) * nom * nom
    INF = float("inf")

    def solve():
        n = len(items)
        scale = total / sum(x[1] for x in items)
        cost = [[INF] * (units + 1) for _ in range(n + 1)]
        back = [[0] * (units + 1) for _ in range(n + 1)]
        cost[0][0] = 0.0
        for si, x in enumerate(items):
            wish = x[1] * scale
            for u in range(units + 1):
                if cost[si][u] == INF:
                    continue
                for bars in lens(x):
                    k = bars // 2
                    if u + k > units:
                        break
                    c = cost[si][u] + w * err(2 * u, 2 * (u + k), ROLES[x[0]][0]) + 0.03 * (bars - wish) ** 2 / wish
                    if c < cost[si + 1][u + k]:
                        cost[si + 1][u + k], back[si + 1][u + k] = c, k
        if cost[n][units] == INF:
            return None
        out, u = [], units
        for si in range(n, 0, -1):
            out.append(back[si][u] * 2)
            u -= back[si][u]
        return out[::-1]
    bars = solve()
    guard = 0
    while bars is None and guard < 6:                            # the sizes cannot tile this length: one more pair
        guard += 1
        at = next((k for k, x in enumerate(items) if x[0] == B), max(1, len(items) - 1))
        items[at:at] = [[V, float(ROLES[V][2]), -1], [C, float(ROLES[C][2]), -1]]
        bars = solve()
    if bars is None:                                             # last resort: proportional, remainder on the longest
        scale = total / sum(x[1] for x in items)
        bars = [max(2, 2 * int(round(x[1] * scale / 2.0))) for x in items]
        k = max(range(len(bars)), key=lambda j: bars[j])
        bars[k] = max(2, bars[k] + total - sum(bars))
    out, b0, sq = [], 0, 0.0
    for x, b in zip(items, bars):
        out.append((x[0], b, x[2]))
        sq += err(min(total, b0), min(total, b0 + b), ROLES[x[0]][0])
        b0 += b
    return out, sq / max(1, total)


def arc_energy(points, total):
    """The arc's arousal per bar, rescaled 0..1 over its own range."""
    a = [arc_at(points, (i + 0.5) / total)[1] for i in range(total)]
    lo_a, hi_a = min(a), max(a)
    if hi_a - lo_a < 1e-6:
        return [0.5] * total
    return [(v - lo_a) / (hi_a - lo_a) for v in a]


def choose_form(points, total):
    """The built-in form that follows the arc most closely once its sections are stretched onto the arc."""
    energy = arc_energy(points, total)
    a = [arc_at(points, (i + 0.5) / total)[1] for i in range(total)]
    if max(a) - min(a) < 0.2:                                 # flat arc: the plain form, usual proportions
        secs, d = fit_form(FORMS["verse-chorus"], total)
        return d, "verse-chorus", secs
    best = None
    for name, roles in FORMS.items():
        secs, d = fit_form(roles, total, energy=energy)
        d -= 0.004 if name == "verse-chorus" else 0.0
        if best is None or d < best[0]:
            best = (d, name, secs)
    return best


def post_plan(body):
    arc = arc_from(body.get("arc"))
    pts = arc["points"]
    try:
        duration = float(body.get("duration") or 0)
    except (TypeError, ValueError):
        raise ValueError("duration must be a number of seconds")
    if not 20 <= duration <= 600:
        raise ValueError("duration must be between 20 and 600 seconds")
    genre = genre_entry(body.get("genre"))
    notes = []
    bpm = body.get("bpm")
    tempo = (genre or {}).get("tempo")
    if not bpm and isinstance(tempo, (list, tuple)) and tempo:
        bpm = tempo[2] if len(tempo) > 2 else _mean([float(x) for x in tempo[:2]])
        notes.append("Tempo %s BPM is the usual tempo for %s." % (int(round(float(bpm))), genre.get("name") or body.get("genre")))
    try:
        bpm = float(bpm or 100)
    except (TypeError, ValueError):
        raise ValueError("bpm must be a number")
    if not 40 <= bpm <= 240:
        raise ValueError("bpm must be between 40 and 240")
    meter = str(body.get("meter") or (genre or {}).get("meter") or "4/4")
    if not re.match(r"^\d+/\d+$", meter):
        meter = "4/4"
    bar_s = bar_seconds(bpm, meter)
    total = max(4, 2 * int(round(duration / bar_s / 2.0)))       # an even number of whole bars
    form_src, local = None, {}
    gform = parse_form((genre or {}).get("form")) if genre else []
    if len(gform) >= 3:
        roles = [role_of(n) for n, _ in gform]
        weights = {i: b for i, (_, b) in enumerate(gform) if b}
        secs, _ = fit_form(roles, total, weights, arc_energy(pts, total))
        local = {i: n for i, (n, _) in enumerate(gform)}
        prof = []
        for role, bars, _ in secs:
            prof += [ROLES[role][0]] * bars
        r = _corr(prof, [arc_at(pts, (i + 0.5) / len(prof))[1] for i in range(len(prof))])
        form_src = "the %s form" % (genre.get("name") or body.get("genre"))
        if r is not None and r < 0.2:
            notes.append("The usual %s form does not follow this arc by itself (r = %.2f): the plan keeps the genre's "
                         "section order and bends each section's energy to the arc."
                         % (genre.get("name") or body.get("genre"), r))
    else:
        _, name, secs = choose_form(pts, total)
        form_src = "the “%s” form (the built-in form that follows this arc most closely)" % name
        if body.get("genre") and not genre:
            notes.append("No form on file for “%s”, so the form was chosen from the arc alone." % body.get("genre"))
    planned = total * bar_s
    out, bar0 = [], 0
    for role, bars, src in secs:
        t0, t1 = bar0 * bar_s, (bar0 + bars) * bar_s
        v, a = arc_mean(pts, t0 / planned, t1 / planned)
        out.append({"name": role, "t0": round(t0, 2), "t1": round(t1, 2), "bars": bars, "v": round(v, 2),
                    "a": round(a, 2), "word": emotion.word(v, a), "energy": energy_level(a), "sung": ROLES[role][1],
                    "local": local.get(src)})
        bar0 += bars
    language = str(body.get("language") or "").strip()
    key = str(body.get("key") or "").strip()
    minor = bool(re.search(r"min|m$", key.strip().split(" ")[-1].lower())) if key else None
    for i, s in enumerate(out):
        e = s["energy"]
        s["density"] = DENSITY[e]
        v = s["v"]
        if v <= -0.3:
            colour = "dark: minor chords, low register"
        elif v < 0:
            colour = "bittersweet: minor with a lift at the end of the phrase"
        elif v < 0.3:
            colour = "warm: major and minor mixed"
        else:
            colour = "bright: major chords, higher register"
        if minor is True and v >= 0.3:
            colour = "bright: lean on the relative major (III, VI, VII), higher register"
        elif minor is False and v <= -0.3:
            colour = "dark: borrow minor chords (iv, vi), low register"
        bits = [ROLE_HINT[s["name"]] + (" (%s)" % s["local"] if s["local"] and role_of(s["local"]) != s["local"] else ""),
                ENERGY_HINT[e], colour]
        if s["sung"]:
            s["lines"] = max(2, 2 * int(round((s["t1"] - s["t0"]) / 4.2 / 2.0)))
            bits.append(SYLLABLES[e])
        nxt = out[i + 1] if i + 1 < len(out) else None
        if nxt and nxt["a"] - s["a"] >= 0.35:
            bits.append("lift into the next section: fill or riser on the last bar")
        elif nxt and nxt["a"] - s["a"] <= -0.35:
            bits.append("pull back at the end: drop the drums on the last bar")
        s["hint"] = "; ".join(bits)
        s.pop("local")
    # style line additions: the arc's large-scale shape, in words a style prompt understands
    third = [arc_mean(pts, k / 3.0, (k + 1) / 3.0)[1] for k in range(3)]
    a_all = [arc_at(pts, (k + 0.5) / 48.0) for k in range(48)]
    lo_a, hi_a = min(a for _, a in a_all), max(a for _, a in a_all)
    drops = sum(1 for k in range(1, 48) if a_all[k][1] - a_all[k - 1][1] >= 0.45)
    style = []
    if hi_a - lo_a < 0.25:
        style.append("steady energy throughout")
    elif drops:
        style += ["tension build-ups", "breakdown before the drop", "hard-hitting drop"]
    elif third[2] - third[0] >= 0.35:
        style += ["slow-building arrangement", "sparse intro", "layers added gradually", "biggest moment at the end"]
    elif third[0] - third[2] >= 0.35:
        style += ["starts at full energy", "strips down to a bare ending"]
    elif third[1] - max(third[0], third[2]) >= 0.2:
        style += ["calm opening", "intense middle", "quiet ending"]
    else:
        style += ["quiet verses", "big choruses"]
    if hi_a - lo_a >= 0.8:
        style.append("wide dynamic range")
    words = {}
    for s in out:
        w = s["word"].replace("mildly ", "")
        words[w] = words.get(w, 0.0) + (s["t1"] - s["t0"])
    top = sorted(words.items(), key=lambda kv: -kv[1])[:2]
    style.append(" to ".join(w for w, _ in sorted(top, key=lambda kv: [s["word"].replace("mildly ", "") for s in out].index(kv[0]))) + " mood")
    v_mean = _mean([v for v, _ in a_all])
    if not key and abs(v_mean) >= 0.08:
        style.append("minor key" if v_mean < 0 else "major key")
        notes.append("No key given: a %s key suits this arc's mean valence (%+.2f)." % ("minor" if v_mean < 0 else "major", v_mean))
    elif minor is not None and (minor and v_mean > 0.3 or not minor and v_mean < -0.2):
        notes.append("%s is %s but the arc is mostly %s: valence follows chord quality, so expect the song to sit %s "
                     "than the arc." % (key, "minor" if minor else "major", "bright" if minor else "dark",
                                        "lower" if minor else "higher"))
    if not body.get("bpm") or not re.search(r"\d", str(body.get("style") or "")):
        style.append("%d BPM" % int(round(bpm)))
    skeleton = []
    for s in out:
        skeleton.append("[%s]" % s["name"])
        if s["sung"]:
            n = s["lines"]
            feel = "%s, %s" % (s["word"], s["density"])
            lang = (language + " ") if language else ""
            skeleton.append("(%sline 1 of %d: %s)" % (lang, n, feel))
            skeleton += ["(line %d)" % k for k in range(2, n + 1)]
        skeleton.append("")
    notes.insert(0, "%d bars of %s at %d BPM = %d:%02d, laid out on %s." % (
        total, meter, int(round(bpm)), int(planned) // 60, int(round(planned)) % 60, form_src))
    notes.append("Replace every line in parentheses with your own words before generating: anything left in the "
                 "lyrics box is sung. Words are only sung in Verse, Pre-Chorus, Chorus and Bridge.")
    notes.append("A style prompt steers the arrangement loosely. After generating, check the take with Arc fit and "
                 "use Shape to push the mix toward the arc.")
    if hi_a > 0.75 and bpm < 90:
        notes.append("The arc peaks at very high energy but the tempo is slow (%d BPM): tempo is part of the arousal "
                     "measure, so the top of the arc may be out of reach." % int(round(bpm)))
    return {"arc": arc, "bpm": round(bpm, 2), "meter": meter, "bar_seconds": round(bar_s, 4), "bars": total,
            "duration": round(planned, 1), "sections": out, "style_additions": ", ".join(style),
            "lyrics_skeleton": "\n".join(skeleton).strip() + "\n", "notes": notes}


# ---------------------------------------------------------------------------------- stem automation

MAX_DB = 6.0
TILT_DB = 4.0                       # high-shelf (above 2 kHz) move at full intensity
# dB per unit of intensity: (when the section is pulled down, when it is pushed up). The vocal drops less than the
# band in quiet sections and nearly keeps up with it in loud ones, so the words stay clear either way.
STEM_DB = {"drums": (6.0, 6.0), "bass": (5.0, 5.0), "other": (4.5, 4.5), "guitar": (4.5, 4.5), "piano": (4.5, 4.5),
           "residual": (4.5, 4.5), "vocals": (2.5, 4.5), "bleed": (2.5, 4.5)}
BUS_TRIM_DB = -7.0                  # headroom for boosted stems; the mix is also kept in float until mastering
AUTO_TARGETS = (-16.0, -10.0)       # loudness range the automatic master may choose from (LUFS)


def control_segments(sections, duration, bar_s=None, max_len=8.5, min_len=4.0):
    """Sections -> control segments: short sections join their neighbour, long ones are cut into equal chunks of at
    most max_len (on bar lines when the tempo is known) so the faders can follow a slope inside a section."""
    secs = []
    for name, t0, t1 in sections:
        t1 = min(t1, duration)
        if t1 - t0 <= 0:
            continue
        if secs and (t1 - t0 < min_len or secs[-1][2] - secs[-1][1] < min_len):
            secs[-1] = (secs[-1][0], secs[-1][1], t1)
        else:
            secs.append((name, t0, t1))
    out = []
    for si, (name, t0, t1) in enumerate(secs):
        n = max(1, int(math.ceil((t1 - t0) / max_len - 1e-6)))
        cuts = [t0 + (t1 - t0) * k / float(n) for k in range(n + 1)]
        if bar_s and n > 1:
            snapped = [t0] + [t0 + bar_s * round((c - t0) / bar_s) for c in cuts[1:-1]] + [t1]
            if all(b - a >= min_len * 0.75 for a, b in zip(snapped, snapped[1:])):
                cuts = snapped
        for a, b in zip(cuts, cuts[1:]):
            out.append({"sec": si, "name": name, "t0": round(a, 3), "t1": round(b, 3)})
    return out


def automation_nodes(segs, x, duration, ramp=1.0):
    """Piecewise-linear fader path [(t, value)]. Across a section boundary the move takes 'ramp' seconds (0.5-2):
    a rise finishes on the boundary so the new section lands at its level, a fall starts at it. Inside a section the
    fader glides from chunk centre to chunk centre."""
    ramp = max(0.5, min(2.0, ramp))
    nodes = [(0.0, x[0])]
    for k in range(len(segs) - 1):
        a, b = segs[k], segs[k + 1]
        T = a["t1"]
        if a["sec"] != b["sec"]:
            r = min(ramp, 0.45 * (a["t1"] - a["t0"]), 0.45 * (b["t1"] - b["t0"]))
            nodes += [(T - r, x[k]), (T, x[k + 1])] if x[k + 1] >= x[k] else [(T, x[k]), (T + r, x[k + 1])]
        else:
            nodes += [((a["t0"] + a["t1"]) / 2.0, x[k]), ((b["t0"] + b["t1"]) / 2.0, x[k + 1])]
    nodes.append((max(duration, nodes[-1][0]), x[-1]))
    out = [nodes[0]]
    for t, v in nodes[1:]:
        if t < out[-1][0]:
            t = out[-1][0]
        if t == out[-1][0] and v == out[-1][1]:
            continue
        out.append((t, v))
    return out


def node_value(nodes, t):
    if t <= nodes[0][0]:
        return nodes[0][1]
    for (t0, v0), (t1, v1) in zip(nodes, nodes[1:]):
        if t <= t1:
            return v0 + (v1 - v0) * (t - t0) / (t1 - t0) if t1 > t0 else v1
    return nodes[-1][1]


def stem_nodes(nodes, down, up):
    """Intensity path -> one stem's dB path: 'down' dB per unit below zero, 'up' above (zero crossings get a node)."""
    out = []
    for i, (t, v) in enumerate(nodes):
        if i and (nodes[i - 1][1] < 0 < v or nodes[i - 1][1] > 0 > v):
            t0, v0 = nodes[i - 1]
            out.append((t0 + (t - t0) * (0 - v0) / (v - v0), 0.0))
        out.append((t, v * (up if v > 0 else down)))
    return out


def centre(x, w, cap):
    """Only the contrast between sections survives mastering, so a common offset is spent for nothing: shift the
    intensities by the offset that loses least to the +-cap limit (duration-weighted). No shift when all fit."""
    lo, hi = max(x) - cap, min(x) + cap
    if lo <= hi:
        c = min(max(0.0, lo), hi)
    else:
        def loss(c):
            return sum(wk * max(0.0, abs(v - c) - cap) ** 2 for v, wk in zip(x, w))
        a, b = hi, lo
        for _ in range(40):
            m1, m2 = a + (b - a) / 3.0, b - (b - a) / 3.0
            if loss(m1) <= loss(m2):
                b = m2
            else:
                a = m1
        c = (a + b) / 2.0
    return [max(-cap, min(cap, v - c)) for v in x]


def db_expr(nodes, k=1.0):
    """ffmpeg expression for k * path(t) in dB: a constant plus one clipped ramp per sloped piece (no nesting)."""
    terms = ["%.4f" % (k * nodes[0][1])]
    for (t0, v0), (t1, v1) in zip(nodes, nodes[1:]):
        if t1 - t0 < 1e-4 or abs(v1 - v0) < 1e-6:
            continue
        terms.append("%+.6f*clip(t-%.3f,0,%.3f)" % (k * (v1 - v0) / (t1 - t0), t0, t1 - t0))
    return "".join(terms)


def max_slope_db(nodes, k=1.0):
    return max([abs(k * (v1 - v0)) / (t1 - t0) for (t0, v0), (t1, v1) in zip(nodes, nodes[1:]) if t1 - t0 > 1e-4] or [0.0])


def render_shaped(stems, x_nodes, tilt_nodes, out):
    """Sum the stems with their fader automation, then a time-varying high shelf (2 kHz crossover, high band
    automated), to a float WAV. Gains are evaluated every 256 samples (5.8 ms): at the steepest allowed ramp
    (12 dB/s) that is 0.07 dB per step, far below zipper-noise audibility. stems = [(name, path)]."""
    inputs, parts, labels = [], [], []
    for i, (name, path) in enumerate(stems):
        inputs += ["-i", path]
        down, up = STEM_DB.get(name, (4.5, 4.5))
        chain = "[%d:a]aresample=44100,aformat=sample_fmts=fltp:channel_layouts=stereo,asetnsamples=n=256:p=0" % i
        if max(abs(v) for _, v in x_nodes) > 1e-4:
            chain += ",volume=volume='pow(10,(%s)/20)':eval=frame" % db_expr(stem_nodes(x_nodes, down, up))
        parts.append(chain + "[s%d]" % i)
        labels.append("[s%d]" % i)
    tilt = max(abs(v) for _, v in tilt_nodes) > 1e-3
    parts.append("".join(labels) + "amix=inputs=%d:normalize=0,volume=%.2fdB%s" % (
        len(stems), BUS_TRIM_DB, "[bus]" if tilt else "[out]"))
    if tilt:
        parts.append("[bus]asetnsamples=n=256:p=0,acrossover=split=2000:order=4th[lo][hi]")
        parts.append("[hi]volume=volume='pow(10,(%s)/20)':eval=frame[hi2]" % db_expr(tilt_nodes))
        parts.append("[lo][hi2]amix=inputs=2:normalize=0[out]")
    r = S.audiolab._run(["-y"] + inputs + ["-filter_complex", ";".join(parts), "-map", "[out]", "-c:a", "pcm_f32le", out],
                        timeout=900)
    if r.returncode != 0 or not os.path.exists(out):
        raise RuntimeError("could not render the shaped mix: " + r.stderr[-500:])
    return out


def tilt_of(x, y, cap):
    """Tilt follows the intensity, plus what the valence error asks for, inside the same +-cap."""
    return [max(-cap, min(cap, a + b)) for a, b in zip(x, y)]


def scaled_env(env, gain_db):
    g = 10 ** (gain_db / 20.0)
    return {k: (v if k == "_bps" else [x * g for x in v]) for k, v in env.items()}


def seg_errors(pts, duration, arc_points, segs, key="a"):
    """Mean (target - measured) per control segment. The measure is a 4 s window plus smoothing, so the first 2 s of
    a segment still carry the previous one: they are skipped when the segment is long enough."""
    out = []
    for s in segs:
        lead = 2.0 if s["t1"] - s["t0"] >= 6.0 else 0.0
        sel = [p for p in pts if s["t0"] + lead <= p["t"] < s["t1"] + 1.0]
        if not sel:
            sel = [min(pts, key=lambda p: abs(p["t"] - (s["t0"] + s["t1"]) / 2.0))]
        out.append(_mean([arc_at(arc_points, p["t"] / duration)[0 if key == "v" else 1] - p[key] for p in sel]))
    return out


def job_arc_shape(job):
    p = job.params
    sid = p.get("song") or ""
    d, meta, _, abc = S.load_song(sid)
    arc = arc_from(p.get("arc") if p.get("arc") not in (None, "") else meta.get("arc"))
    try:
        strength = float(p.get("strength") if p.get("strength") not in (None, "") else 0.7)
    except (TypeError, ValueError):
        raise ValueError("strength must be a number from 0 to 1")
    strength = max(0.0, min(1.0, strength))
    if strength < 0.05:
        raise ValueError("strength is 0: nothing to do")
    src = os.path.join(d, "song.wav")
    if not os.path.exists(src):
        raise ValueError("this song has no audio")
    if not S.read_json(os.path.join(d, "stems", "stems.json"), None):
        S.job_stems(job)
        job.result = None
    info = S.read_json(os.path.join(d, "stems", "stems.json"), []) or []
    stems = [(i["name"], os.path.join(d, i["file"])) for i in info if os.path.exists(os.path.join(d, i["file"]))]
    if not any(n == "drums" for n, _ in stems):
        raise RuntimeError("the stem split has no drum stem: split the stems again")
    master = p.get("master", True)
    if isinstance(master, str) and master.lower() in ("false", "0", "no", "off", "none"):
        master = False
    preset = master if isinstance(master, str) and master in S.audiolab.PRESETS else "transparent"
    auto = master in (True, "auto", "true", "1", 1) and p.get("target") in (None, "")
    fixed_target = None
    if master and not auto:
        fixed_target = float(p["target"]) if p.get("target") not in (None, "") else S.audiolab.PRESETS[preset]["target"]
        fixed_target = max(-20.0, min(-8.0, fixed_target))
    job.tracker = S.Tracker(job, [["Measuring the song", 3, "__arc_measured__"], ["Riding the faders", 28, "__arc_shaped__"],
                                  ["Mastering", 12, "__arc_mastered__"], ["Checking the fit", 4, None]])
    # not SONGS/.work-*: a studio restart sweeps those, and this job may also run inline from a test or a tool
    work = tempfile.mkdtemp(prefix="songstudio-arc-")
    try:
        chords = emotion.chords_from_abc(abc)[0] if abc else None
        bpm = song_bpm(d, meta, abc)
        drums = dict(stems)["drums"]
        pts0, env0 = measure(src, drums=drums, chords=chords, bpm=bpm)
        dur = len(env0["full"]) / float(env0["_bps"])
        sections = song_sections(meta, dur, pts0)
        fit_before = fit_points(pts0, dur, arc["points"], sections)
        src_loud = S.audiolab.loudness(src)
        job.tracker.line("__arc_measured__")
        bar_s = bar_seconds(bpm, "4/4") if bpm else None
        segs = control_segments(sections, dur, bar_s)
        ramp = max(0.5, min(2.0, 2 * 60.0 / bpm)) if bpm else 1.0
        chain = S.audiolab.PRESETS[preset]["chain"] if master else "anull"
        bps = env0["_bps"]
        drums_env = env0["stem:drums"]
        x = [0.0] * len(segs)
        y = [0.0] * len(segs)                 # extra tilt asked for by the valence error (dB / TILT_DB)
        mix = os.path.join(work, "mix.wav")
        best, sens, prev = None, [0.22] * len(segs), None
        rounds = 5
        for it in range(rounds):
            if job.cancel:
                raise S.Cancelled()
            job.detail = "pass %d of %d" % (it + 1, rounds)
            xn = automation_nodes(segs, x, dur, ramp)
            zn = [(t, v * TILT_DB) for t, v in automation_nodes(segs, tilt_of(x, y, strength), dur, ramp)]
            render_shaped(stems, xn, zn, mix)
            cur = mix
            if chain != "anull":                       # tone chain + compressor of the chosen preset, before gain
                cur = os.path.join(work, "chain.wav")
                r = S.audiolab._run(["-y", "-i", mix, "-af", chain, "-c:a", "pcm_f32le", cur])
                if r.returncode != 0:
                    raise RuntimeError("preset chain failed: " + r.stderr[-300:])
            env = emotion.envelopes(cur)
            lm = S.audiolab.loudness(cur)
            if lm["i"] is None:
                raise RuntimeError("the shaped mix is silent")
            dn = stem_nodes(xn, *STEM_DB["drums"])
            env["stem:drums"] = [v * 10 ** ((node_value(dn, (b + 0.5) / bps) + BUS_TRIM_DB) / 20.0)
                                 for b, v in enumerate(drums_env)][:len(env["full"])]
            if master and auto:
                # loudest target the limiter can reach while shaving at most ~3 dB off the peaks
                hi_t = min(AUTO_TARGETS[1], S.audiolab.CEILING_DB + 3.0 - ((lm["tp"] or 0.0) - lm["i"]))
                cands = [AUTO_TARGETS[0] + 0.5 * k for k in range(int((max(hi_t, AUTO_TARGETS[0]) - AUTO_TARGETS[0]) / 0.5) + 1)]
            elif master:
                cands = [fixed_target]
            else:                                       # no master: static gain only, peak-safe, source loudness at most
                cands = [min(src_loud["i"] or lm["i"], lm["i"] + (S.audiolab.CEILING_DB - (lm["tp"] or 0.0)))]
            trial = None
            for T in cands:
                pts, _ = measure(cur, chords=chords, bpm=bpm, env=scaled_env(env, T - lm["i"]))
                f = fit_points(pts, dur, arc["points"], None, series=False)
                key = (f["score"], -f["rmse_a"])
                if trial is None or key > trial[0]:
                    trial = (key, T, pts, f)
            _, T, pts, f = trial
            S.log("arc-shape pass %d: target %.1f LUFS, sim fit %d (rmse_a %.3f, corr %s)" % (
                it + 1, T, f["score"], f["rmse_a"], f["corr_a"]))
            better = best is None or (f["score"], -f["rmse_a"]) > best["key"]
            if better:
                best = {"key": (f["score"], -f["rmse_a"]), "x": list(x), "y": list(y), "T": T, "fit": f, "pass": it + 1}
            if it == rounds - 1 or (it >= 2 and not better):   # a pass that does not help: the faders have settled
                break
            ea = seg_errors(pts, dur, arc["points"], segs, "a")
            ev = seg_errors(pts, dur, arc["points"], segs, "v")
            got = [t - e for t, e in zip([arc_mean(arc["points"], s["t0"] / dur, s["t1"] / dur)[1] for s in segs], ea)]
            if prev is not None:                         # secant estimate of arousal per unit of intensity
                for k in range(len(segs)):
                    dx = x[k] - prev["x"][k]
                    if abs(dx) > 0.15:
                        sens[k] = max(0.08, min(0.6, (got[k] - prev["got"][k]) / dx))
            prev = {"x": list(x), "got": got}
            nx = [x[k] + 0.9 * ea[k] / sens[k] for k in range(len(segs))]
            nx = centre(nx, [s["t1"] - s["t0"] for s in segs], strength)
            ny = [max(-0.5 * strength, min(0.5 * strength, y[k] + 0.5 * ev[k] / (0.0227 * TILT_DB))) for k in range(len(segs))]
            if max(abs(a - b) for a, b in zip(nx, x)) < 0.04 and max(abs(a - b) for a, b in zip(ny, y)) < 0.04:
                break
            x, y = nx, ny
        x, y, T = best["x"], best["y"], best["T"]
        xn = automation_nodes(segs, x, dur, ramp)
        zs = tilt_of(x, y, strength)
        zn = [(t, v * TILT_DB) for t, v in automation_nodes(segs, zs, dur, ramp)]
        render_shaped(stems, xn, zn, mix)
        job.tracker.line("__arc_shaped__")
        if job.cancel:
            raise S.Cancelled()
        out = os.path.join(work, "shaped.wav")
        minfo = {"preset": None, "target": None, "auto": False}
        if master:
            job.detail = "%s at %.1f LUFS" % (S.audiolab.PRESETS[preset]["label"], T)
            res = S.audiolab.master(mix, out, preset, T, log=S.log)
            minfo = {"preset": preset, "label": res["label"], "target": res["target"], "auto": bool(auto),
                     "gain_db": res["passes"][-1]["gain"]}
        else:
            lm = S.audiolab.loudness(mix)
            g = min((src_loud["i"] or lm["i"]) - lm["i"], S.audiolab.CEILING_DB - (lm["tp"] or 0.0))
            r = S.audiolab._run(["-y", "-i", mix, "-af", "volume=%.2fdB,aresample=48000" % g, "-c:a", "pcm_s24le", out])
            if r.returncode != 0:
                raise RuntimeError("could not write the shaped mix: " + r.stderr[-300:])
            minfo["gain_db"] = round(g, 2)
        job.tracker.line("__arc_mastered__")
        # the fit that counts: measured on the finished file. The drum stem's level in it = its automated level
        # times whatever the master did to the mix in that 50 ms block.
        env_mix = emotion.envelopes(mix)
        env_out = emotion.envelopes(out)
        dn = stem_nodes(xn, *STEM_DB["drums"])
        n = min(len(env_out["full"]), len(env_mix["full"]), len(drums_env))
        static = 10 ** ((minfo.get("gain_db") or 0.0) / 20.0)
        de = []
        for b in range(n):
            g = env_out["full"][b] / env_mix["full"][b] if env_mix["full"][b] > 1e-5 else static
            de.append(drums_env[b] * 10 ** ((node_value(dn, (b + 0.5) / bps) + BUS_TRIM_DB) / 20.0) * g)
        env_out["stem:drums"] = de + [0.0] * (len(env_out["full"]) - n)
        pts1, _ = measure(out, chords=chords, bpm=bpm, env=env_out)
        dur1 = len(env_out["full"]) / float(bps)
        fit_after = fit_points(pts1, dur1, arc["points"], sections)
        meters = S.audiolab.analyze(out, full=False)
        if meters.get("true_peak") is not None and meters["true_peak"] > -1.0:
            raise RuntimeError("shaped mix peaks at %.1f dBTP (limit -1): not saved" % meters["true_peak"])
        moves = []
        for s, xv, zv in zip(segs, x, zs):
            def db(name):
                return round(xv * STEM_DB[name][1 if xv > 0 else 0], 1)
            moves.append({"name": s["name"], "t0": round(s["t0"], 1), "t1": round(s["t1"], 1), "intensity": round(xv, 2),
                          "drums_db": db("drums"), "bass_db": db("bass"), "others_db": db("other"),
                          "vocals_db": db("vocals"), "tilt_db": round(TILT_DB * zv, 1)})
        slope = max(max_slope_db(dn), max_slope_db(zn))
        summary = {"arc": arc["slug"], "arc_name": arc["name"], "strength": strength, "passes": best["pass"],
                   "ramp_s": round(ramp, 2), "max_slope_db_s": round(slope, 1), "master": minfo, "moves": moves,
                   "fit_before": {k: fit_before[k] for k in ("score", "rmse_a", "rmse_v", "corr_a")},
                   "fit_after": {k: fit_after[k] for k in ("score", "rmse_a", "rmse_v", "corr_a")},
                   "meters": {k: meters.get(k) for k in ("lufs", "true_peak", "lra", "plr")}}
        title = "%s · %s arc" % (meta.get("title") or "song", arc["name"].lower() if arc["slug"] != "custom" else "custom")
        if arc["slug"].startswith("like:"):
            title = "%s · borrowed arc" % (meta.get("title") or "song")
        note = ("Stem automation toward the “%s” arc (level, drums and bass, density, brightness), strength %.2f%s. "
                "Arc fit %d → %d." % (arc["name"], strength, ", then mastered (%s, %.1f LUFS)" % (minfo["label"], minfo["target"])
                                       if master else "", fit_before["score"], fit_after["score"]))
        extra = {"arc": dict(arc, set=time.time()), "arc_shape": summary, "has_stems": False, "stems": [],
                 "meters": summary["meters"],
                 "edits": [{"t": time.time(), "what": "arc shaped toward %s (fit %d → %d)" % (
                     arc["name"], fit_before["score"], fit_after["score"])}]}
        if p.get("project"):
            extra["project"] = p["project"]
        new = S.derive_song(job, sid, out, title, kind="arc", note=note, extra=extra)
        nd = S.song_dir(new)
        st = os.stat(os.path.join(nd, "song.wav"))
        S.write_json(os.path.join(nd, "arc_traj.json"), {"stamp": [int(st.st_mtime), st.st_size], "duration": round(dur1, 2),
                                                       "source": "measured from the automated stems", "points": slim(pts1)})
        job.result = {"song": new, "fit_before": fit_before, "fit_after": fit_after, "moves": moves, "master": minfo,
                      "meters": summary["meters"], "arc": arc, "strength": strength}
    finally:
        shutil.rmtree(work, ignore_errors=True)


GET = {"presets": get_presets, "fit": get_fit}
POST = {"plan": post_plan, "set": post_set}
JOBS = {"arc-shape": job_arc_shape}
