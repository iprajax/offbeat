"""Deep track analysis + emotion map report.

  1) heavy engine stages (stems, score/chords, lyrics, tags):  outputs/analysis/run_stages.sh <audio> <dir>
  2) python3 tools/analyze_track.py <dir> --title "..." [--notes notes.json] [--compare <dir> ...]
     -> <dir>/analysis.json and <dir>/report.html (emotion circumplex, timeline, layers, groove, harmony, mix)
  For library songs, <dir> can be prepared with --song <id> (uses song.wav and the cached stems).
"""
import argparse, html, json, math, os, re, shutil, sys
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import audiolab, emotion  # noqa: E402

STEMS = ["vocals", "drums", "bass", "guitar", "piano", "other"]


def stem_files(d):
    out = {}
    for s in STEMS:
        f = os.path.join(d, "rof" if s == "vocals" else "stems", s + ".wav")
        if os.path.exists(f):
            out[s] = f
    return out


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def env100(path, af):
    x = emotion._decode(path, "pan=mono|c0=0.5*c0+0.5*c1," + af, sr=4000)
    e = [math.sqrt(sum(v * v for v in x[i:i + 40]) / 40) for i in range(0, len(x) - 40, 40)]
    return [0.0] + [max(0.0, e[i] - e[i - 1]) for i in range(1, len(e))]


def tempo_of(o, lo=60, hi=200):
    best = []
    for b4 in range(lo * 4, hi * 4 + 1):
        b = b4 / 4.0
        lag = 6000.0 / b
        L, f = int(lag), lag - int(lag)
        r = sum(o[i] * (o[i + L] * (1 - f) + o[i + L + 1] * f) for i in range(0, len(o) - L - 2, 2))
        best.append((r, b))
    best.sort(reverse=True)
    return best


def groove(d, files, bpm_hint, meter):
    """Kick/snare/hat/bass step grids, swing and tempo from the drum and bass stems."""
    if "drums" not in files:
        return {}
    dr = files["drums"]
    want = [(dr, "lowpass=f=120,lowpass=f=120"), (dr, "highpass=f=1200,lowpass=f=5000"), (dr, "highpass=f=7000")]
    if "bass" in files:
        want.append((files["bass"], "lowpass=f=300"))
    with ThreadPoolExecutor(4) as pool:
        K, S, H, B = (list(pool.map(lambda w: env100(*w), want)) + [None])[:4]
    ks = [k + s for k, s in zip(K, S)]
    if max(ks) < 1e-3:                       # nothing above -60 dB: no drums to measure
        return {}
    cands = tempo_of(ks)
    if not cands[0][0]:
        return {}
    bpm = cands[0][1]
    # prefer the octave closest to the score's tempo
    if bpm_hint:
        opts = [bpm / 2, bpm, bpm * 2, bpm * 2 / 3, bpm * 3 / 2]
        bpm = min(opts, key=lambda b: abs(math.log(b / bpm_hint)))
    triple = meter in ("6/8", "3/4", "12/8", "9/8")
    steps = 12 if triple else 16
    beats_per_bar = 4 if not meter or meter.startswith("4") or meter.startswith("2") else (2 if meter == "6/8" else 3)
    beat = 6000.0 / bpm
    if meter == "6/8":   # dotted-quarter beat: two beats per bar, three subdivisions each
        sub = beat / 3.0
        bar_steps = 6
    elif triple:
        sub = beat / 4.0 * 1.0
        bar_steps = 12
    else:
        sub = beat / 4.0
        bar_steps = 16
    off = max(range(int(beat)), key=lambda f: sum(K[int(round(f + k * beat))] for k in range(int((len(K) - f) / beat) - 1)))

    def peaks(o, w=40):
        out = [0.0] * len(o)
        for i in range(1, len(o) - 1):
            if o[i] > o[i - 1] and o[i] >= o[i + 1]:
                loc = o[max(0, i - w):i + w]
                mu = sum(loc) / len(loc)
                sd = math.sqrt(sum((x - mu) ** 2 for x in loc) / len(loc))
                if o[i] > mu + sd:
                    out[i] = o[i]
        return out

    # local phase per 16 s chunk (absorbs small tempo drift), referenced to the kick's strongest beat
    chunk = 1600
    phases = []
    for c0 in range(0, len(K), chunk):
        seg = K[c0:c0 + chunk]
        if len(seg) < beat * 4:
            phases.append(phases[-1] if phases else off)
            continue
        po = max(range(int(beat)), key=lambda f: sum(seg[int(round(f + k * beat))] for k in range(int((len(seg) - f) / beat) - 1)))
        phases.append(c0 + po)

    def fold(o):
        g = [0.0] * bar_steps
        for i, v in enumerate(peaks(o)):
            if not v:
                continue
            ph = phases[min(len(phases) - 1, i // chunk)]
            g[int(round((i - ph) / sub)) % bar_steps] += v
        m = max(g) or 1.0
        return [round(x / m, 2) for x in g]

    def pat(g):
        return " ".join("X" if v > 0.6 else ("x" if v > 0.3 else ".") for v in g)

    out = {"bpm": round(bpm, 2), "tempo_candidates": [b for _, b in cands[:5]], "meter": meter, "grid_steps": bar_steps}
    for name, o in (("kick", K), ("snare/clap", S), ("hats/shaker", H), ("bass", B)):
        if o:
            g = fold(o)
            out[name] = {"grid": g, "pattern": pat(g)}
    # swing: where do off-beat hat hits fall inside each beat (0.5 = straight 8ths, 0.667 = triplet swing)
    pos = []
    for i in range(1, len(H) - 1):
        if H[i] > H[i - 1] and H[i] >= H[i + 1] and H[i] > 2.5 * (sum(H) / len(H)):
            ph = ((i - off) % beat) / beat
            if 0.35 < ph < 0.8:
                pos.append(ph)
    if pos:
        pos.sort()
        med = pos[len(pos) // 2]
        out["offbeat_position"] = round(med, 3)
        out["swing"] = "straight" if med < 0.55 else ("light swing" if med < 0.62 else "triplet / heavy swing")
    on = emotion.onsets(ks)
    out["drum_hits_per_bar"] = round(len(on) / max(1.0, (len(ks) / 100.0) / (beat * beats_per_bar / 100.0)), 1)
    return out


def harmony(chords):
    seq, last = [], None
    for _, _, c in chords:
        if c != last:
            seq.append(c)
            last = c
    counts = {}
    for c in seq:
        counts[c] = counts.get(c, 0) + 1
    # most common 4-chord loop
    loops = {}
    for i in range(len(seq) - 3):
        k = " – ".join(seq[i:i + 4])
        loops[k] = loops.get(k, 0) + 1
    top = sorted(loops.items(), key=lambda kv: -kv[1])[:3]
    return {"sequence": seq[:64], "chord_counts": sorted(counts.items(), key=lambda kv: -kv[1])[:10],
            "loops": [{"loop": k, "count": n} for k, n in top]}


def lyric_times(d, sr=44100):
    ch = os.path.join(d, "lyrics_chunks.json")
    if os.path.exists(ch):
        import qc
        return [c for c in json.loads(read(ch)) if len(qc.clean_words([{"word": w, "t0": 0, "t1": 1} for w in c["text"].split()])) > 2]
    raw = os.path.join(d, "words.raw.json")
    if not os.path.exists(raw):
        return []
    import qc
    words = qc.clean_words(qc.words_from_aligner(json.loads(read(raw)), sr))
    lines, cur = [], None
    for w in words:
        if cur and w["t0"] - cur["t1"] < 1.2 and len(cur["text"]) < 60:
            cur["text"] += " " + w["word"]
            cur["t1"] = w["t1"]
        else:
            if cur:
                lines.append(cur)
            cur = {"t0": w["t0"], "t1": w["t1"], "text": w["word"]}
    if cur:
        lines.append(cur)
    return lines


def analyse(d, title, sections_override=None, lead=0.0):
    """lead = seconds the audio runs ahead of score.abc (a song made from its own score; 0 for a transcription)."""
    full = os.path.join(d, "full.wav")
    files = stem_files(d)
    abc = read(os.path.join(d, "score.abc")) if os.path.exists(os.path.join(d, "score.abc")) else ""
    chords, sections, qpm = emotion.chords_from_abc(abc) if abc else ([], [], 0)
    chords = [(round(max(0.0, a - lead), 2), round(b - lead, 2), c) for a, b, c in chords if b > lead]
    sections = [(n, max(0.0, t - lead)) for n, t in sections]
    km = re.search(r"^K:\s*(\S+)", abc, re.M)
    mm = re.search(r"^M:\s*(\d+/\d+)", abc, re.M)
    dur = audiolab.duration(full)
    # merge tiny/duplicate score sections
    secs = []
    for n, t in sections:
        if secs and (t - secs[-1][1] < 4 or n == secs[-1][0]):
            continue
        secs.append((n, t))
    secs = [x for x in secs if x[1] < dur - 2]
    if not secs or secs[0][1] > 1:
        secs.insert(0, ("intro", 0.0))
    g = groove(d, files, qpm, mm.group(1) if mm else None)
    bpm = g.get("bpm") or qpm or 100
    env = emotion.envelopes(full, {k: v for k, v in files.items()})
    pts = emotion.trajectory(env, chords, bpm, dur)
    score_secs = secs
    auto = emotion.segment(pts)
    if sections_override:
        secs = [(n, float(t)) for n, t in sections_override if float(t) < dur - 2]
    elif len(secs) <= 3 and len(auto) > len(secs):
        secs = auto
    meters = audiolab.analyze(full)
    with ThreadPoolExecutor(6) as pool:
        stem_levels = dict(zip(files, pool.map(lambda f: audiolab.stats(f)["rms"], files.values())))
    tags = json.loads(read(os.path.join(d, "tags.json"))) if os.path.exists(os.path.join(d, "tags.json")) else []
    heard = read(os.path.join(d, "lyrics_heard.txt")).strip() if os.path.exists(os.path.join(d, "lyrics_heard.txt")) else ""
    res = {"title": title, "duration": round(dur, 1), "key": km.group(1) if km else None,
           "meter": mm.group(1) if mm else None, "score_tempo": round(qpm, 1), "groove": g,
           "harmony": harmony(chords), "chords": chords, "sections": emotion.summarize(pts, secs, dur),
           "score_sections": score_secs, "trajectory": pts, "events": emotion.events(pts), "stats": emotion.path_stats(pts),
           "meters": meters, "stem_levels": stem_levels, "tags": tags, "lyrics": lyric_times(d),
           "lyrics_heard": heard}
    with open(os.path.join(d, "analysis.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    return res


# ---------------------------------------------------------------- report
CSS = """
:root{--surface-0:#121212;--surface-1:#191919;--surface-2:#222;--line:#2e2e2e;--text-primary:#efefef;
--text-secondary:#9c9c9c;--series-a:#e76624;--series-v:#00a888;--accent:#f47230}
*{box-sizing:border-box}body{margin:0;background:var(--surface-0);color:var(--text-primary);
font:14px/1.5 -apple-system,BlinkMacSystemFont,"Inter",system-ui,sans-serif}
main{max-width:1240px;margin:0 auto;padding:28px 24px 80px}
h1{font-size:26px;margin:0 0 4px}h2{font-size:17px;margin:34px 0 10px}h3{font-size:14px;margin:18px 0 6px;color:var(--text-secondary);font-weight:600}
.sub{color:var(--text-secondary)}.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:10px;margin:18px 0}
.tile{background:var(--surface-1);border:1px solid var(--line);border-radius:10px;padding:10px 12px}
.tile b{display:block;font:600 20px ui-monospace,SFMono-Regular,Menlo,monospace}.tile span{color:var(--text-secondary);font-size:12px}
.card{background:var(--surface-1);border:1px solid var(--line);border-radius:12px;padding:16px;margin:10px 0}
.row{display:grid;grid-template-columns:minmax(0,560px) minmax(0,1fr);gap:16px;align-items:start}
@media(max-width:1000px){.row{grid-template-columns:1fr}}
table{border-collapse:collapse;width:100%;font-size:13px}th,td{text-align:left;padding:6px 8px;border-bottom:1px solid var(--line);vertical-align:top}
th{color:var(--text-secondary);font-weight:600}td.num{font-family:ui-monospace,Menlo,monospace;white-space:nowrap}
.mono{font-family:ui-monospace,SFMono-Regular,Menlo,monospace}.grid{font:13px/1.7 ui-monospace,Menlo,monospace;white-space:pre}
.legend{display:flex;gap:16px;color:var(--text-secondary);font-size:12px;margin:4px 0 6px}.sw{display:inline-block;width:14px;height:3px;border-radius:2px;vertical-align:middle;margin-right:6px}
#tip{position:fixed;pointer-events:none;background:#000c;border:1px solid var(--line);border-radius:8px;padding:8px 10px;font-size:12px;
max-width:320px;display:none;z-index:9}.notes p{margin:6px 0}.pill{display:inline-block;border:1px solid var(--line);border-radius:999px;padding:1px 8px;margin:2px;font-size:12px;color:var(--text-secondary)}
svg text{fill:var(--text-secondary);font-size:11px}details summary{cursor:pointer;color:var(--text-secondary)}
"""


def ramp(t):
    """sequential single-hue (orange) ramp on a dark surface: early = dim, late = bright"""
    a, b = (0x5a, 0x2b, 0x14), (0xff, 0xa0, 0x6a)
    c = [int(a[i] + (b[i] - a[i]) * t) for i in range(3)]
    return "#%02x%02x%02x" % tuple(c)


def mmss(t):
    return "%d:%02d" % (int(t) // 60, int(t) % 60)


def circumplex_svg(res, size=520, small=False):
    pts, pad = res["trajectory"], 40
    R = size / 2 - pad
    cx = cy = size / 2

    def X(v):
        return cx + v * R

    def Y(a):
        return cy - a * R
    s = ['<svg viewBox="0 0 %d %d" width="100%%" role="img" aria-label="Emotion trajectory of %s on the valence–arousal plane">'
         % (size, size, html.escape(res["title"]))]
    s.append('<circle cx="%d" cy="%d" r="%d" fill="none" stroke="#2e2e2e"/>' % (cx, cy, R))
    s.append('<circle cx="%d" cy="%d" r="%d" fill="none" stroke="#262626" stroke-dasharray="3 4"/>' % (cx, cy, R / 2))
    s.append('<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="#333"/>' % (cx - R, cy, cx + R, cy))
    s.append('<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="#333"/>' % (cx, cy - R, cx, cy + R))
    if not small:
        for ang, w in emotion.WORDS:
            r = R + 14
            x, y = cx + r * math.cos(math.radians(ang)), cy - r * math.sin(math.radians(ang))
            s.append('<text x="%.0f" y="%.0f" text-anchor="middle" dominant-baseline="middle">%s</text>' % (x, y, w))
        s.append('<text x="%d" y="%d" text-anchor="end">valence →</text>' % (cx + R - 4, cy - 6))
        s.append('<text x="%d" y="%d">arousal ↑</text>' % (cx + 6, cy - R + 12))
    n = len(pts)
    for i in range(1, n):
        s.append('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="%s" stroke-width="2" stroke-linecap="round"/>'
                 % (X(pts[i - 1]["v"]), Y(pts[i - 1]["a"]), X(pts[i]["v"]), Y(pts[i]["a"]), ramp(i / max(1, n - 1))))
    if not small:
        placed = []
        for sec in res["sections"]:
            p = min(pts, key=lambda q: abs(q["t"] - max(sec["t0"], pts[0]["t"])))
            x, y = X(p["v"]), Y(p["a"])
            s.append('<circle cx="%.1f" cy="%.1f" r="4" fill="#191919" stroke="#efefef" stroke-width="1.5"/>' % (x, y))
            if all(abs(x - px) > 70 or abs(y - py) > 14 for px, py in placed):   # skip labels that would collide
                s.append('<text x="%.1f" y="%.1f" style="fill:#efefef">%s %s</text>' % (x + 7, y - 6, mmss(sec["t0"]), html.escape(sec["section"])))
                placed.append((x, y))
        for i, p in enumerate(pts):
            s.append('<circle class="hit" data-i="%d" cx="%.1f" cy="%.1f" r="7" fill="transparent"/>' % (i, X(p["v"]), Y(p["a"])))
    s.append('<circle cx="%.1f" cy="%.1f" r="5" fill="%s" stroke="#191919" stroke-width="2"/>' % (X(pts[0]["v"]), Y(pts[0]["a"]), ramp(0)))
    s.append('<circle cx="%.1f" cy="%.1f" r="6" fill="%s" stroke="#191919" stroke-width="2"/>' % (X(pts[-1]["v"]), Y(pts[-1]["a"]), ramp(1)))
    s.append("</svg>")
    return "".join(s)


def timeline_svg(res, w=1180, h=260):
    pts, dur = res["trajectory"], res["duration"]
    L, Rr, T, B = 44, 14, 16, 30
    pw, ph = w - L - Rr, h - T - B

    def X(t):
        return L + t / dur * pw

    def Y(v):
        return T + (1 - (v + 1) / 2) * ph
    s = ['<svg id="tl" viewBox="0 0 %d %d" width="100%%" role="img" aria-label="Arousal and valence over time">' % (w, h)]
    for i, sec in enumerate(res["sections"]):
        if i % 2 == 0:
            s.append('<rect x="%.1f" y="%d" width="%.1f" height="%d" fill="#1e1e1e"/>' % (X(sec["t0"]), T, X(sec["t1"]) - X(sec["t0"]), ph))
        s.append('<text x="%.1f" y="%d">%s</text>' % (X(sec["t0"]) + 4, T + 12, html.escape(sec["section"])))
    for v in (-1, -0.5, 0, 0.5, 1):
        s.append('<line x1="%d" x2="%d" y1="%.1f" y2="%.1f" stroke="%s"/>' % (L, w - Rr, Y(v), Y(v), "#3a3a3a" if v == 0 else "#262626"))
        s.append('<text x="%d" y="%.1f" text-anchor="end" dominant-baseline="middle">%s</text>' % (L - 6, Y(v), ("%+.1f" % v).replace("+0.0", "0")))
    for t in range(0, int(dur) + 1, 15):
        s.append('<text x="%.1f" y="%d" text-anchor="middle">%s</text>' % (X(t), h - 10, mmss(t)))
    for e in res["events"]:
        if e["kind"].startswith("build"):
            s.append('<rect x="%.1f" y="%d" width="%.1f" height="4" rx="2" fill="#efefef" opacity=".35"/>' % (X(e["t0"]), h - B + 2, X(e["t1"]) - X(e["t0"])))
    for key, col in (("a", "var(--series-a)"), ("v", "var(--series-v)")):
        d = " ".join("%s%.1f,%.1f" % ("M" if i == 0 else "L", X(p["t"]), Y(p[key])) for i, p in enumerate(pts))
        s.append('<path d="%s" fill="none" stroke="%s" stroke-width="2" stroke-linejoin="round"/>' % (d, col))
    last = pts[-1]
    s.append('<text x="%.1f" y="%.1f" style="fill:#efefef" text-anchor="end">arousal</text>' % (X(last["t"]) - 4, Y(last["a"]) - 8))
    s.append('<text x="%.1f" y="%.1f" style="fill:#efefef" text-anchor="end">valence</text>' % (X(last["t"]) - 4, Y(last["v"]) + 16))
    s.append('<line id="xh" x1="0" x2="0" y1="%d" y2="%d" stroke="#efefef" opacity=".4" style="display:none"/>' % (T, T + ph))
    s.append('<rect id="tlhit" x="%d" y="%d" width="%d" height="%d" fill="transparent"/>' % (L, T, pw, ph))
    s.append("</svg>")
    return "".join(s)


def layers_svg(res, w=1180):
    pts, dur = res["trajectory"], res["duration"]
    names = [n for n in STEMS if pts and n in pts[0]["layers"]]
    L, row = 70, 22
    h = len(names) * row + 8
    pw = w - L - 14
    s = ['<svg viewBox="0 0 %d %d" width="100%%" role="img" aria-label="Layer levels over time">' % (w, h)]
    cw = pw / max(1, len(pts))
    for r, n in enumerate(names):
        s.append('<text x="%d" y="%d" text-anchor="end" dominant-baseline="middle">%s</text>' % (L - 8, r * row + row / 2 + 2, n))
        for i, p in enumerate(pts):
            db = p["layers"].get(n, -90)
            t = max(0.0, min(1.0, (db + 50) / 38.0))
            if t <= 0.02:
                continue
            s.append('<rect x="%.1f" y="%d" width="%.1f" height="%d" fill="%s"><title>%s %s: %.0f dB</title></rect>'
                     % (L + i * cw, r * row + 2, max(1, cw - 0.6), row - 4, ramp(t), n, mmss(p["t"]), db))
    s.append("</svg>")
    return "".join(s)


def unit(v, u):
    return "–" if v is None else "%s %s" % (v, u)


def embed(v):
    """JSON for a <script> block: no text in it can close the tag."""
    return json.dumps(v, ensure_ascii=False).replace("<", "\\u003c")


def report(res, d, notes=None, compare=()):
    pts = res["trajectory"]
    m, g, st = res["meters"], res["groove"], res["stats"]
    key = html.escape(res.get("key") or "–")
    tiles = [("Tempo", unit(g.get("bpm") or res["score_tempo"] or None, "BPM")), ("Metre", res.get("meter") or "–"),
             ("Key", key), ("Length", mmss(res["duration"])), ("Loudness", unit(m["lufs"], "LUFS")),
             ("Dynamics (LRA)", unit(m["lra"], "LU")), ("Peak-to-loudness", unit(m.get("plr"), "dB")),
             ("Stereo corr.", unit(m["corr_mean"], "")), ("Emotional range", "%.2f" % st["path_length"])]
    out = ["<!DOCTYPE html><html lang=en><head><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>",
           "<title>%s — emotion map &amp; analysis</title><style>%s</style></head><body><main>" % (html.escape(res["title"]), CSS)]
    out.append("<h1>%s</h1><div class=sub>Track analysis and emotion map · generated locally by OffBeat</div>" % html.escape(res["title"]))
    out.append("<div class=tiles>" + "".join("<div class=tile><span>%s</span><b>%s</b></div>" % (k, v) for k, v in tiles) + "</div>")
    if notes and notes.get("summary"):
        out.append("<div class='card notes'>" + "".join("<p>%s</p>" % html.escape(p) for p in notes["summary"]) + "</div>")
    out.append("<h2>Emotion map</h2><div class=row><div class=card>%s<div class=legend><span><span class=sw style='background:%s'></span>start</span><span><span class=sw style='background:%s'></span>end</span><span>○ section start</span></div></div>"
               % (circumplex_svg(res), ramp(0), ramp(1)))
    out.append("<div class=card><h3>Section by section</h3><table><tr><th>Section</th><th>Time</th><th>Feels</th><th>Valence</th><th>Arousal</th><th>Level</th></tr>")
    for s in res["sections"]:
        out.append("<tr><td>%s</td><td class=num>%s–%s</td><td>%s</td><td class=num>%+.2f</td><td class=num>%+.2f</td><td class=num>%s dB</td></tr>"
                   % (html.escape(s["section"]), mmss(s["t0"]), mmss(s["t1"]), s["word"], s["v"], s["a"], s["loud"]))
    out.append("</table><h3>Turning points</h3>")
    out.append("".join("<span class=pill>%s–%s %s</span>" % (mmss(e["t0"]), mmss(e["t1"]), e["kind"]) for e in res["events"]) or "<span class=sub>steady — no large swings</span>")
    out.append("<h3>Path</h3><div class=sub>valence %s…%s (mean %+.2f) · arousal %s…%s (mean %+.2f) · energy peak at %s, calmest at %s</div></div></div>"
               % (st["v_range"][0], st["v_range"][1], st["v_mean"], st["a_range"][0], st["a_range"][1], st["a_mean"],
                  mmss(st["peak_arousal_t"]), mmss(st["low_arousal_t"])))
    out.append("<h2>Over time</h2><div class=card><div class=legend><span><span class=sw style='background:var(--series-a)'></span>arousal (energy)</span><span><span class=sw style='background:var(--series-v)'></span>valence (brightness of mood)</span><span>light bars under the axis = builds</span></div>%s</div>" % timeline_svg(res))
    out.append("<h2>Layers</h2><div class=card><div class=sub>Level of each separated part over time (brighter = louder).</div>%s</div>" % layers_svg(res))
    if compare:
        out.append("<h2>Variants compared</h2><div class=sub>Same map and scales, one panel per song (small multiples).</div><div style='display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:12px'>")
        for c in [res] + list(compare):
            out.append("<div class=card><b>%s</b><div class=sub>%s · mean V %+.2f A %+.2f · range %.2f</div>%s</div>"
                       % (html.escape(c["title"]), mmss(c["duration"]), c["stats"]["v_mean"], c["stats"]["a_mean"], c["stats"]["path_length"], circumplex_svg(c, 300, True)))
        out.append("</div>")
    # groove
    out.append("<h2>Groove</h2><div class=card><div class=sub>%s</div><div class=grid>"
               % ("Tempo %s BPM (candidates %s) · %s · off-beats land at %s of the beat (%s)"
                  % (g["bpm"], ", ".join(str(x) for x in g["tempo_candidates"]), res.get("meter") or "–",
                     g.get("offbeat_position", "–"), g.get("swing", "–")) if g else "No drums to measure."))
    for k in ("kick", "snare/clap", "hats/shaker", "bass"):
        if k in g:
            out.append("%-12s %s\n" % (k, g[k]["pattern"]))
    out.append("</div><div class=sub>X strong · x medium · . none — one bar, %d steps; folded over the whole song.</div></div>" % g.get("grid_steps", 16))
    h = res["harmony"]
    out.append("<h2>Harmony</h2><div class=card><div>Key <b>%s</b>. Most used loops: %s</div><div class='sub mono' style='margin-top:8px'>%s</div></div>"
               % (key, " · ".join("<b>%s</b> ×%d" % (html.escape(l["loop"]), l["count"]) for l in h["loops"]) or "–",
                  html.escape(" → ".join(h["sequence"][:40]))))
    out.append("<h2>Mix</h2><div class=card><table><tr><th>Measure</th><th>Value</th></tr>")
    for k, v in (("Integrated loudness", unit(m["lufs"], "LUFS")), ("True peak", unit(m["true_peak"], "dBTP")),
                 ("Loudness range", unit(m["lra"], "LU")), ("Peak-to-loudness", unit(m.get("plr"), "dB")),
                 ("Stereo correlation (mean / min)", "%s / %s" % (unit(m["corr_mean"], ""), unit(m["corr_min"], ""))),
                 ("Bands " + " / ".join(m["band_names"]), " / ".join("–" if b is None else str(b) for b in m["bands"]) + " dB")):
        out.append("<tr><td>%s</td><td class=num>%s</td></tr>" % (k, v))
    out.append("<tr><td>Part levels (RMS)</td><td class=num>%s</td></tr>" % " · ".join("%s %.1f" % (k, v) for k, v in res["stem_levels"].items() if v is not None))
    out.append("</table></div>")
    if res["tags"]:
        out.append("<h2>What the tagger hears (every 10 s)</h2><div class=card><table><tr><th>Time</th><th>Top tags</th></tr>")
        for t in res["tags"]:
            out.append("<tr><td class=num>%s</td><td>%s</td></tr>" % (mmss(t["t"]), " · ".join("%s %.2f" % (html.escape(x["label"]), x["score"]) for x in t["tags"][1:6])))
        out.append("</table></div>")
    if res["lyrics"]:
        out.append("<h2>Vocal phrases heard</h2><div class=card><table>")
        for l in res["lyrics"]:
            out.append("<tr><td class=num>%s</td><td>%s</td></tr>" % (mmss(l["t0"]), html.escape(l["text"])))
        out.append("</table></div>")
    if notes and notes.get("sections"):
        out.append("<h2>Listening notes</h2><div class='card notes'>" + "".join("<p><b>%s</b> %s</p>" % (html.escape(k), html.escape(v)) for k, v in notes["sections"]) + "</div>")
    out.append("<h2>Method</h2><div class='card sub'><p>Valence/arousal come from a transparent rule-based model (emotion.py), not a trained classifier. "
               "Arousal = loudness 35% + onset density 25% + brightness 20% + drum share 20% (+ a small tempo term). "
               "Valence = chord quality 60% (major/maj7 positive, minor/diminished negative, from the transcribed score) + brightness 25% + tempo 15%. "
               "Fixed absolute scales, 4 s windows every 1 s, light smoothing. Treat it as a guide to how the arrangement moves, not a measurement of what a listener feels.</p></div>")
    out.append("<details class=card><summary>Data table (every second)</summary><table><tr><th>t</th><th>valence</th><th>arousal</th><th>feels</th><th>level</th><th>bright</th><th>onsets/s</th></tr>")
    for p in pts:
        out.append("<tr><td class=num>%s</td><td class=num>%+.2f</td><td class=num>%+.2f</td><td>%s</td><td class=num>%s</td><td class=num>%s</td><td class=num>%s</td></tr>"
                   % (mmss(p["t"]), p["v"], p["a"], p["word"], p["loud"], p["bright"], p["onsets"]))
    out.append("</table></details></main><div id=tip></div>")
    out.append("<script>const P=%s,LY=%s,SEC=%s,D=%s;" % (embed([[p["t"], p["v"], p["a"], p["word"], p["loud"]] for p in pts]), embed(res["lyrics"]),
                                                          embed([[s["section"], s["t0"], s["t1"]] for s in res["sections"]]), res["duration"]))
    out.append("""const tip=document.getElementById('tip');function mm(t){return Math.floor(t/60)+':'+String(Math.floor(t%60)).padStart(2,'0')}
const esc=s=>String(s).replace(/[&<>"]/g,c=>'&#'+c.charCodeAt(0)+';');function info(i){const p=P[i];const s=SEC.find(s=>p[0]>=s[1]&&p[0]<s[2]);const l=LY.filter(l=>l.t0<=p[0]+2).pop();
return `<b>${mm(p[0])}</b> · ${s?esc(s[0]):''}<br>feels <b>${p[3]}</b><br>valence ${p[1].toFixed(2)} · arousal ${p[2].toFixed(2)} · ${p[4]} dB`+(l&&p[0]-l.t1<4?`<br><span style="color:#9c9c9c">“${esc(l.text)}”</span>`:'')}
function show(e,h){tip.innerHTML=h;tip.style.display='block';tip.style.left=Math.min(innerWidth-330,e.clientX+14)+'px';tip.style.top=(e.clientY+14)+'px'}
document.querySelectorAll('.hit').forEach(c=>{c.addEventListener('mousemove',e=>show(e,info(+c.dataset.i)));c.addEventListener('mouseleave',()=>tip.style.display='none')});
const tl=document.getElementById('tl'),hit=document.getElementById('tlhit'),xh=document.getElementById('xh');
hit.addEventListener('mousemove',e=>{const r=tl.getBoundingClientRect(),sx=1180/r.width,x=(e.clientX-r.left)*sx;const t=(x-44)/(1180-58)*D;
let i=0,b=1e9;P.forEach((p,j)=>{const d=Math.abs(p[0]-t);if(d<b){b=d;i=j}});xh.setAttribute('x1',x);xh.setAttribute('x2',x);xh.style.display='';show(e,info(i))});
hit.addEventListener('mouseleave',()=>{tip.style.display='none';xh.style.display='none'});</script></body></html>""")
    path = os.path.join(d, "report.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write("".join(out))
    return path


def prepare_song(song_id, d):
    """Make an analysis dir from a library song (song.wav + its cached vocal/6-stem split)."""
    sd = os.path.join(ROOT, "outputs", "songs", song_id)
    os.makedirs(os.path.join(d, "rof"), exist_ok=True)
    os.makedirs(os.path.join(d, "stems"), exist_ok=True)
    audiolab.to_wav(os.path.join(sd, "song.wav"), os.path.join(d, "full.wav"), sr=44100)
    for n in STEMS:
        src = os.path.join(sd, "stems", n + ".wav")
        dst = os.path.join(d, "rof" if n == "vocals" else "stems", n + ".wav")
        if os.path.exists(src) and not os.path.exists(dst):
            os.symlink(src, dst)
    abc = os.path.join(sd, "score.abc")
    if os.path.exists(abc) and not os.path.exists(os.path.join(d, "score.abc")):
        shutil.copy(abc, os.path.join(d, "score.abc"))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("dir")
    ap.add_argument("--title", default="Track")
    ap.add_argument("--notes")
    ap.add_argument("--song")
    ap.add_argument("--compare", nargs="*", default=[])
    ap.add_argument("--sections", help='JSON [["name", t0], ...] to override detected sections')
    a = ap.parse_args()
    if a.song:
        prepare_song(a.song, a.dir)
    res = analyse(a.dir, a.title, json.loads(a.sections) if a.sections else None)
    comp = [json.loads(read(os.path.join(c, "analysis.json"))) for c in a.compare]
    notes = json.loads(read(a.notes)) if a.notes else None
    print(report(res, a.dir, notes, comp))
    g = res["groove"]
    print(json.dumps({"bpm": g.get("bpm"), "meter": res["meter"], "key": res["key"], "swing": g.get("swing"),
                      "stats": res["stats"], "sections": res["sections"], "events": res["events"],
                      "harmony": res["harmony"]["loops"], "lufs": res["meters"]["lufs"]}, ensure_ascii=False, indent=0))
