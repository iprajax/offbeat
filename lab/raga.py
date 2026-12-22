"""Raga and taal lenses: the likely raga / thaat of the lead vocal, and the rhythm cycle (taal) of the drums.

Jobs   raga, taal          GET  raga, ragas, raga-info, taal, taals
Data   lab/data/ragas.json (51 ragas + the 10 thaats), lab/data/taals.json (11 cycles + bol weights)

Raga lens. The lead vocal (stems/vocals.wav; separated first when missing) goes through tools/f0_track.py (numpy, via
uv) for a 50 fps pitch contour, cached as raga_f0.json. Held frames (pitch steady within ~25 cents) make the pitch-class
histogram; the contour is also cut into notes for phrase matching. The tonic (Sa) is chosen among the 12 semitones
by: how well the best raga fits with that Sa, how much Sa itself is sung, how often phrases end on it, the backing's
sustained pitch classes (a drone or pedal on Sa and Pa: tools/raga_chroma.py, cached as raga_chroma.json) and the
score's key. Each raga is then scored on allowed vs foreign notes, coverage of its own notes, vadi/samvadi prominence,
its pakad phrases (how much more often they occur than the singer's own note-to-note habits predict) and notes skipped
going up. Film and fusion songs are often in no single raga: then the verdict names the closest thaat and scale.

Taal lens. Onset strength in a bass band (< 150 Hz: kick, tabla bayan, dhol dagga) and a treble band (> 1.2 kHz:
dayan, tilli, snare, hats) at 100 fps, read from the drums stem (or the instrumental / mix). Beats are tracked by
dynamic programming at the analysed tempo, subdivided into halves and thirds, and every pulse gets a bass and treble
strength. Cycle length comes from how well the pattern repeats every N pulses; the taal from the folded pattern vs each
theka's expected bass/treble weights at every rotation (the best rotation gives the sam). Stdlib only.

Pure functions (analyze_pitch, match_raga, estimate_tonic, detect_taal, parse_abc, ...) are unit-tested on synthetic
data in tests/test_lab_raga.py.
"""
import array, json, math, os, re, shutil, statistics, subprocess, time

from audiolab import uv_python

S = None
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
RAGA_DATA = os.path.join(HERE, "data", "ragas.json")
TAAL_DATA = os.path.join(HERE, "data", "taals.json")
VERSION = 1
HOP = 0.02                       # f0 contour: 50 frames per second
FPS = 100                        # onset envelopes: 100 frames per second
SW = ["S", "r", "R", "g", "G", "m", "M", "P", "d", "D", "n", "N"]
SW_LONG = {"S": "Sa", "r": "komal Re", "R": "Re", "g": "komal Ga", "G": "Ga", "m": "Ma", "M": "tivra Ma", "P": "Pa",
           "d": "komal Dha", "D": "Dha", "n": "komal Ni", "N": "Ni"}
NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
LETTER_PC = {"c": 0, "d": 2, "e": 4, "f": 5, "g": 7, "a": 9, "b": 11}


def register(S_):
    global S
    S = S_


# ------------------------------------------------------------------------------------------------ data

_DATA = {}


def _load(path):
    m = os.path.getmtime(path)
    hit = _DATA.get(path)
    if not hit or hit[0] != m:
        with open(path, encoding="utf-8") as f:
            hit = (m, json.load(f))
        _DATA[path] = hit
    return hit[1]


def raga_db():
    return _load(RAGA_DATA)


def taal_db():
    return _load(TAAL_DATA)


def parse_swara(tok):
    """'N.' -> (11, -1), "S'" -> (0, 1), 'M' -> (6, 0); None if not a swara."""
    tok = (tok or "").strip()
    if not tok or tok[0] not in SW:
        return None
    rest = tok[1:]
    if rest and rest.strip(".'’") != "":
        return None
    octave = -rest.count(".") + rest.count("'") + rest.count("’")
    return SW.index(tok[0]), octave


def parse_phrase(text):
    """'N. R G R S' -> [(11, -1), (2, 0), (4, 0), (2, 0), (0, 0)] (unknown tokens dropped)."""
    out = []
    for tok in re.split(r"[\s,]+", text or ""):
        p = parse_swara(tok)
        if p:
            out.append(p)
    return out


def parse_pitch(name):
    """'C#', 'Db', 'd', 'B flat', 'F#m' -> pitch class; None if unreadable."""
    m = re.match(r"^\s*([A-Ga-g])\s*(#|♯|b|♭|sharp|flat)?", name or "")
    if not m:
        return None
    pc = LETTER_PC[m.group(1).lower()]
    acc = (m.group(2) or "").lower()
    if acc in ("#", "♯", "sharp"):
        pc += 1
    elif acc in ("b", "♭", "flat"):
        pc -= 1
    return pc % 12


def swaras_of(pcs):
    return [SW[p] for p in sorted(set(pcs))]


def raga_pcs(r, key="notes"):
    return set(SW.index(s) for s in r.get(key) or [] if s in SW)


# --------------------------------------------------------------------------------------- pitch features

def hz_to_cents(f):
    """Cents above MIDI 0 (so MIDI note n = n * 100)."""
    return 6900.0 + 1200.0 * math.log(f / 440.0, 2)


def stable_frames(hz, slope=25.0):
    """[(frame, cents)] for voiced frames whose neighbours sit within `slope` cents: held notes, not glides."""
    out = []
    for i in range(1, len(hz) - 1):
        a, b, c = hz[i - 1], hz[i], hz[i + 1]
        if a > 0 and b > 0 and c > 0:
            cb = hz_to_cents(b)
            if abs(hz_to_cents(c) - hz_to_cents(a)) < slope:
                out.append((i, cb))
    return out


def tuning_offset(cents):
    """Circular mean of (cents mod 100): how far the singer's grid sits from A440 equal temperament (-50..50)."""
    if not cents:
        return 0.0, 0.0
    x = sum(math.cos(2 * math.pi * (c % 100) / 100.0) for c in cents)
    y = sum(math.sin(2 * math.pi * (c % 100) / 100.0) for c in cents)
    n = float(len(cents))
    return math.atan2(y, x) / (2 * math.pi) * 100.0, math.hypot(x, y) / n


def pc_hist(cents, offset=0.0, sa=0, bins=12):
    """Share of held frames per bin, bin 0 centred on Sa (sa = pitch class, C = 0)."""
    h = [0.0] * bins
    w = 1200.0 / bins
    for c in cents:
        rel = (c - offset - sa * 100.0 + w / 2.0) % 1200.0
        h[int(rel // w) % bins] += 1.0
    tot = sum(h)
    return [v / tot for v in h] if tot else h


def rotate(h, k):
    """h is indexed by absolute pitch class; the result by semitones above k."""
    n = len(h)
    step = n // 12
    return [h[(i + k * step) % n] for i in range(n)]


def note_events(hz, hop=HOP, offset=0.0, min_frames=4, gap=0.25, hold=70.0):
    """Cut a contour into notes: [{t0, t1, midi, phrase}]. A note holds while the pitch stays within `hold` cents of
    its semitone (short excursions of 1-2 frames are tolerated); runs shorter than min_frames (glides) are dropped.
    Unvoiced gaps of `gap` seconds or more start a new phrase."""
    notes, cur, start, last_voiced, out_run = [], None, 0, -10 ** 9, 0

    def close(i_end):
        if cur is not None and i_end - start >= min_frames:
            notes.append({"t0": round(start * hop, 3), "t1": round(i_end * hop, 3), "midi": cur, "phrase": 0})

    for i, f in enumerate(hz):
        if f <= 0:
            if cur is not None and i - last_voiced > 2:
                close(last_voiced + 1)
                cur = None
            continue
        c = (hz_to_cents(f) - offset) / 100.0
        m = int(math.floor(c + 0.5))
        if cur is None:
            cur, start, out_run = m, i, 0
        elif abs(c - cur) * 100.0 > hold:
            out_run += 1
            if out_run >= 2:
                close(i - out_run + 1)
                cur, start, out_run = m, i - 1, 0
        else:
            out_run = 0
        last_voiced = i
    if cur is not None:
        close(last_voiced + 1)
    # renumber phrases by real gaps (a note's start far from the previous end)
    ph = 0
    for k, n in enumerate(notes):
        if k and n["t0"] - notes[k - 1]["t1"] >= gap:
            ph += 1
        n["phrase"] = ph
    return notes


def collapse(seq):
    out = []
    for x in seq:
        if not out or out[-1] != x:
            out.append(x)
    return out


def phrases_of(notes):
    """[[midi, ...] per phrase] with repeated notes merged."""
    out, cur, ph = [], [], None
    for n in notes:
        if n["phrase"] != ph and cur:
            out.append(collapse(cur))
            cur = []
        ph = n["phrase"]
        cur.append(n["midi"])
    if cur:
        out.append(collapse(cur))
    return out


def finals_hist(notes):
    """Pitch classes (absolute) that phrases end on, weighted by the final note's length."""
    h = [0.0] * 12
    by = {}
    for n in notes:
        by[n["phrase"]] = n
    for n in by.values():
        h[n["midi"] % 12] += min(1.5, n["t1"] - n["t0"]) + 0.2
    tot = sum(h)
    return [v / tot for v in h] if tot else h


def pitch_features(hz, hop=HOP):
    """Everything the raga lens needs from a contour, in absolute pitch classes."""
    st = stable_frames(hz)
    cents = [c for _, c in st]
    off, strength = tuning_offset(cents)
    notes = note_events(hz, hop, off)
    return {"offset": off, "tuning_strength": strength, "cents": cents, "frames": [i for i, _ in st],
            "hist12": pc_hist(cents, off, 0, 12), "notes": notes, "finals": finals_hist(notes),
            "voiced_s": round(sum(1 for f in hz if f > 0) * hop, 1), "held_s": round(len(cents) * hop, 1)}


# ---------------------------------------------------------------------------------------- raga matching

def _clip(x, lo=0.0, hi=1.0):
    return max(lo, min(hi, x))


def transitions(phrases_rel):
    """First-order statistics of the sung note sequence (pitch classes relative to Sa)."""
    first = [0.0] * 12
    tr = [[0.0] * 12 for _ in range(12)]
    for ph in phrases_rel:
        for i, m in enumerate(ph):
            first[m % 12] += 1
            if i:
                tr[ph[i - 1] % 12][m % 12] += 1
    tot = sum(first)
    first = [v / tot for v in first] if tot else first
    rows = []
    for row in tr:
        s = sum(row)
        rows.append([v / s for v in row] if s else [0.0] * 12)
    return first, rows


def count_phrase(phrases_rel, pat):
    """How often a pakad (list of pitch classes, repeats merged) occurs in the sung phrases, octave ignored."""
    k, n = len(pat), 0
    for ph in phrases_rel:
        pcs = [m % 12 for m in ph]
        for i in range(len(pcs) - k + 1):
            if pcs[i:i + k] == pat:
                n += 1
    return n


def expected_phrase(phrases_rel, pat, first, tr):
    """Expected count of a phrase under the singer's own note-to-note habits (first-order Markov)."""
    positions = sum(max(0, len(ph) - len(pat) + 1) for ph in phrases_rel)
    p = first[pat[0]]
    for a, b in zip(pat, pat[1:]):
        p *= tr[a][b]
    return positions * p


def arrivals(phrases_rel):
    """Per pitch class: (arrivals from below, arrivals from above)."""
    up, down = [0] * 12, [0] * 12
    for ph in phrases_rel:
        for a, b in zip(ph, ph[1:]):
            if b > a:
                up[b % 12] += 1
            elif b < a:
                down[b % 12] += 1
    return up, down


def pct(x):
    return "%d%%" % int(round(100 * x))


def match_raga(h, r, phrases_rel=None, stats=None):
    """Score one raga (0-100) against a 12-bin histogram relative to Sa (shares summing to 1).
    phrases_rel: sung phrases as MIDI numbers relative to Sa (for pakad and direction checks), optional.
    stats: (first, tr, up, down) precomputed from phrases_rel."""
    allowed, weak = raga_pcs(r), raga_pcs(r, "weak")
    skip = raga_pcs(r, "aroha_skip")
    light = bool(r.get("light"))
    hmax = max(h) or 1.0
    parts, ev, against = {}, [], []
    in_share = sum(h[p] for p in allowed)
    parts["notes"] = _clip((in_share - 0.75) / 0.22)
    foreign = sorted(((h[p], p) for p in range(12) if p not in allowed), reverse=True)
    excess = sum(max(0.0, v - 0.015) for v, _ in foreign)
    parts["forbidden"] = _clip(1.0 - excess * (3.0 if light else 6.0))
    for v, p in foreign:
        if v >= 0.03:
            against.append("%s is sung %s of the time but is not in %s" % (SW_LONG[SW[p]], pct(v), r["name"]))
    absent_foreign = [SW_LONG[SW[p]] for v, p in foreign if v < 0.01]
    # every non-weak note should be heard; a light raga allows many notes, so it must also show its weak ones
    # (half weight), or it would fit any melody that stays inside its wide note set
    need = {p: 1.0 for p in allowed if p not in weak}
    if light:
        need.update({p: 0.5 for p in weak})
    tot_w = sum(need.values())
    got_w = sum(w for p, w in need.items() if h[p] >= 0.02)
    parts["coverage"] = (got_w / tot_w) ** 1.5 if tot_w else 1.0
    missing = [SW_LONG[SW[p]] for p in sorted(need) if h[p] < 0.02 and need[p] == 1.0]
    vadi = parse_swara(r.get("vadi"))
    samvadi = parse_swara(r.get("samvadi"))
    if vadi:
        v = h[vadi[0]] / hmax
        sv = h[samvadi[0]] / hmax if samvadi else v
        parts["vadi"] = 0.7 * _clip(v / 0.7) + 0.3 * _clip(sv / 0.5)
        rank = sorted(range(12), key=lambda p: -h[p]).index(vadi[0]) + 1
        if rank <= 2:
            ev.append("vadi %s is the %s sung note" % (SW_LONG[SW[vadi[0]]], "most" if rank == 1 else "2nd most"))
        elif v < 0.35:
            against.append("vadi %s is weak (%s)" % (SW_LONG[SW[vadi[0]]], pct(h[vadi[0]])))
    hits = []
    if phrases_rel:
        first, tr, up, down = stats or (transitions(phrases_rel) + arrivals(phrases_rel))
        scores = []
        for text in r.get("pakad") or []:
            pat = collapse([p for p, _ in parse_phrase(text)])
            if len(pat) < 3 or any(p not in allowed for p in pat):
                continue
            n = count_phrase(phrases_rel, pat)
            e = expected_phrase(phrases_rel, pat, first, tr)
            lift = (n + 0.5) / (e + 0.5)
            hits.append({"phrase": text, "count": n, "lift": round(lift, 2)})
            scores.append(_clip(math.log(lift, 2) / 2.0) if n else 0.0)
        if scores:
            parts["phrases"] = sum(scores) / len(scores)
        dirs = []
        for p in skip:
            tot = up[p] + down[p]
            if tot >= 5:
                dirs.append(1.0 - _clip((up[p] / float(tot) - 0.3) / 0.4))
        if dirs:
            parts["direction"] = sum(dirs) / len(dirs)
    w = {"notes": 0.30, "forbidden": 0.20, "coverage": 0.20, "vadi": 0.10, "phrases": 0.15, "direction": 0.05}
    tot = sum(w[k] for k in parts)
    score = 100.0 * sum(w[k] * parts[k] for k in parts) / tot
    if light:
        score *= 0.93                    # sung freely: weaker evidence than a strict raga with the same fit
    strong = [p for p in sorted(allowed, key=lambda p: -h[p]) if h[p] >= 0.12 and p != 0]
    if strong:
        ev.insert(0, "%s strong (%s)" % (" and ".join(SW_LONG[SW[p]] for p in strong[:3]),
                                         ", ".join(pct(h[p]) for p in strong[:3])))
    distinct = [SW_LONG[SW[p]] for p in sorted(allowed) if SW[p] in ("r", "g", "M", "d", "n") and h[p] >= 0.03]
    if distinct:
        ev.append("uses %s" % ", ".join(distinct))
    key_absent = [n for n in absent_foreign if n in ("Ma", "tivra Ma", "komal Ga", "Ga", "komal Ni", "Ni", "komal Re",
                                                     "Re", "komal Dha", "Dha")]
    if key_absent:
        ev.append("%s absent" % ", ".join(key_absent[:3]))
    if missing:
        against.append("%s of %s not heard" % (", ".join(missing), r["name"]))
    for hit in sorted(hits, key=lambda x: -x["lift"]):
        if hit["count"] and hit["lift"] >= 1.5:
            ev.append("phrase %s heard %d times (%.1fx what chance predicts)" % (hit["phrase"], hit["count"], hit["lift"]))
            break
    return {"score": round(score, 1), "parts": {k: round(v, 2) for k, v in parts.items()}, "evidence": ev,
            "against": against, "phrases": hits}


def rank_ragas(h, phrases_rel=None, n=None, with_phrases=True):
    stats = None
    if phrases_rel and with_phrases:
        stats = transitions(phrases_rel) + arrivals(phrases_rel)
    out = []
    for r in raga_db()["ragas"]:
        m = match_raga(h, r, phrases_rel if with_phrases else None, stats)
        m.update({"slug": r["slug"], "name": r["name"], "thaat": r.get("thaat") or r.get("closest_thaat")})
        out.append(m)
    out.sort(key=lambda m: -m["score"])
    return out[:n] if n else out


def match_thaat(h):
    best = None
    for t in raga_db()["thaats"]:
        notes = raga_pcs(t)
        in_share = sum(h[p] for p in notes)
        missing = [SW[p] for p in sorted(notes) if h[p] < 0.02]
        extra = [SW[p] for p in range(12) if p not in notes and h[p] >= 0.03]
        score = 100.0 * (0.6 * _clip((in_share - 0.75) / 0.22) + 0.4 * (1 - len(missing) / 7.0))
        row = {"slug": t["slug"], "name": t["name"], "score": round(score, 1), "missing": missing, "extra": extra,
               "western": t.get("western")}
        if best is None or row["score"] > best["score"]:
            best = row
    return best


SCALES = [("major", (0, 2, 4, 5, 7, 9, 11)), ("natural minor", (0, 2, 3, 5, 7, 8, 10)),
          ("Dorian", (0, 2, 3, 5, 7, 9, 10)), ("Phrygian", (0, 1, 3, 5, 7, 8, 10)), ("Lydian", (0, 2, 4, 6, 7, 9, 11)),
          ("Mixolydian", (0, 2, 4, 5, 7, 9, 10)), ("harmonic minor", (0, 2, 3, 5, 7, 8, 11)),
          ("melodic minor", (0, 2, 3, 5, 7, 9, 11)), ("major pentatonic", (0, 2, 4, 7, 9)),
          ("minor pentatonic", (0, 3, 5, 7, 10)), ("double harmonic", (0, 1, 4, 5, 7, 8, 11))]
DEG = {0: "root", 1: "flat 2nd", 2: "2nd", 3: "minor 3rd", 4: "major 3rd", 5: "4th", 6: "raised 4th", 7: "5th",
       8: "flat 6th", 9: "6th", 10: "flat 7th", 11: "major 7th"}


def scale_name(used, tonic):
    """'D Dorian without the 6th' for the pitch classes (relative to Sa) that are really sung."""
    used = set(used)
    best = None
    for name, pcs in SCALES:
        pcs = set(pcs)
        miss, extra = pcs - used, used - pcs
        cost = len(miss) + 1.5 * len(extra)
        if best is None or cost < best[0]:
            best = (cost, name, miss, extra)
    _, name, miss, extra = best
    text = "%s %s" % (NAMES[tonic], name)
    if miss:
        text += " without the " + " and ".join(DEG[p] for p in sorted(miss))
    if extra:
        text += ", plus the " + " and ".join(DEG[p] for p in sorted(extra))
    return text


def estimate_tonic(h_abs, finals=None, chroma=None, declared=None, phrases_abs=None):
    """Rank the 12 pitch classes as Sa. Returns [{pc, name, score, raga, raga_score, why}] best first.
    h_abs, finals: 12-bin shares by absolute pitch class; chroma: tools/raga_chroma.py output (optional);
    declared: [(text, source)] keys the song claims (score K:, analysis, prompt), most trusted first."""
    dec = []
    for text, src in declared or []:
        pc = parse_pitch(text)
        if pc is not None:
            dec.append((pc, src))
    sustain = (chroma or {}).get("sustain") or None
    if sustain and not any(sustain):
        sustain = None
    drone = None
    if sustain:
        pair = [sustain[k] + 0.6 * max(sustain[(k + 7) % 12], 0.8 * sustain[(k + 5) % 12]) for k in range(12)]
        top = max(pair) or 1.0
        # sharpen: only the pitch classes close to the strongest Sa/Pa (or Sa/Ma) pair count as drone evidence
        drone = [_clip((v / top - 0.6) / 0.4) for v in pair]
    fmax = max(finals) if finals and max(finals) > 0 else None
    out = []
    for k in range(12):
        h = rotate(h_abs, k)
        hmax = max(h) or 1.0
        best = rank_ragas(h, None, n=1, with_phrases=False)[0]
        sa = _clip(h[0] / hmax / 0.8)
        fifth = _clip(max(h[7], h[5]) / hmax / 0.6)
        parts = {"fit": best["score"] / 100.0, "sa": sa, "fifth": fifth}
        w = {"fit": 0.45, "sa": 0.2, "fifth": 0.07}
        if fmax:
            parts["finals"] = _clip(finals[k] / fmax / 0.8)
            w["finals"] = 0.13
        if drone:
            parts["drone"] = drone[k]
            w["drone"] = 0.25
        if dec:
            parts["declared"] = 1.0 if dec[0][0] == k else (0.6 if any(pc == k for pc, _ in dec) else 0.0)
            w["declared"] = 0.07
        score = sum(w[x] * parts[x] for x in w) / sum(w.values())
        if h[0] < 0.02:
            score *= 0.6                       # Sa is almost never missing from a sung raga
        why = []
        if parts["sa"] >= 0.75:
            why.append("%s is one of the most sung notes" % NAMES[k])
        if parts.get("finals", 0) >= 0.75:
            why.append("phrases often end on %s" % NAMES[k])
        if parts.get("drone", 0) >= 0.85:
            why.append("the backing sustains %s and its fifth (drone or pedal)" % NAMES[k])
        if parts.get("declared") == 1.0:
            why.append("the %s says %s" % (dec[0][1], NAMES[k]))
        why.append("best fit with this Sa: %s (%d)" % (best["name"], round(best["score"])))
        out.append({"pc": k, "name": NAMES[k], "score": round(100 * score, 1), "raga": best["slug"],
                    "raga_name": best["name"], "raga_score": best["score"],
                    "parts": {x: round(v, 2) for x, v in parts.items()}, "why": why})
    out.sort(key=lambda x: -x["score"])
    return out


def confidence_of(top):
    if not top:
        return "low"
    s = top[0]["score"]
    margin = s - (top[1]["score"] if len(top) > 1 else 0)
    if s >= 80 and margin >= 6:
        return "high"
    if s >= 68 and margin >= 3:
        return "medium"
    return "low"


def note_roles(h):
    out = []
    for p in range(12):
        v = h[p]
        role = "strong" if v >= 0.12 else "present" if v >= 0.03 else "trace" if v >= 0.01 else "absent"
        out.append({"swara": SW[p], "name": SW_LONG[SW[p]], "share": round(v, 4), "role": role})
    return out


def raga_entry(slug):
    for r in raga_db()["ragas"]:
        if r["slug"] == slug:
            return r
    return None


def analyze(feat, chroma=None, declared=None, tonic=None, sections=None, hop=HOP):
    """Full raga lens document from pitch_features() output. tonic: force Sa (pitch class or name)."""
    t_start = time.time()
    h_abs = feat["hist12"]
    phrases_abs = phrases_of(feat["notes"])
    cands = estimate_tonic(h_abs, feat.get("finals"), chroma, declared, phrases_abs)
    if tonic is not None and tonic != "":
        pc = tonic if isinstance(tonic, int) else parse_pitch(str(tonic))
        if pc is None:
            raise ValueError("tonic must be a pitch name such as D or C#")
        chosen = next(c for c in cands if c["pc"] == pc)
        source = "user"
    else:
        chosen = cands[0]
        source = "estimated"
    sa = chosen["pc"]
    h = rotate(h_abs, sa)
    rel = [[m - sa for m in ph] for ph in phrases_abs]
    ranked = rank_ragas(h, rel)
    top = []
    for m in ranked[:3]:
        r = raga_entry(m["slug"])
        top.append({"slug": m["slug"], "name": m["name"], "thaat": m["thaat"], "score": m["score"],
                    "parts": m["parts"], "evidence": m["evidence"], "against": m["against"], "phrases": m["phrases"],
                    "aroha": r.get("aroha"), "avaroha": r.get("avaroha"), "vadi": r.get("vadi"),
                    "samvadi": r.get("samvadi"), "time": r.get("time"), "mood": r.get("mood"),
                    "light": bool(r.get("light"))})
    conf = confidence_of(ranked)
    for i, t in enumerate(top):
        t["confidence"] = conf if i == 0 else ("low" if conf != "high" else "medium")
    gap = cands[0]["score"] - (cands[1]["score"] if len(cands) > 1 else 0)
    t_conf = "high" if gap >= 8 else "medium" if gap >= 4 else "low"
    if source == "user":
        t_conf = "user"
    alternatives = []
    for c in cands[:4]:
        if c["pc"] == sa:
            continue
        alternatives.append({"tonic": c["name"], "slug": c["raga"], "name": c["raga_name"], "score": c["raga_score"],
                             "tonic_score": c["score"]})
        if len(alternatives) == 2:
            break
    thaat = match_thaat(h)
    used = [p for p in range(12) if h[p] >= 0.03]
    scale = {"swaras": [SW[p] for p in used], "name": " ".join(SW[p] for p in used),
             "western": scale_name(used, sa)}
    best = top[0] if top else None
    if best and conf in ("high", "medium"):
        verdict = "%s raga %s (Sa = %s, %s thaat): %s." % ("Likely" if conf == "high" else "Possibly", best["name"],
                                                          NAMES[sa], (best["thaat"] or "no").title(),
                                                          "; ".join(best["evidence"][:3]))
    else:
        verdict = ("Closest: %s thaat with Sa = %s (%s). Not one raga with confidence: the notes sung are %s, which "
                   "fits %s best (%d/100)%s." % (thaat["name"], NAMES[sa], scale["western"], scale["name"],
                                                  best["name"] if best else "nothing", best["score"] if best else 0,
                                                  ", typical of film and fusion melodies" if best else ""))
    secs = []
    if sections and feat.get("frames"):
        frames, cents = feat["frames"], feat["cents"]
        for s in sections:
            a, b = s["t0"], s["t1"]
            sel = [c for i, c in zip(frames, cents) if a <= i * hop < b]
            if len(sel) * hop < 3.0:
                continue
            hs = pc_hist(sel, feat["offset"], sa, 12)
            used = [SW[p] for p in range(12) if hs[p] >= 0.03]
            row = {"name": s["name"], "t0": round(a, 2), "t1": round(b, 2), "top": None, "raga_name": None,
                   "score": None, "notes": used, "held_s": round(len(sel) * hop, 1)}
            if len(used) >= 4:                  # fewer notes than that fit almost any raga
                m = rank_ragas(hs, None, n=1, with_phrases=False)[0]
                row.update({"top": m["slug"], "raga_name": m["name"], "score": m["score"]})
            secs.append(row)
    doc = {"version": VERSION, "tuning_cents": round(feat["offset"], 1),
           "tonic": {"name": NAMES[sa], "pc": sa, "hz": round(440.0 * 2 ** ((sa - 9 + feat["offset"] / 100.0) / 12.0), 2),
                     "confidence": t_conf, "source": source,
                     "candidates": [{k: c[k] for k in ("name", "pc", "score", "raga", "raga_name", "why", "parts")}
                                    for c in cands[:5]]},
           "swaras": SW, "hist12": [round(v, 4) for v in h],
           "hist72": [round(v, 4) for v in pc_hist(feat["cents"], feat["offset"], sa, 72)],
           "notes": note_roles(h), "top": top, "alternatives": alternatives, "thaat": thaat, "scale": scale,
           "confidence": conf, "verdict": verdict, "sections": secs,
           "measured": {"voiced_s": feat.get("voiced_s"), "held_s": feat.get("held_s"), "notes": len(feat["notes"]),
                        "phrases": len(phrases_abs), "tuning_strength": round(feat.get("tuning_strength") or 0, 2)},
           "match_ms": int(1000 * (time.time() - t_start))}
    return doc


# ------------------------------------------------------------------------------------------- ABC scores

MODE_FIFTHS = {"maj": 0, "ion": 0, "min": -3, "aeo": -3, "m": -3, "dor": -2, "phr": -4, "lyd": 1, "mix": -1, "loc": -5}
LETTER_FIFTHS = {"f": -1, "c": 0, "g": 1, "d": 2, "a": 3, "e": 4, "b": 5}


def key_signature(k):
    """'F' -> ({'b': -1}, (5, 'maj')); 'C#m' -> 4 sharps. Returns (accidentals by letter, (tonic pc, mode))."""
    m = re.match(r"^\s*([A-Ga-g])([#b]?)\s*([A-Za-z]*)", k or "")
    if not m or (k or "").strip().lower() in ("none", ""):
        return {}, (0, "maj")
    letter, acc, mode = m.group(1).lower(), m.group(2), m.group(3).lower()
    fifths = LETTER_FIFTHS[letter] + (7 if acc == "#" else -7 if acc == "b" else 0)
    mkey = "maj"
    for name in ("maj", "ion", "min", "aeo", "dor", "phr", "lyd", "mix", "loc"):
        if mode.startswith(name):
            mkey = name
            break
    else:
        if mode == "m":
            mkey = "m"
    n = fifths + MODE_FIFTHS[mkey]
    sig = {}
    if n > 0:
        for L in "fcgdaeb"[:min(7, n)]:
            sig[L] = 1
    elif n < 0:
        for L in "beadgcf"[:min(7, -n)]:
            sig[L] = -1
    tonic = (LETTER_PC[letter] + (1 if acc == "#" else -1 if acc == "b" else 0)) % 12
    return sig, (tonic, "min" if mkey in ("min", "aeo", "m") else mkey)


def _frac(text, default=1.0):
    m = re.match(r"^\s*(\d+)\s*/\s*(\d+)", text or "")
    return float(m.group(1)) / float(m.group(2)) if m else default


NOTE_RE = re.compile(r"(\^\^|\^|__|_|=)?([A-Ga-g])([,']*)(\d*)(/*)(\d*)")


def parse_abc(text):
    """A small ABC reader for the engine's scores: per voice, the notes and rests in order.
    Returns {unit, qpm, meter, key, key_text, voices: {name: [ev]}, order}; ev = {t, dur (quarter notes), midi|None,
    tie (tied into the next), section (the last '% label' comment), sec_i (which labelled block, 0-based), bar}. Chord symbols, decorations, grace notes and lyrics lines are skipped."""
    unit, meter, qpm, key_text = 1.0 / 8, 1.0, 120.0, "C"
    head = True
    voices, order = {}, []
    cur = None
    state = {}
    section, sec_i = None, -1

    def vstate(name):
        if name not in state:
            state[name] = {"t": 0.0, "bar": 0, "acc": {}, "meter": meter, "unit": unit, "sig": key_signature(key_text)[0]}
            voices[name] = []
            order.append(name)
        return state[name]

    for raw in (text or "").splitlines():
        line = raw.rstrip()
        s = line.strip()
        if not s:
            continue
        if s.startswith("%"):
            label = s.lstrip("%").strip().lower()
            if label and not label.startswith("%"):
                section = label
                sec_i += 1
            continue
        m = re.match(r"^([A-Za-z]):\s*(.*)$", s)
        if m:
            f, v = m.group(1), m.group(2).split("%")[0].strip()
            if f == "L":
                unit = _frac(v, unit)
                if cur:
                    vstate(cur)["unit"] = unit
            elif f == "M":
                if v.upper() in ("C", "C|"):
                    meter_v = 1.0 if v.upper() == "C" else 1.0
                else:
                    meter_v = _frac(v, 1.0)
                if cur:
                    vstate(cur)["meter"] = meter_v
                else:
                    meter = meter_v
            elif f == "Q":
                mm = re.search(r"(\d+)\s*/\s*(\d+)\s*=\s*(\d+(?:\.\d+)?)", v)
                if mm:
                    qpm = float(mm.group(3)) * (float(mm.group(1)) / float(mm.group(2))) * 4
                elif re.match(r"^\d+", v):
                    qpm = float(re.match(r"^\d+", v).group(0))
            elif f == "K":
                sig_v = key_signature(v)[0]
                if head:                     # K: ends the header and applies to every voice declared so far
                    key_text = v
                    head = False
                    for st in state.values():
                        st["sig"] = sig_v
                elif cur:
                    vstate(cur)["sig"] = sig_v
            elif f == "V":
                name = v.split()[0] if v else "1"
                if not head:
                    cur = name
                    vstate(cur)
                else:
                    vstate(name)
            elif f == "w":
                pass
            continue
        if head:
            head = False
        if cur is None:
            cur = order[0] if order else "1"
            vstate(cur)
        _parse_music(s, vstate(cur), voices[cur], section, sec_i)
    sig, (tpc, mode) = key_signature(key_text)
    return {"unit": unit, "qpm": qpm, "meter": meter, "key_text": key_text, "key": (tpc, mode),
            "voices": voices, "order": order}


def _parse_music(s, st, out, section, sec_i=0):
    i, n = 0, len(s)
    tuplet = None                            # [factor, notes left]
    chord = None
    while i < n:
        c = s[i]
        if c == '"':                          # chord symbol / annotation
            j = s.find('"', i + 1)
            i = n if j < 0 else j + 1
            continue
        if c == "!" or c == "+":
            j = s.find(c, i + 1)
            i = n if j < 0 else j + 1
            continue
        if c == "{":
            j = s.find("}", i + 1)
            i = n if j < 0 else j + 1
            continue
        if c == "%":
            break
        if c == "[" and i + 2 < n and s[i + 1].isalpha() and s[i + 2] == ":":
            j = s.find("]", i)
            fld = s[i + 1:j if j > 0 else n]
            if fld.startswith("M:"):
                st["meter"] = _frac(fld[2:], st["meter"])
            elif fld.startswith("K:"):
                st["sig"] = key_signature(fld[2:])[0]
            elif fld.startswith("L:"):
                st["unit"] = _frac(fld[2:], st["unit"])
            i = n if j < 0 else j + 1
            continue
        if c == "|" or c == ":":
            if c == "|" and not (i > 0 and s[i - 1] in "|:"):
                st["bar"] += 1
                st["acc"] = {}
            i += 1
            while i < n and s[i] in "]:|" or (i < n and s[i].isdigit() and s[i - 1] == "["):
                i += 1
            continue
        if c == "[" and i + 1 < n and s[i + 1].isdigit():
            i += 2
            continue
        if c == "(" and i + 1 < n and s[i + 1].isdigit():
            p = int(s[i + 1])
            tuplet = [{2: 1.5, 3: 2.0 / 3, 4: 0.75, 5: 0.8, 6: 2.0 / 3, 7: 6.0 / 7}.get(p, 1.0), p]
            i += 2
            continue
        if c == "[":
            chord = []
            i += 1
            continue
        if c == "]" and chord is not None:
            if chord:
                top = max(chord, key=lambda e: e["midi"])
                out.append(top)
                st["t"] += top["dur"]
            chord = None
            i += 1
            continue
        if c == "-":
            if out:
                out[-1]["tie"] = True
            i += 1
            continue
        if c in "zxZX":
            m = re.match(r"[zxZX](\d*)(/*)(\d*)", s[i:])
            num = int(m.group(1)) if m.group(1) else 1
            if c in "ZX":
                dur = num * st["meter"] * 4.0
            else:
                den = int(m.group(3)) if m.group(3) else (2 ** len(m.group(2)) if m.group(2) else 1)
                dur = num / float(den) * st["unit"] * 4.0
            if tuplet:
                dur *= tuplet[0]
                tuplet[1] -= 1
                if tuplet[1] <= 0:
                    tuplet = None
            out.append({"t": round(st["t"], 4), "dur": round(dur, 4), "midi": None, "tie": False,
                        "section": section, "sec_i": sec_i, "bar": st["bar"]})
            st["t"] += dur
            i += len(m.group(0))
            continue
        m = NOTE_RE.match(s, i)
        if m:
            acc, letter, octs, num, slashes, den = m.groups()
            L = letter.lower()
            pc = LETTER_PC[L]
            if acc:
                a = {"^": 1, "^^": 2, "_": -1, "__": -2, "=": 0}[acc]
                st["acc"][(L, letter.isupper(), octs)] = a
            else:
                a = st["acc"].get((L, letter.isupper(), octs), st["sig"].get(L, 0))
            midi = 60 + pc + a + (12 if letter.islower() else 0) + 12 * octs.count("'") - 12 * octs.count(",")
            k = int(num) if num else 1
            d = int(den) if den else (2 ** len(slashes) if slashes else 1)
            dur = k / float(d) * st["unit"] * 4.0
            if tuplet and chord is None:
                dur *= tuplet[0]
                tuplet[1] -= 1
                if tuplet[1] <= 0:
                    tuplet = None
            ev = {"t": round(st["t"], 4), "dur": round(dur, 4), "midi": midi, "tie": False, "section": section,
                  "sec_i": sec_i, "bar": st["bar"]}
            if chord is not None:
                chord.append(ev)
            else:
                out.append(ev)
                st["t"] += dur
            i = m.end()
            continue
        i += 1


def vocal_voice(score):
    """The sung voice of a parsed score: the voice named Vocal*, else the first one."""
    for name in score["order"]:
        if name.lower().startswith("voc"):
            return score["voices"][name]
    return score["voices"][score["order"][0]] if score["order"] else []


def score_notes(events, qpm):
    """Score events -> note_events()-shaped notes (ties merged, rests of a beat or more start a new phrase)."""
    spq = 60.0 / qpm
    notes, phrase, rest = [], 0, 0.0
    for e in events:
        if e["midi"] is None:
            rest += e["dur"]
            continue
        if notes and rest >= 1.0:
            phrase += 1
        if notes and rest == 0 and notes[-1].get("_tie") and notes[-1]["midi"] == e["midi"]:
            notes[-1]["t1"] = round((e["t"] + e["dur"]) * spq, 3)
            notes[-1]["_tie"] = e["tie"]
            continue
        rest = 0.0
        notes.append({"t0": round(e["t"] * spq, 3), "t1": round((e["t"] + e["dur"]) * spq, 3), "midi": e["midi"],
                      "phrase": phrase, "_tie": e["tie"]})
    for n in notes:
        n.pop("_tie", None)
    return notes


def score_features(abc_text):
    """pitch_features()-shaped dict from the written vocal melody (duration-weighted)."""
    sc = parse_abc(abc_text)
    notes = score_notes(vocal_voice(sc), sc["qpm"])
    h = [0.0] * 12
    for n in notes:
        h[n["midi"] % 12] += n["t1"] - n["t0"]
    tot = sum(h)
    return {"offset": 0.0, "tuning_strength": 1.0, "cents": [], "frames": [], "notes": notes,
            "hist12": [v / tot for v in h] if tot else h, "finals": finals_hist(notes),
            "voiced_s": round(tot, 1), "held_s": round(tot, 1), "key_text": sc["key_text"]}


# -------------------------------------------------------------------------------------------- taal lens

def bol_weights(bol):
    t = taal_db()["bols"]
    if bol in t:
        return t[bol]["bass"], t[bol]["treble"]
    return 0.3, 0.5


def taal_template(t):
    bass, treble = [], []
    for b in t["theka"]:
        x, y = bol_weights(b)
        bass.append(x)
        treble.append(y)
    return bass, treble


def vibhag_marks(t):
    """Per matra: (vibhag number 1.., mark or None)."""
    out = []
    for vi, (size, mark) in enumerate(zip(t["vibhag"], t["marks"])):
        for j in range(size):
            out.append((vi + 1, mark if j == 0 else None))
    return out


def _mean(xs):
    return sum(xs) / len(xs) if xs else 0.0


def _corr(a, b):
    n = min(len(a), len(b))
    if n < 3:
        return 0.0
    a, b = a[:n], b[:n]
    ma, mb = _mean(a), _mean(b)
    va = sum((x - ma) ** 2 for x in a)
    vb = sum((y - mb) ** 2 for y in b)
    if va <= 1e-12 or vb <= 1e-12:
        return 0.0
    return sum((x - ma) * (y - mb) for x, y in zip(a, b)) / math.sqrt(va * vb)


def onset_strength(env):
    """Energy envelope -> half-wave rectified log-energy difference, local mean removed, scaled to unit spread."""
    if not env:
        return []
    top = max(env) or 1.0
    lg = [math.log(1e-4 + v / top) for v in env]
    d = [0.0] + [max(0.0, lg[i] - lg[i - 1]) for i in range(1, len(lg))]
    w = 25
    pre = [0.0]
    for v in d:
        pre.append(pre[-1] + v)
    out = []
    for i in range(len(d)):
        a, b = max(0, i - w), min(len(d), i + w + 1)
        out.append(max(0.0, d[i] - (pre[b] - pre[a]) / (b - a)))
    sd = math.sqrt(_mean([v * v for v in out])) or 1.0
    return [v / sd for v in out]


def estimate_bpm(o, lo=60.0, hi=180.0, hint=None):
    """Autocorrelation tempo of an onset strength curve at FPS, preferring the octave nearest `hint`."""
    n = len(o)

    def corr(b):
        lag = 60.0 * FPS / b
        L, f = int(lag), lag - int(lag)
        return sum(o[i] * (o[i + L] * (1 - f) + o[i + L + 1] * f) for i in range(0, n - L - 2, 2))
    top, bpm = max((corr(b2 / 2.0), b2 / 2.0) for b2 in range(int(lo * 2), int(hi * 2) + 1))
    if hint:
        opts = [bpm / 2, bpm, bpm * 2] + [b for b in (bpm * 2 / 3, bpm * 3 / 2) if corr(b) > 0.3 * top]
        near = min(opts, key=lambda b: abs(math.log(b / hint)))
        if abs(math.log(near / hint)) < 0.08:
            bpm = near
    return bpm


def track_beats(o, period, tight=60.0):
    """Dynamic-programming beat tracker (Ellis 2007). o: onset strength at FPS; period in frames. Returns frames."""
    n = len(o)
    if n < period * 3:
        return []
    lo, hi = max(1, int(round(period * 0.6))), int(round(period * 1.6))
    pen = {d: -tight * math.log(d / period) ** 2 for d in range(lo, hi + 1)}
    score = [0.0] * n
    back = [-1] * n
    for t in range(n):
        best, bi = 0.0, -1
        for d in range(lo, min(hi, t) + 1):
            v = score[t - d] + pen[d]
            if v > best:
                best, bi = v, t - d
        score[t] = o[t] + best
        back[t] = bi
    tail = max(range(max(0, n - int(period * 1.5)), n), key=lambda t: score[t])
    beats = [tail]
    while back[beats[-1]] >= 0:
        beats.append(back[beats[-1]])
    beats.reverse()
    return beats


def pulses_from_beats(beats, level):
    """Beat frames -> pulse times (frames, float) at one matra per beat, half beat or third of a beat."""
    div = {"beat": 1, "half": 2, "third": 3}[level]
    out = []
    for a, b in zip(beats, beats[1:]):
        for k in range(div):
            out.append(a + (b - a) * k / float(div))
    if beats:
        out.append(float(beats[-1]))
    return out


def pulse_strengths(o, pulses):
    """Max onset strength near each pulse (window +-1/3 of the pulse spacing, at most 50 ms)."""
    out = []
    n = len(o)
    for k, p in enumerate(pulses):
        sp = (pulses[k + 1] - p) if k + 1 < len(pulses) else (p - pulses[k - 1] if k else 10)
        w = int(max(1, min(5, sp / 3.0)))
        i = int(round(p))
        seg = o[max(0, i - w):min(n, i + w + 1)]
        out.append(max(seg) if seg else 0.0)
    top = sorted(out)[int(len(out) * 0.95)] if out else 1.0
    top = top or 1.0
    return [min(1.5, v / top) for v in out]


def subdivision(o, beats):
    """How the beat divides: mean onset strength at 1/4, 1/3, 1/2, 2/3, 3/4 of each beat, and the triplet share
    (thirds vs. halves and quarters; about 0.3-0.4 for straight eighths/sixteenths, above 0.5 for a triplet feel)."""
    prof = {}
    for name, fr in (("q1", 0.25), ("t1", 1 / 3.0), ("h", 0.5), ("t2", 2 / 3.0), ("q3", 0.75)):
        v = []
        for a, b in zip(beats, beats[1:]):
            i = int(round(a + (b - a) * fr))
            seg = o[max(0, i - 2):i + 3]
            if seg:
                v.append(max(seg))
        prof[name] = _mean(v)
    triple = (prof["t1"] + prof["t2"]) / 2.0
    duple = max(prof["h"], (prof["q1"] + prof["q3"]) / 2.0)
    share = triple / (triple + duple) if triple + duple > 0 else 0.5
    return {k: round(v, 3) for k, v in prof.items()}, round(share, 3)


def periodicity(low, high, nmax=17):
    """r(N) for N = 2..nmax: correlation of the bass and treble pulse strengths with themselves N pulses later."""
    out = {}
    for N in range(2, nmax + 1):
        if len(low) < 3 * N:
            continue
        out[N] = 0.6 * _corr(low[:-N], low[N:]) + 0.4 * _corr(high[:-N], high[N:])
    return out


def fold(xs, N, start=0):
    acc, cnt = [0.0] * N, [0] * N
    for k, v in enumerate(xs[start:]):
        acc[k % N] += v
        cnt[k % N] += 1
    return [a / c if c else 0.0 for a, c in zip(acc, cnt)]


def template_fit(fl, fh, tb, tt):
    """Best rotation of a measured folded pattern against a theka template. Returns (score 0..1, rotation): rotation r
    means measured position r is matra 1 (the sam)."""
    N = len(tb)
    best = (-2.0, 0)
    for r in range(N):
        ml = [fl[(r + j) % N] for j in range(N)]
        mh = [fh[(r + j) % N] for j in range(N)]
        cl, ch = _corr(ml, tb), _corr(mh, tt)
        wl = 0.65 if max(tb) - min(tb) > 0.1 else 0.0
        wh = 0.35 if max(tt) - min(tt) > 0.1 else 0.0
        if wl + wh == 0:
            continue
        s = (wl * cl + wh * ch) / (wl + wh)
        if s > best[0]:
            best = (s, r)
    return max(0.0, best[0]), best[1]


def laya_fit(rate, laya):
    lo, hi = laya
    if lo <= rate <= hi:
        return 1.0
    d = math.log(lo / rate, 2) if rate < lo else math.log(rate / hi, 2)
    return _clip(1.0 - d)


def detect_taal(low_o, high_o, bpm, beats=None, levels=("beat", "half", "third")):
    """Taal lens on two onset-strength curves at FPS. Returns the analysis dict (no song fields)."""
    period = 60.0 * FPS / bpm
    if beats is None:
        comb = [a + b for a, b in zip(low_o, high_o)]
        beats = track_beats(comb, period)
    if len(beats) < 12:
        return {"taal": None, "confidence": "low", "score": 0, "candidates": [], "periodicity": [],
                "evidence": [], "note": "Too short or no steady pulse found."}
    db = taal_db()
    beat_sec = _mean([b - a for a, b in zip(beats, beats[1:])]) / FPS
    sub_prof, tri = subdivision([a + b for a, b in zip(low_o, high_o)], beats)
    # a reading in thirds of a beat needs triplet evidence; one in halves loses a little when the feel is triplet
    level_w = {"beat": 1.0, "half": 1.0 if tri < 0.55 else 0.85,
               "third": 0.6 + 0.4 * _clip((tri - 0.4) / 0.12)}
    per_level, cands, period_rows = {}, [], []
    for lv in levels:
        pulses = pulses_from_beats(beats, lv)
        lo = pulse_strengths(low_o, pulses)
        hi = pulse_strengths(high_o, pulses)
        r = periodicity(lo, hi)
        if not r:
            continue
        per_level[lv] = (pulses, lo, hi, r)
        rmax = max(r.values())
        rmed = statistics.median(r.values())
        for N, v in sorted(r.items()):
            period_rows.append({"matras": N, "pulse": lv, "r": round(v, 3)})
        rate = 60.0 / beat_sec * {"beat": 1, "half": 2, "third": 3}[lv]
        for t in db["taals"]:
            N = t["matras"]
            if N not in r:
                continue
            tb, tt = taal_template(t)
            fl, fh = fold(lo, N), fold(hi, N)
            tf, rot = template_fit(fl, fh, tb, tt)
            # repetition: the cycle should repeat about as well as the best length at this pulse; a shorter cycle
            # that divides N and repeats as well means the pattern does not need N (e.g. 8 inside 16)
            pr = _clip((r[N] - rmed) / max(1e-6, rmax - rmed))
            divs = [d for d in r if d < N and N % d == 0]
            if divs:
                best_div = max(r[d] for d in divs)
                if best_div >= r[N] - 0.02 and N >= 12:
                    pr *= 0.8
            lf = laya_fit(rate, t["laya"])
            pref = (1.0 if lv in t.get("pulses", [lv]) else 0.85) * level_w[lv]
            score = (0.5 * tf + 0.35 * pr + 0.15 * lf) * pref
            cands.append({"slug": t["slug"], "name": t["name"], "matras": N, "pulse": lv, "score": round(100 * score, 1),
                          "template": round(tf, 3), "periodicity": round(pr, 3), "r": round(r[N], 3),
                          "laya": round(lf, 2), "rotation": rot, "matras_per_min": round(rate, 1)})
    cands.sort(key=lambda c: -c["score"])
    if not cands:
        return {"taal": None, "confidence": "low", "score": 0, "candidates": [], "periodicity": period_rows,
                "evidence": [], "note": "No steady pulse found."}
    best = cands[0]
    t = next(x for x in db["taals"] if x["slug"] == best["slug"])
    pulses, lo, hi, r = per_level[best["pulse"]]
    N = t["matras"]
    tb, tt = taal_template(t)
    rot = best["rotation"]
    # sam over time: re-fit the rotation in windows of 4 cycles (sections can shift the downbeat)
    sams, w = [], 4 * N
    k = 0
    shifts = 0
    last_rot = rot
    while k < len(pulses) - 1:
        seg_l, seg_h = lo[k:k + w], hi[k:k + w]
        if len(seg_l) >= 2 * N:
            fit, rr = template_fit(fold(seg_l, N), fold(seg_h, N), tb, tt)
            rr = (rr + k) % N
            if fit >= 0.5 and rr != last_rot:
                shifts += 1
                last_rot = rr
        first = k + ((last_rot - k) % N)
        for j in range(first, min(k + w, len(pulses)), N):
            sams.append(round(pulses[j] / FPS, 3))
        k += w
    fl = fold(lo, N)
    fh = fold(hi, N)
    marks = vibhag_marks(t)
    cycle = []
    for j in range(N):
        vi, mark = marks[j]
        cycle.append({"i": j + 1, "bol": t["theka"][j], "mark": mark, "vibhag": vi,
                      "expected": {"bass": tb[j], "treble": tt[j]},
                      "measured": {"bass": round(fl[(rot + j) % N], 3), "treble": round(fh[(rot + j) % N], 3)}})
    # margin against the best reading with another cycle length (keherwa, dholak keherwa and the dhol chaal are
    # one eight-matra family: telling them apart is a detail, not a different taal)
    other = [c["score"] for c in cands if c["matras"] != best["matras"]]
    margin = best["score"] - (max(other) if other else 0)
    conf = ("high" if best["score"] >= 75 and margin >= 8 else
            "medium" if best["score"] >= 62 and margin >= 3 else "low")
    ev = ["the beat divides in %s (triplet share %.2f; 0.5 and up is a triplet feel)" % (
        "threes" if tri >= 0.52 else "twos and fours" if tri <= 0.45 else "an in-between swing", tri)]
    lens = sorted(((v, n) for n, v in r.items()), reverse=True)[:3]
    ev.append("the drum pattern repeats best every %s pulses (%s per %s)" % (
        ", ".join(str(n) for _, n in lens), "one", {"beat": "beat", "half": "half beat", "third": "third of a beat"}[best["pulse"]]))
    ev.append("folded over %d matras it matches the %s theka at %d%% (bass and treble pattern correlation)" % (
        N, t["name"], round(100 * best["template"])))
    if "0" in [m for m in t["marks"] if m]:
        kh = [c for c in cycle if c["expected"]["bass"] == 0]
        if kh:
            ev.append("bass on the khali matras averages %.2f vs %.2f elsewhere" % (
                _mean([c["measured"]["bass"] for c in kh]),
                _mean([c["measured"]["bass"] for c in cycle if c["expected"]["bass"] > 0])))
    note = t.get("western", "")
    if conf == "low":
        note = ("No clear taal: the pattern is closest to %s but the evidence is weak (the song may be in a Western "
                "groove that folds onto several cycles, or have no steady drums). %s" % (t["name"], note))
    matra_sec = beat_sec / {"beat": 1, "half": 2, "third": 3}[best["pulse"]]
    return {"taal": {"slug": t["slug"], "name": t["name"], "matras": N, "vibhag": t["vibhag"],
                     "pulse": best["pulse"], "matra_sec": round(matra_sec, 4), "western": t.get("western"),
                     "sam_is_khali": bool(t.get("sam_is_khali"))},
            "score": best["score"], "confidence": conf, "margin": round(margin, 1), "evidence": ev, "note": note,
            "candidates": cands[:8], "periodicity": period_rows, "cycle": cycle, "sams": sams,
            "first_sam": sams[0] if sams else None, "cycle_sec": round(matra_sec * N, 3), "sam_shifts": shifts,
            "beat_sec": round(beat_sec, 4), "bpm": round(60.0 / beat_sec, 2),
            "subdivision": {"profile": sub_prof, "triplet_share": tri}}


def band_envelope(path, af, sr=4000, hop=40):
    """ffmpeg-filtered mono RMS envelope at sr/hop frames per second (100 by default)."""
    r = subprocess.run([S.audiolab.FFMPEG, "-v", "error", "-i", path, "-af", "aformat=channel_layouts=mono," + af,
                        "-ar", str(sr), "-f", "f32le", "-"], capture_output=True, timeout=600)
    if r.returncode != 0:
        raise RuntimeError("ffmpeg failed: %s" % r.stderr[-300:])
    x = array.array("f")
    x.frombytes(r.stdout[:len(r.stdout) // 4 * 4])
    out = []
    for i in range(0, len(x) - hop, hop):
        seg = x[i:i + hop]
        out.append(math.sqrt(sum(v * v for v in seg) / hop))
    return out


# ------------------------------------------------------------------------------------------- song helpers

def _song(sid):
    if not sid:
        raise ValueError("song is required")
    d = S.song_dir(sid)
    if not os.path.exists(os.path.join(d, "meta.json")):
        raise ValueError("song not found: %s" % sid)
    return d


def declared_keys(d, meta):
    out = []
    m = re.search(r"^K:\s*([^\n%]+)", S.read_text(os.path.join(d, "score.abc")), re.M)
    if m:
        out.append((m.group(1).strip(), "score"))
    a = S.read_json(os.path.join(d, "analysis.json"), {}) or {}
    if isinstance(a.get("key"), str) and a["key"].strip():
        out.append((a["key"].strip(), "analysis"))
    if isinstance(meta.get("key"), str) and meta["key"].strip():
        out.append((meta["key"].strip(), "song"))
    return out


def song_sections(meta):
    secs = meta.get("sections") or []
    dur = float(meta.get("duration") or 0)
    out = []
    for i, s in enumerate(secs):
        t1 = secs[i + 1]["t"] if i + 1 < len(secs) else dur
        if t1 > s["t"]:
            out.append({"name": s.get("name") or "section", "t0": float(s["t"]), "t1": float(t1)})
    return out


def _fingerprint(path):
    st = os.stat(path)
    return "%d:%d" % (int(st.st_mtime), st.st_size)


def uv_bin():
    uv = shutil.which("uv") or "/opt/homebrew/bin/uv"
    return uv if os.path.exists(uv) else None


def np_tool(job, script, args, timeout=600):
    uv = uv_bin()
    if not uv:
        raise RuntimeError("uv is not installed (brew install uv): the pitch tools need it")
    cmd = uv_python(uv, "numpy") + [os.path.join(ROOT, "tools", script)] + list(args)
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace",
                            start_new_session=True)
    if job is not None:
        job.proc = proc
    try:
        out = proc.communicate(timeout=timeout)[0]
    except subprocess.TimeoutExpired:
        S.stop_process(proc)
        proc.communicate()
        raise RuntimeError("%s did not finish within %d minutes" % (script, timeout // 60))
    finally:
        if job is not None:
            job.proc = None
    if job is not None and job.cancel:
        raise S.Cancelled()
    if proc.returncode != 0:
        raise RuntimeError("%s failed: %s" % (script, (out or "")[-600:]))
    return out


def _ff(args, what):
    r = S.audiolab._run(args)
    if r.returncode != 0:
        raise RuntimeError("%s failed: %s" % (what, r.stderr[-400:]))


def pitch_cache(job, d, fresh=False):
    """The vocal stem's f0 contour (raga_f0.json, keyed to the stem file) and the backing chroma (raga_chroma.json)."""
    voc = os.path.join(d, "stems", "vocals.wav")
    inst = os.path.join(d, "stems", "instrumental.wav")
    f0p, chp = os.path.join(d, "raga_f0.json"), os.path.join(d, "raga_chroma.json")
    fp = _fingerprint(voc)
    f0 = None if fresh else S.read_json(f0p, None)
    tmp = os.path.join(d, ".raga")
    if not f0 or f0.get("stem") != fp:
        shutil.rmtree(tmp, ignore_errors=True)
        os.makedirs(tmp)
        try:
            mono = os.path.join(tmp, "v.wav")
            _ff(["-y", "-i", voc, "-ac", "1", "-ar", "32000", "-c:a", "pcm_s16le", mono], "pitch prep")
            out = os.path.join(tmp, "f0.json")
            np_tool(job, "f0_track.py", ["track", mono, out])
            r = S.read_json(out, {}) or {}
            f0 = {"stem": fp, "hop": r.get("hop") or HOP, "hz": r.get("hz") or [], "voiced_pct": r.get("voiced_pct"),
                  "created": time.time(), "tool": "tools/f0_track.py track"}
            S.write_json(f0p, f0)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    ch = None
    if os.path.exists(inst):
        ifp = _fingerprint(inst)
        ch = None if fresh else S.read_json(chp, None)
        if not ch or ch.get("stem") != ifp:
            shutil.rmtree(tmp, ignore_errors=True)
            os.makedirs(tmp)
            try:
                mono = os.path.join(tmp, "i.wav")
                _ff(["-y", "-i", inst, "-ac", "1", "-ar", "22050", "-c:a", "pcm_s16le", mono], "chroma prep")
                out = os.path.join(tmp, "chroma.json")
                feat = pitch_features(f0["hz"], f0["hop"])
                np_tool(job, "raga_chroma.py", [mono, out, "--tuning", "%.1f" % feat["offset"]])
                ch = S.read_json(out, {}) or {}
                ch.update({"stem": ifp, "created": time.time()})
                S.write_json(chp, ch)
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
    return f0, ch


def build_raga_doc(d, meta, f0, ch, tonic=None):
    feat = pitch_features(f0["hz"], f0.get("hop") or HOP)
    if feat["held_s"] < 4.0:
        raise ValueError("too little steady singing in the vocal stem (%.1f s held) to read a raga" % feat["held_s"])
    doc = analyze(feat, ch, declared_keys(d, meta), tonic, song_sections(meta), f0.get("hop") or HOP)
    doc["source"] = "vocal"
    abc = S.read_text(os.path.join(d, "score.abc"))
    if abc:
        try:
            sf = score_features(abc)
            if sf["held_s"] > 4:
                sv = analyze(sf, None, [(sf["key_text"], "score")], None, None)
                sv_t = analyze(sf, None, None, doc["tonic"]["pc"], None)
                doc["score_view"] = {
                    "tonic": sv["tonic"]["name"], "tonic_confidence": sv["tonic"]["confidence"],
                    "top": [{k: t[k] for k in ("slug", "name", "score")} for t in sv["top"]],
                    "hist12": sv["hist12"], "verdict": sv["verdict"],
                    "at_vocal_tonic": {"top": [{k: t[k] for k in ("slug", "name", "score")} for t in sv_t["top"]],
                                       "hist12": sv_t["hist12"]},
                    "note": "The same lens on the written vocal line (score.abc). The singer does not always follow it."}
        except Exception as e:                              # a score we cannot read is not fatal
            doc["score_view"] = {"error": str(e)[:200]}
    return doc


# -------------------------------------------------------------------------------------------------- jobs

def job_raga(job):
    sid = job.params.get("song")
    d = _song(sid)
    meta = S.read_json(os.path.join(d, "meta.json"), {}) or {}
    tonic = job.params.get("tonic")
    if tonic not in (None, "") and parse_pitch(str(tonic)) is None:
        raise ValueError("tonic must be a pitch name such as D or C#")
    plan = []
    if not os.path.exists(os.path.join(d, "stems", "vocals.wav")):
        dur = S.audiolab.duration(os.path.join(d, "song.wav"))
        plan.append(["Isolating vocals", 10 + 0.65 * dur, "__run_end__ Isolating vocals"])
    plan += [["Tracking pitch", 4, "__raga__ pitch"], ["Matching ragas", 2, "__raga__ match"]]
    job.tracker = S.Tracker(job, plan)
    t0 = time.time()
    if not os.path.exists(os.path.join(d, "stems", "vocals.wav")):
        if not os.path.exists(os.path.join(d, "song.wav")):
            raise ValueError("this song has no audio yet")
        S.separate_vocals(job, sid, os.path.join(d, "raga.log"))
    if job.cancel:
        raise S.Cancelled()
    job.detail = "tracking pitch"
    f0, ch = pitch_cache(job, d, bool(job.params.get("fresh")))
    job.tracker.line("__raga__ pitch")
    job.detail = "matching ragas"
    doc = build_raga_doc(d, meta, f0, ch, tonic)
    doc.update({"song": sid, "created": time.time(), "seconds": round(time.time() - t0, 1)})
    S.write_json(os.path.join(d, "raga.json"), doc)
    job.tracker.line("__raga__ match")
    job.result = {"song": sid, "tonic": doc["tonic"]["name"], "confidence": doc["confidence"],
                  "top": [{k: t[k] for k in ("slug", "name", "score")} for t in doc["top"]], "verdict": doc["verdict"]}


def taal_source(d, want="auto"):
    st = os.path.join(d, "stems")
    opts = {"drums": os.path.join(st, "drums.wav"), "instrumental": os.path.join(st, "instrumental.wav"),
            "mix": os.path.join(d, "song.wav")}
    if want in opts:
        if not os.path.exists(opts[want]):
            raise ValueError("this song has no %s audio" % want)
        return want, opts[want]
    for k in ("drums", "instrumental", "mix"):
        if os.path.exists(opts[k]):
            return k, opts[k]
    raise ValueError("this song has no audio yet")


def job_taal(job):
    sid = job.params.get("song")
    d = _song(sid)
    meta = S.read_json(os.path.join(d, "meta.json"), {}) or {}
    src, path = taal_source(d, str(job.params.get("source") or "auto"))
    job.tracker = S.Tracker(job, [["Reading onsets", 3, "__taal__ env"], ["Tracking beats", 3, "__taal__ beats"],
                                  ["Matching taals", 1, "__taal__ match"]])
    t0 = time.time()
    job.detail = "reading %s onsets" % src
    low = onset_strength(band_envelope(path, "lowpass=f=150,lowpass=f=150"))
    if job.cancel:
        raise S.Cancelled()
    high = onset_strength(band_envelope(path, "highpass=f=1200,highpass=f=1200"))
    job.tracker.line("__taal__ env")
    if job.cancel:
        raise S.Cancelled()
    a = S.read_json(os.path.join(d, "analysis.json"), {}) or {}
    measured = (a.get("groove") or {}).get("bpm")
    asked = (re.search(r"^Q:\s*1/4\s*=\s*(\d+)", S.read_text(os.path.join(d, "score.abc")), re.M)
             or re.search(r"(\d+)", str(meta.get("bpm") or "")))         # what was asked for, not what was played
    asked = float(asked.group(1)) if asked else 0
    comb = [x + y for x, y in zip(low, high)]
    bpm = float(measured) if measured else estimate_bpm(comb, hint=asked)
    job.detail = "tracking beats at %.1f BPM" % bpm
    beats = track_beats(comb, 60.0 * FPS / bpm)
    job.tracker.line("__taal__ beats")
    doc = detect_taal(low, high, bpm, beats)
    doc.update({"song": sid, "created": time.time(), "source": src, "bpm_source": "analysis" if measured else "estimated",
                "seconds": round(time.time() - t0, 1), "version": VERSION})
    S.write_json(os.path.join(d, "taal.json"), doc)
    job.tracker.line("__taal__ match")
    tl = doc.get("taal") or {}
    job.result = {"song": sid, "taal": tl.get("slug"), "name": tl.get("name"), "matras": tl.get("matras"),
                  "confidence": doc.get("confidence"), "score": doc.get("score")}


# --------------------------------------------------------------------------------------------- endpoints

def get_raga(params):
    d = _song(params.get("song"))
    doc = S.read_json(os.path.join(d, "raga.json"), {}) or {}
    tonic = params.get("tonic")
    if not tonic:
        return doc
    f0 = S.read_json(os.path.join(d, "raga_f0.json"), None)
    if not f0:
        raise ValueError("run the raga job on this song first")
    meta = S.read_json(os.path.join(d, "meta.json"), {}) or {}
    ch = S.read_json(os.path.join(d, "raga_chroma.json"), None)
    out = build_raga_doc(d, meta, f0, ch, tonic)
    out.update({"song": params.get("song"), "created": doc.get("created"), "rescored": True})
    return out


def _summary(r):
    return {k: r.get(k) for k in ("slug", "name", "thaat", "notes", "aroha", "avaroha", "vadi", "samvadi", "time",
                                  "slot", "mood", "light")}


def get_ragas(params):
    db = raga_db()
    q = (params.get("q") or "").strip().lower()
    th = (params.get("thaat") or "").strip().lower()
    tm = (params.get("time") or "").strip().lower()
    out = []
    for r in db["ragas"]:
        if th and (r.get("thaat") or r.get("closest_thaat") or "") != th:
            continue
        if tm and tm not in (r.get("slot") or "") and tm not in (r.get("time") or "").lower():
            continue
        if q:
            hay = " ".join([r["name"], r["slug"], " ".join(r.get("aka") or []), " ".join(r.get("mood") or []),
                            r.get("time") or "", r.get("thaat") or ""]).lower()
            if q not in hay:
                continue
        out.append(_summary(r))
    thaats = []
    for t in db["thaats"]:
        thaats.append({"slug": t["slug"], "name": t["name"], "notes": t["notes"], "western": t.get("western"),
                       "time": t.get("time"), "mood": t.get("mood"),
                       "ragas": [r["slug"] for r in db["ragas"] if (r.get("thaat") or r.get("closest_thaat")) == t["slug"]]})
    return {"ragas": out, "thaats": thaats, "swaras": SW, "swara_names": SW_LONG}


def get_raga_info(params):
    slug = (params.get("slug") or "").strip().lower()
    db = raga_db()
    for r in db["ragas"] + db["thaats"]:
        if r["slug"] == slug:
            out = dict(r)
            out["kind"] = "raga" if r in db["ragas"] else "thaat"
            out["scale"] = [{"swara": s, "name": SW_LONG[s], "semitones": SW.index(s)} for s in r["notes"]]
            if out["kind"] == "raga":
                known = {x["slug"] for x in db["ragas"]}
                out["similar"] = [s for s in r.get("similar") or [] if s in known]
            return out
    raise ValueError("unknown raga or thaat: %s" % slug)


def get_taal(params):
    d = _song(params.get("song"))
    return S.read_json(os.path.join(d, "taal.json"), {}) or {}


def get_taals(params):
    db = taal_db()
    out = []
    for t in db["taals"]:
        e = dict(t)
        tb, tt = taal_template(t)
        marks = vibhag_marks(t)
        e["cycle"] = [{"i": j + 1, "bol": t["theka"][j], "mark": marks[j][1], "vibhag": marks[j][0],
                       "expected": {"bass": tb[j], "treble": tt[j]}} for j in range(t["matras"])]
        out.append(e)
    return {"taals": out, "bols": db["bols"], "pulse_names": db.get("pulse_names")}


def CAPS():
    uv = bool(uv_bin())
    tools = getattr(S, "TOOLS", {}) if S else {}
    sep_ok = os.path.exists(tools.get("separator", "")) if tools else False
    return {
        "pitch_tools": {"installed": uv, "model": "uv + numpy pitch tracker (tools/f0_track.py, tools/raga_chroma.py)",
                        "license": "BSD (numpy), MIT/Apache-2.0 (uv)", "install": "brew install uv"},
        "separator": {"installed": sep_ok, "model": "Mel-Band RoFormer vocal separation (only when the song has no "
                                                    "vocal stem yet)", "license": "MIT"},
        "features": {"raga": uv, "taal": True},
        "ragas": len(raga_db()["ragas"]), "thaats": len(raga_db()["thaats"]), "taals": len(taal_db()["taals"]),
        "license": "No model of its own. The raga and taal data were written for this studio.",
        "limits": "Raga: reads the pitch of the separated lead vocal; ornaments (meend, andolan) and the order of "
                  "phrases are only partly captured, and many film songs use no single raga. Taal: works from drum "
                  "onsets at the analysed tempo; a plain 4/4 pop groove folds onto keherwa or teentaal alike."}


JOBS = {"raga": job_raga, "taal": job_taal}
GET = {"raga": get_raga, "ragas": get_ragas, "raga-info": get_raga_info, "taal": get_taal, "taals": get_taals}
