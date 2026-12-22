"""Emotion map: audio features -> valence/arousal trajectory over time (stdlib + ffmpeg).

A transparent, rule-based model (not a trained classifier), built on well-replicated music-emotion findings:
  arousal  rises with loudness, onset density (rhythmic activity), spectral brightness, percussive share and tempo;
  valence  rises with major harmony, brightness and faster tempo, and falls with minor/diminished harmony.
All scales are absolute (fixed dB/rate ranges, not per-song min-max), so two songs can be compared on one map.
Coordinates are in [-1, 1] on Russell's circumplex: x = valence (unpleasant..pleasant), y = arousal (calm..energetic).
"""
import array, json, math, os, re, subprocess
from concurrent.futures import ThreadPoolExecutor

from audiolab import FFMPEG

HOP = 1.0       # seconds between points
WIN = 4.0       # analysis window (seconds)
SR = 8000       # analysis sample rate (content to 4 kHz is enough for these proxies)

# Russell-style circumplex vocabulary (angle in degrees, counter-clockwise from +valence)
WORDS = [(0, "pleased"), (22, "happy"), (45, "excited"), (68, "energised"), (90, "intense"), (112, "tense"),
         (135, "agitated"), (158, "distressed"), (180, "sad"), (202, "melancholic"), (225, "gloomy"),
         (248, "weary"), (270, "still"), (292, "relaxed"), (315, "calm"), (338, "content")]


def _decode(path, af, sr=SR, channels=1):
    r = subprocess.run([FFMPEG, "-v", "error", "-i", path, "-af", af, "-ac", str(channels), "-ar", str(sr),
                        "-f", "f32le", "-"], capture_output=True, timeout=600)
    if r.returncode != 0:
        raise RuntimeError("could not read %s: %s" % (os.path.basename(path), r.stderr.decode("utf-8", "replace").strip()[-300:]))
    return array.array("f", r.stdout)


def _block_rms(x, block):
    out = []
    for i in range(0, len(x) - block + 1, block):
        s = 0.0
        for v in x[i:i + block]:
            s += v * v
        out.append(math.sqrt(s / block))
    return out


def _db(v):
    return 20 * math.log10(v) if v > 1e-9 else -120.0


def _win(blocks, bps, t):
    """mean power of 'blocks' (bps blocks/second) in the window centred on t -> dB"""
    a = max(0, int((t - WIN / 2) * bps))
    b = max(a + 1, int((t + WIN / 2) * bps))
    seg = blocks[a:b] or [0.0]
    return _db(math.sqrt(sum(v * v for v in seg) / len(seg)))


def _n(v, lo, hi):
    return max(0.0, min(1.0, (v - lo) / (hi - lo)))


def envelopes(path, stems=None):
    """Band envelopes (20 blocks/s) for the mix, a side channel and optional stems."""
    bps, block, mid = 20, SR // 20, "pan=mono|c0=0.5*c0+0.5*c1"
    want = {"full": (path, mid), "low": (path, mid + ",lowpass=f=150,lowpass=f=150"),
            "high": (path, mid + ",highpass=f=2000,highpass=f=2000"), "side": (path, "pan=mono|c0=0.5*c0-0.5*c1")}
    want.update(("stem:" + name, (f, mid)) for name, f in (stems or {}).items())
    with ThreadPoolExecutor(6) as pool:
        # onset flux at 100 Hz from the high-passed mix
        hits = pool.submit(lambda: _block_rms(_decode(path, mid + ",highpass=f=120", sr=4000), 40))
        env = dict(zip(want, pool.map(lambda w: _block_rms(_decode(*w), block), want.values())))
    e = hits.result()
    env["flux"] = [0.0] + [max(0.0, e[i] - e[i - 1]) for i in range(1, len(e))]
    env["_bps"] = bps
    return env


def onsets(flux, fps=100):
    """Peak-pick onsets with a local adaptive threshold; returns times (s)."""
    out, n, w = [], len(flux), 50
    for i in range(1, n - 1):
        if flux[i] <= flux[i - 1] or flux[i] < flux[i + 1]:
            continue
        a, b = max(0, i - w), min(n, i + w)
        loc = flux[a:b]
        mu = sum(loc) / len(loc)
        sd = math.sqrt(sum((v - mu) ** 2 for v in loc) / len(loc))
        if flux[i] > mu + 1.2 * sd and (not out or i / fps - out[-1] > 0.07):
            out.append(i / fps)
    return out


CHORD_RE = re.compile(r'^([A-G][#b]?)(.*)$')


def chord_valence(name):
    m = CHORD_RE.match(name or "")
    if not m:
        return 0.0
    q = m.group(2)
    if "dim" in q or q.startswith("o"):
        return -0.9
    if q.startswith("m") and not q.startswith("maj"):
        return -0.45 if "7" in q else -0.6
    if q.startswith("maj7") or q == "6":
        return 0.6
    if q.startswith("sus"):
        return 0.15
    if q == "7":
        return 0.35
    return 0.8


def chords_from_abc(abc):
    """[(t0, t1, chord)] in seconds from a SheetSage-style ABC (Vocal voice bars carry the chords)."""
    qm = re.search(r"^Q:\s*(?:(\d+)/(\d+)\s*=\s*)?(\d+(?:\.\d+)?)(?![\d./])", abc, re.M)
    qpm = (float(qm.group(3)) * float(qm.group(1) or 1) / float(qm.group(2) or 4) * 4 if qm else 0) or 100.0
    meter = re.search(r"^M:\s*(\d+)/(\d+)", abc, re.M)
    bar_wn = int(meter.group(1)) / float(meter.group(2)) if meter else 1.0
    t, out, section, sections, in_vocal = 0.0, [], None, [], False
    for line in abc.splitlines():
        s = line.strip()
        if s.startswith("%%"):
            continue
        if s.startswith("%"):
            section = s.lstrip("% ").strip()
            sections.append((section, t))
            continue
        if s.startswith("V:"):
            in_vocal = "Vocal" in s
            continue
        if s.startswith("M:") and in_vocal:
            mm = re.match(r"M:\s*(\d+)/(\d+)", s)
            if mm:
                bar_wn = int(mm.group(1)) / float(mm.group(2))
            continue
        if not in_vocal or not s or s[0].isalpha() and s[1:2] == ":":
            continue
        for bar in [b for b in s.split("|") if b.strip(" ]")]:
            dur = bar_wn * 4 * 60.0 / qpm
            if bar.strip().startswith("Z"):           # multi-bar rest
                k = re.match(r"Z(\d*)", bar.strip()).group(1)
                dur *= int(k) if k else 1
            names = re.findall(r'"([^"]+)"', bar)
            if names:
                step = dur / len(names)
                for i, nme in enumerate(names):
                    out.append((round(t + i * step, 2), round(t + (i + 1) * step, 2), nme))
            t += dur
    return out, sections, qpm


def trajectory(env, chords=None, bpm=100.0, duration=None):
    bps = env["_bps"]
    duration = duration or len(env["full"]) / bps
    on = onsets(env["flux"])
    pts, ema = [], None
    stems = [k for k in env if k.startswith("stem:")]
    t = min(WIN, duration) / 2                 # a song shorter than the window still gets one point
    end = max(t, duration - WIN / 2)
    while t <= end + 1e-6:
        loud = _win(env["full"], bps, t)
        high = _win(env["high"], bps, t) - loud
        low = _win(env["low"], bps, t) - loud
        width = _win(env["side"], bps, t) - loud
        rate = sum(1 for o in on if t - WIN / 2 <= o < t + WIN / 2) / WIN
        if loud < -40:      # near-silence: flux peaks are noise, not rhythm
            rate = 0.0
        perc = (_win(env["stem:drums"], bps, t) - loud) if "stem:drums" in env else -10.0
        cv = [chord_valence(c) * max(0.0, min(b, t + WIN / 2) - max(a, t - WIN / 2)) for a, b, c in (chords or [])]
        cw = sum(max(0.0, min(b, t + WIN / 2) - max(a, t - WIN / 2)) for a, b, c in (chords or []))
        harm = sum(cv) / cw if cw > 0 else 0.0
        tempo = max(-1.0, min(1.0, (bpm - 100.0) / 60.0))
        a_raw = (0.35 * _n(loud, -36, -8) + 0.25 * _n(rate, 0.5, 7) + 0.2 * _n(high, -30, -8)
                 + 0.2 * _n(perc, -24, -2))
        arousal = max(-1.0, min(1.0, 2 * a_raw - 1 + 0.15 * tempo))
        valence = max(-1.0, min(1.0, 0.6 * harm + 0.25 * (2 * _n(high, -30, -8) - 1) + 0.15 * tempo))
        if ema is None:
            ema = [valence, arousal]
        else:
            ema = [0.65 * ema[0] + 0.35 * valence, 0.65 * ema[1] + 0.35 * arousal]
        layers = {k[5:]: round(_win(env[k], bps, t), 1) for k in stems}
        pts.append({"t": round(t, 1), "v": round(ema[0], 3), "a": round(ema[1], 3), "raw_v": round(valence, 3),
                    "raw_a": round(arousal, 3), "loud": round(loud, 1), "bright": round(high, 1),
                    "low": round(low, 1), "width": round(width, 1), "onsets": round(rate, 2), "harm": round(harm, 2),
                    "word": word(ema[0], ema[1]), "layers": layers})
        t += HOP
    return pts


def word(v, a):
    ang = math.degrees(math.atan2(a, v)) % 360
    best = min(WORDS, key=lambda w: min(abs(w[0] - ang), 360 - abs(w[0] - ang)))
    r = math.hypot(v, a)
    return ("mildly " if r < 0.25 else "") + best[1]


def events(pts, span=8, thresh=0.22):
    """Builds, drops and valence turns: changes larger than thresh within span seconds."""
    out, last = [], -99
    for i in range(len(pts)):
        j = next((k for k in range(i + 1, len(pts)) if pts[k]["t"] - pts[i]["t"] >= span), None)
        if j is None or pts[i]["t"] - last < span:
            continue
        da, dv = pts[j]["a"] - pts[i]["a"], pts[j]["v"] - pts[i]["v"]
        kind = None
        if da > thresh:
            kind = "build / lift"
        elif da < -thresh:
            kind = "release / breakdown"
        elif abs(dv) > thresh:
            kind = "brightens" if dv > 0 else "darkens"
        if kind:
            out.append({"t0": pts[i]["t"], "t1": pts[j]["t"], "kind": kind, "da": round(da, 2), "dv": round(dv, 2)})
            last = pts[i]["t"]
    return out


def summarize(pts, sections, duration):
    """Mean position, dominant word and spread per section; sections = [(name, t0)]."""
    out = []
    bounds = [(n, t0, (sections[i + 1][1] if i + 1 < len(sections) else duration)) for i, (n, t0) in enumerate(sections)]
    for name, a, b in bounds:
        sel = [p for p in pts if a <= p["t"] < b] or [min(pts, key=lambda p: abs(p["t"] - a))]
        v = sum(p["v"] for p in sel) / len(sel)
        ar = sum(p["a"] for p in sel) / len(sel)
        out.append({"section": name, "t0": round(a, 1), "t1": round(b, 1), "v": round(v, 2), "a": round(ar, 2),
                    "word": word(v, ar), "loud": round(sum(p["loud"] for p in sel) / len(sel), 1)})
    return out


def path_stats(pts):
    d = sum(math.hypot(pts[i]["v"] - pts[i - 1]["v"], pts[i]["a"] - pts[i - 1]["a"]) for i in range(1, len(pts)))
    va = [p["v"] for p in pts]
    aa = [p["a"] for p in pts]
    return {"path_length": round(d, 2), "v_range": [round(min(va), 2), round(max(va), 2)],
            "a_range": [round(min(aa), 2), round(max(aa), 2)], "v_mean": round(sum(va) / len(va), 2),
            "a_mean": round(sum(aa) / len(aa), 2),
            "peak_arousal_t": max(pts, key=lambda p: p["a"])["t"], "low_arousal_t": min(pts, key=lambda p: p["a"])["t"]}


def segment(pts, win=8, min_len=8.0):
    """Novelty-based sections from the per-second features, labelled by similarity (A, B, C...).
    Parts with no vocal become intro / instrumental / outro."""
    if len(pts) < 3 * win:
        return []
    keys = sorted(pts[0]["layers"].keys())

    def vec(p):
        return [max(-60.0, min(-10.0, p["layers"][k])) for k in keys] + [p["loud"], p["bright"], 20 * p["harm"]]
    X = [vec(p) for p in pts]
    dim = len(X[0])
    mu = [sum(x[j] for x in X) / len(X) for j in range(dim)]
    sd = [math.sqrt(sum((x[j] - mu[j]) ** 2 for x in X) / len(X)) or 1.0 for j in range(dim)]
    Z = [[(x[j] - mu[j]) / sd[j] for j in range(dim)] for x in X]

    def mean(rows):
        return [sum(r[j] for r in rows) / len(rows) for j in range(dim)]

    def dist(a, b):
        return math.sqrt(sum((a[j] - b[j]) ** 2 for j in range(dim)))
    nov = [0.0] * len(Z)
    for i in range(win, len(Z) - win):
        nov[i] = dist(mean(Z[i - win:i]), mean(Z[i:i + win]))
    m = sum(nov) / len(nov)
    s2 = math.sqrt(sum((v - m) ** 2 for v in nov) / len(nov))
    cuts = [0]
    for i in range(1, len(nov) - 1):
        if nov[i] >= nov[i - 1] and nov[i] >= nov[i + 1] and nov[i] > m + 0.5 * s2:
            if pts[i]["t"] - pts[cuts[-1]]["t"] >= min_len:
                cuts.append(i)
            elif nov[i] > nov[cuts[-1]] and len(cuts) > 1:
                cuts[-1] = i
    cuts.append(len(pts))
    segs = []
    for a, b in zip(cuts, cuts[1:]):
        segs.append({"i0": a, "i1": b, "vec": mean(Z[a:b]),
                     "voc": sum(p["layers"].get("vocals", -90) for p in pts[a:b]) / max(1, b - a)})
    pair = [dist(x["vec"], y["vec"]) for i, x in enumerate(segs) for y in segs[i + 1:]]
    thr = sorted(pair)[len(pair) // 2] * 0.6 if pair else 1.0
    cents, out = [], []
    for k, sg in enumerate(segs):
        t0 = pts[sg["i0"]]["t"] - (WIN / 2 if sg["i0"] == 0 else 0)
        if sg["voc"] < -40:
            name = "intro" if k == 0 else ("outro" if k == len(segs) - 1 else "instrumental")
        else:
            lab = None
            for ci, c in enumerate(cents):
                if dist(c, sg["vec"]) < thr:
                    lab = ci
                    break
            if lab is None:
                cents.append(sg["vec"])
                lab = len(cents) - 1
            name = "part " + "ABCDEFGH"[min(lab, 7)]
        out.append((name, max(0.0, round(t0, 1))))
    return out
