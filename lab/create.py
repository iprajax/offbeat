"""Create lab: hum to song, take farm, prompt coach (docs/lab/create.md, docs/LAB2.md "### create").

Jobs   hum-song, take-farm
GET    hum, farm, farms, coach
FILES  farms -> outputs/farms

Server side this is stdlib + ffmpeg. Songs are made by the studio's own YuE2 job (`S.job_song`), called in-process
with a child Job, so the length guard, take check, metadata and rights handling are exactly the normal ones.
The hum's notes come from the ROSVOT note model (singing-voice transcription). Tempo, key, bar grid and the score
are computed here.
"""
import json, math, os, random, re, shutil, statistics, threading, time

S = None
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NOTE_MODEL = os.path.join(ROOT, "models", "ROSVOT-GGUF", "rosvot-f32.gguf")
FARMS = os.path.join(ROOT, "outputs", "farms")
PROJECT = "Lab tests 2"
CHUNK = 28.0                     # the note model's pitch stage slows down sharply past ~30 s per request
MAX_HUM = 90.0                   # longer recordings are cut (a hum is a melody idea, not a song)
FILES = {"farms": FARMS}


def register(S_):
    global S
    S = S_


# ========================================================================================= music maths

NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
MAJOR = (0, 2, 4, 5, 7, 9, 11)
KK_MAJOR = (6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88)
KK_MINOR = (6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17)
# ABC key names and signatures (number of sharps > 0, flats < 0), by tonic pitch class
MAJOR_KEYS = {0: ("C", 0), 1: ("Db", -5), 2: ("D", 2), 3: ("Eb", -3), 4: ("E", 4), 5: ("F", -1), 6: ("F#", 6),
              7: ("G", 1), 8: ("Ab", -4), 9: ("A", 3), 10: ("Bb", -2), 11: ("B", 5)}
MINOR_KEYS = {0: ("Cm", -3), 1: ("C#m", 4), 2: ("Dm", -1), 3: ("Ebm", -6), 4: ("Em", 1), 5: ("Fm", -4),
              6: ("F#m", 3), 7: ("Gm", -2), 8: ("G#m", 5), 9: ("Am", 0), 10: ("Bbm", -5), 11: ("Bm", 2)}
SHARP_ORDER = "FCGDAEB"
FLAT_ORDER = "BEADGCF"
LETTER_PC = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


def hz_to_midi(f):
    return 69.0 + 12.0 * math.log(f / 440.0, 2)


def _corr(a, b):
    ma, mb = sum(a) / 12.0, sum(b) / 12.0
    num = sum((x - ma) * (y - mb) for x, y in zip(a, b))
    den = math.sqrt(sum((x - ma) ** 2 for x in a) * sum((y - mb) ** 2 for y in b))
    return num / den if den else 0.0


def detect_key(notes):
    """Krumhansl-Kessler on a duration-weighted pitch-class histogram. notes: [{t0, t1, midi}].
    Returns {tonic, mode, name, abc, confidence, candidates[3]}; confidence = best minus second correlation."""
    hist = [0.0] * 12
    for n in notes:
        hist[int(n["midi"]) % 12] += max(0.05, n["t1"] - n["t0"])
    rows = []
    for tonic in range(12):
        rot = [hist[(tonic + i) % 12] for i in range(12)]
        rows.append((_corr(rot, KK_MAJOR), tonic, "major"))
        rows.append((_corr(rot, KK_MINOR), tonic, "minor"))
    rows.sort(reverse=True)
    c, tonic, mode = rows[0]
    out = key_info(tonic, mode)
    out["confidence"] = round(rows[0][0] - rows[1][0], 3)
    out["candidates"] = [{"name": key_info(t, m)["name"], "r": round(r, 3)} for r, t, m in rows[:3]]
    return out


def key_info(tonic, mode):
    tonic %= 12
    abc, sig = (MINOR_KEYS if mode == "minor" else MAJOR_KEYS)[tonic]
    return {"tonic": tonic, "mode": mode, "abc": abc, "sig": sig,
            "name": "%s %s" % (abc.rstrip("m") if mode == "minor" else abc, mode)}


def parse_key(text):
    """'B minor', 'F# major', 'Bb min', 'E flat minor', 'C#m', 'Am' -> key_info, or None."""
    text = re.sub(r"[\s-]*(flat|sharp)\b", lambda x: "b" if x.group(1).lower() == "flat" else "#", str(text or ""), flags=re.I)
    m = re.match(r"^\s*([A-Ga-g])\s*([#b♯♭]?)(?=[\smM]|$)\s*(.*)$", text)   # not "Bhairavi" or "Dorian"
    if not m:
        return None
    pc = LETTER_PC[m.group(1).upper()] + {"#": 1, "♯": 1, "b": -1, "♭": -1, "": 0}[m.group(2)]
    rest = m.group(3).strip().lower()
    mode = "minor" if (rest.startswith("min") or rest == "m" or rest.startswith("m ") or rest.startswith("aeo")) \
        else "major"
    return key_info(pc, mode)


def key_from_style(style):
    m = re.search(r"\b([A-G][#b♯♭]?)\s*(major|minor|maj|min|m)\b", style or "")
    return parse_key(m.group(1) + " " + m.group(2)) if m else None


def bpm_from_style(style):
    m = re.search(r"(\d{2,3})\s*bpm", style or "", re.I)
    return float(m.group(1)) if m and 40 <= float(m.group(1)) <= 220 else None


def signature_map(sig):
    """letter -> accidental (+1 sharp, -1 flat) set by a key signature"""
    out = {}
    if sig > 0:
        for L in SHARP_ORDER[:sig]:
            out[L] = 1
    elif sig < 0:
        for L in FLAT_ORDER[:-sig]:
            out[L] = -1
    return out


def spell(midi, sig):
    """MIDI note -> (letter, accidental -1/0/+1, octave) in a key with `sig` sharps (>0) or flats (<0).
    Scale notes take the key signature's spelling; others are sharpened (sharp keys / C) or flattened (flat keys)."""
    sm = signature_map(sig)
    pc = midi % 12
    octave = midi // 12 - 1
    for L, base in LETTER_PC.items():
        acc = sm.get(L, 0)
        if (base + acc) % 12 == pc:
            # B# / Cb wrap the octave
            o = octave + (1 if base + acc < 0 else 0) - (1 if base + acc >= 12 else 0)
            return L, acc, o
    for L, base in LETTER_PC.items():
        if base == pc:                                      # a natural that the signature alters: =B in F major
            return L, 0, octave
    for L, base in LETTER_PC.items():
        if sig < 0 and (base - 1) % 12 == pc:
            return L, -1, octave + (1 if base - 1 < 0 else 0)
        if sig >= 0 and (base + 1) % 12 == pc:
            return L, 1, octave - (1 if base + 1 >= 12 else 0)
    raise ValueError("cannot spell %s" % midi)


def abc_pitch(letter, octave):
    """C4 -> 'C', C5 -> 'c', C6 -> "c'", C3 -> 'C,'"""
    if octave >= 5:
        return letter.lower() + "'" * (octave - 5)
    return letter + "," * (4 - octave)


def abc_len(units):
    return "" if units == 1 else str(units)


# ===================================================================================== tempo + grid

def _onsets(notes):
    return [n["t0"] for n in notes]


def _ioi_fit(iois, bpm):
    """How well inter-onset intervals sit on whole eighth notes at this tempo (0..1), simple values preferred."""
    e = 30.0 / bpm
    pref = {1: 0.9, 2: 1.0, 3: 0.8, 4: 1.0, 6: 0.85, 8: 0.95}
    tot = wsum = 0.0
    for d in iois:
        k = d / e
        r = max(1, int(round(k)))
        dev = abs(k - r) / max(1.0, r ** 0.5)
        w = 1.0
        tot += w * math.exp(-0.5 * (dev / 0.13) ** 2) * pref.get(r, 0.6)
        wsum += w
    return tot / wsum if wsum else 0.0


def detect_bpm(notes, lo=60.0, hi=180.0):
    """Tempo from note onsets: inter-onset intervals scored against an eighth-note grid, with a broad prior around
    100 BPM to settle half/double ambiguity. Returns (bpm, confidence 0..1)."""
    on = sorted(_onsets(notes))
    iois = [b - a for a, b in zip(on, on[1:]) if 0.08 < b - a < 2.5]
    if len(iois) < 3:
        return 100.0, 0.0
    rows = []
    b = lo
    while b <= hi + 1e-9:
        prior = math.exp(-0.5 * (math.log(b / 100.0, 2) / 0.6) ** 2)
        rows.append((_ioi_fit(iois, b) * (0.6 + 0.4 * prior), b))
        b += 0.5
    rows.sort(reverse=True)
    best = rows[0]
    # confidence: the margin over the best tempo that is not a near neighbour of the winner
    other = next((r for r in rows if abs(r[1] - best[1]) > 6), (0, 0))
    return round(best[1], 1), round(max(0.0, min(1.0, (best[0] - other[0]) / max(1e-6, best[0]) * 4)), 2)


def grid_phase(onsets, step):
    """Offset (seconds) of a grid of `step` seconds that the onsets sit on best (circular mean)."""
    if not onsets:
        return 0.0
    sx = sum(math.cos(2 * math.pi * t / step) for t in onsets)
    sy = sum(math.sin(2 * math.pi * t / step) for t in onsets)
    ang = math.atan2(sy, sx)
    return (ang / (2 * math.pi)) * step % step


def quantise(notes, bpm, beats_per_bar=4, unit_per_beat=8, grid_per_beat=2, pickup=None):
    """Snap notes to a grid of 1/grid_per_beat beats and place them in bars.

    Returns {"notes": [{u0, u1, midi}] in score units (unit_per_beat per beat, 8 = L:1/32 in 4/4), "bar_units",
    "offset" (seconds of the hum at unit 0), "bars", "error_ms" (mean snap distance)}. The bar line is put where
    the long notes fall on beat 1 most often (first note may be a pickup)."""
    beat = 60.0 / bpm
    step = beat / grid_per_beat
    g = unit_per_beat // grid_per_beat
    on = _onsets(notes)
    ph = grid_phase(on, step)
    snapped = []
    err = []
    for n in notes:
        q0 = int(round((n["t0"] - ph) / step))
        q1 = int(round((n["t1"] - ph) / step))
        err.append(abs((n["t0"] - ph) / step - q0) * step)
        q1 = max(q1, q0 + 1)
        snapped.append([q0, q1, int(n["midi"])])
    snapped.sort()
    clean = []
    for s in snapped:
        if clean and s[0] <= clean[-1][0]:            # two notes on one grid point: keep the longer
            if s[1] - s[0] > clean[-1][1] - clean[-1][0]:
                clean[-1] = s
            continue
        if clean and clean[-1][1] > s[0]:
            clean[-1][1] = s[0]
        clean.append(s)
    if not clean:
        return {"notes": [], "bar_units": beats_per_bar * unit_per_beat, "offset": 0.0, "bars": 0, "error_ms": 0}
    per_bar = beats_per_bar * grid_per_beat
    # bar phase: grid points per bar. Long notes start on strong beats and phrases end on bar lines (held notes and
    # notes before a rest end there); a small bonus for no pickup.
    best = None
    for p in range(per_bar):
        sc = 0.0
        for i, (q0, q1, _) in enumerate(clean):
            pos = (q0 - p) % per_bar
            w = (q1 - q0) ** 0.5
            if pos == 0:
                sc += 1.0 * w
            elif beats_per_bar % 2 == 0 and pos == per_bar // 2:
                sc += 0.5 * w
            elif pos % grid_per_beat == 0:
                sc += 0.2 * w
            nxt = clean[i + 1][0] if i + 1 < len(clean) else None
            phrase_end = nxt is None or nxt - q1 >= grid_per_beat or q1 - q0 >= 2 * grid_per_beat
            if phrase_end and (q1 - p) % per_bar == 0:
                sc += 1.0 * w
        if (clean[0][0] - p) % per_bar == 0:
            sc += 0.5
        if best is None or sc > best[0] + 1e-9:
            best = (sc, p)
    p = best[1] if pickup is None else pickup
    first = clean[0][0]
    start = first - ((first - p) % per_bar)          # the bar line at or before the first note
    out = [{"u0": (q0 - start) * g, "u1": (q1 - start) * g, "midi": m} for q0, q1, m in clean]
    bar_units = beats_per_bar * unit_per_beat
    bars = int(math.ceil(out[-1]["u1"] / float(bar_units)))
    return {"notes": out, "bar_units": bar_units, "offset": round(ph + start * step, 3), "bars": bars,
            "error_ms": round(1000 * statistics.mean(err), 1) if err else 0.0, "grid": "1/%d" % (4 * grid_per_beat)}


def fit_octave(notes, lo=57, hi=74):
    """Move the melody by whole octaves so its median sits in a comfortable sung range (default A3..D5)."""
    if not notes:
        return notes, 0
    med = statistics.median(n["midi"] for n in notes)
    shift = 0
    while med + shift < lo:
        shift += 12
    while med + shift > hi:
        shift -= 12
    return [dict(n, midi=n["midi"] + shift) for n in notes], shift


# ========================================================================================== ABC score

def bar_tokens(notes, bars, bar_units, sig, start_bar=0):
    """ABC music for `bars` bars starting at start_bar from notes in units. Notes crossing a bar line are tied.
    Returns a list of per-bar strings (no bar lines)."""
    out = []
    lo = start_bar * bar_units
    for b in range(bars):
        a0, a1 = lo + b * bar_units, lo + (b + 1) * bar_units
        toks, cur, acc_state = [], a0, {}
        for n in notes:
            s, e = max(n["u0"], a0), min(n["u1"], a1)
            if e <= s:
                continue
            if s > cur:
                toks.append("z" + abc_len(s - cur))
            L, acc, octv = spell(n["midi"], sig)
            key = (L, octv)
            sig_acc = signature_map(sig).get(L, 0)
            prev = acc_state.get(key, sig_acc)
            mark = ""
            if acc != prev:
                mark = {1: "^", -1: "_", 0: "="}[acc]
                acc_state[key] = acc
            tie = "-" if n["u1"] > a1 else ""
            toks.append(mark + abc_pitch(L, octv) + abc_len(e - s) + tie)
            cur = e
        if cur < a1:
            toks.append("z" + abc_len(a1 - cur))
        out.append("".join(toks))
    return out


def rest_bars(bars, bar_units):
    return ["z%d" % bar_units] * bars


def lyric_sections(lyrics):
    """[(name, [lines])] from [Section] tags; text without tags counts as one verse."""
    secs, cur = [], None
    for line in (lyrics or "").splitlines():
        t = line.strip()
        m = re.match(r"^\[([^\]]+)\]$", t)
        if m:
            cur = [m.group(1).strip().lower(), []]
            secs.append(cur)
        elif t:
            if cur is None:
                cur = ["verse", []]
                secs.append(cur)
            cur[1].append(t)
    return [(n, l) for n, l in secs]


SUNG = ("verse", "chorus", "pre-chorus", "prechorus", "bridge", "hook", "refrain")
UNSUNG = ("intro", "outro", "inst", "interlude", "solo", "break", "drop", "build", "alap", "alaap")


def section_label(name):
    n = name.lower()
    for s in SUNG:
        if n.startswith(s):
            return "pre-chorus" if s == "prechorus" else s
    return "chorus" if n.startswith(("mukhda", "sthayi", "pallavi")) else None


def phrases(notes, bar_units, max_bars=2):
    """Split a melody into phrases at rests of a beat or more, or every max_bars bars. Returns lists of notes."""
    out, cur = [], []
    for i, n in enumerate(notes):
        if cur:
            gap = n["u0"] - cur[-1]["u1"]
            if gap >= bar_units // 4 or n["u0"] // (bar_units * max_bars) != cur[0]["u0"] // (bar_units * max_bars):
                out.append(cur)
                cur = []
        cur.append(n)
    if cur:
        out.append(cur)
    return out


VOCABLES = {"verse": "la", "chorus": "na", "bridge": "oh", "hook": "na", "pre-chorus": "da", "refrain": "na"}


def vocable_lyrics(plan, notes, bar_units):
    """Lyrics for a wordless take: one vocable per note, a line per phrase, a section tag per score section."""
    ph = phrases(notes, bar_units)
    out = []
    for name in plan:
        syl = VOCABLES.get(name, "la")
        out.append("[%s]" % name.title())
        for p in ph:
            out.append(" ".join([syl] * len(p)))
        out.append("")
    return "\n".join(out).strip()


def build_score(q, key, bpm, plan, intro_bars=1, outro_bars=1, beats_per_bar=4):
    """The studio's score format (as YuE2 writes it): L:1/32, Vocal + Ins voices, '% section' labels, 4 bars a line.
    plan: sung section names in order; each gets the whole hum melody. The intro/outro play the melody's first/last
    bars on the Ins voice with the Vocal resting (YuE2 hums through intro/outro labels anyway).
    Returns (abc, timeline) where timeline lists every written vocal note in score seconds."""
    notes, bar_units, bars = q["notes"], q["bar_units"], max(1, q["bars"])
    sig = key["sig"]
    head = ["X:1", "T:", "M:%d/4" % beats_per_bar, "L:1/32", "Q:1/4=%d" % int(round(bpm)),
            'V: Vocal clef=treble name="Vocal Melody" snm="Vocal"',
            'V: Ins clef=treble name="Ins Melody" snm="Inst."', "K:" + key["abc"]]
    body = []
    unit_s = 60.0 / bpm / 8.0
    timeline = []
    pos = 0          # bar index in the song

    def block(label, vocal_bars, ins_bars):
        if label:
            body.append("% " + label)
        for i in range(0, len(vocal_bars), 4):
            v = vocal_bars[i:i + 4]
            ins = ins_bars[i:i + 4] if ins_bars else None
            body.append("V: Vocal")
            body.append("|".join(v) + "|")
            body.append("V: Ins")
            body.append(("|".join(ins) + "|") if ins else "Z%d|" % len(v) if len(v) > 1 else "Z|")
    if intro_bars:
        ib = min(intro_bars, bars)
        block("intro", rest_bars(ib, bar_units), bar_tokens(notes, ib, bar_units, sig))
        pos += ib
    sections = []
    for name in plan:
        sections.append({"name": name, "bar0": pos, "bars": bars})
        block(name, bar_tokens(notes, bars, bar_units, sig), None)
        for n in notes:
            timeline.append({"t0": round((pos * bar_units + n["u0"]) * unit_s, 3),
                             "t1": round((pos * bar_units + n["u1"]) * unit_s, 3), "midi": n["midi"],
                             "section": name})
        pos += bars
    if outro_bars:
        ob = min(outro_bars, bars)
        block("outro", rest_bars(ob, bar_units), bar_tokens(notes, ob, bar_units, sig, start_bar=bars - ob))
        pos += ob
    abc = "\n".join(head + body) + "\n"
    return abc, timeline, {"bars": pos, "seconds": round(pos * bar_units * unit_s, 2), "sections": sections}


def plan_sections(lyrics, q, bpm, max_seconds, intro_bars=1, outro_bars=1):
    """Which sung sections the score gets: the lyric sections in order (each one the whole hum melody) as long as
    the song stays within max_seconds; with no lyrics, verse + chorus (or just verse when that is too long).
    Returns (plan names, lyrics to send, dropped section count)."""
    bar_s = q["bar_units"] * 60.0 / bpm / 8.0
    mel_s = max(1, q["bars"]) * bar_s
    room = max_seconds - (intro_bars + outro_bars) * bar_s + S.LEAD / float(S.FPS)
    fit = max(1, int(room // mel_s)) if mel_s > 0 else 1
    secs = lyric_sections(lyrics)
    # words under any other tag ([Antara], [Rap], ...) are a verse; under [Intro] & co. only when nothing else is sung
    sung = [(n, section_label(n) or "verse", l) for n, l in secs
            if section_label(n) or (l and not n.startswith(UNSUNG))] or [(n, "verse", l) for n, l in secs if l]
    if not sung:
        return ["verse", "chorus"][:min(2, fit)], None, 0
    keep = sung[:fit]
    text = "\n\n".join("[%s]\n%s" % ((n if n.startswith(SUNG) else lab).title(), "\n".join(l)) for n, lab, l in keep)
    return [lab for _, lab, _ in keep], text if any(l for _, _, l in keep) else None, len(sung) - len(keep)


# ===================================================================================== melody agreement

def _wrap(d):
    """semitone difference folded into -6..+5 (octave errors do not count)"""
    return ((int(round(d)) + 6) % 12) - 6


def _overlap(a0, a1, b0, b1):
    return max(0.0, min(a1, b1) - max(a0, b0))


def time_locked(expected, sung, slack=0.15, lag=0.0):
    """Each written note (moved by `lag` seconds) against the sung note that overlaps it most. sung must be sorted
    by t0. Returns per-note semitone differences (None = nothing sung there)."""
    import bisect
    starts = [x["t0"] for x in sung]
    longest = max([x["t1"] - x["t0"] for x in sung] or [0.0])
    diffs = []
    for e in expected:
        e0, e1 = e["t0"] + lag - slack, e["t1"] + lag + slack
        best, bo = None, 0.0
        i = bisect.bisect_left(starts, e0 - longest)
        while i < len(sung) and sung[i]["t0"] <= e1:
            o = _overlap(e0, e1, sung[i]["t0"], sung[i]["t1"])
            if o > bo:
                best, bo = sung[i], o
            i += 1
        diffs.append(None if best is None else best["midi"] - e["midi"])
    return diffs


def _near(diffs):
    """(score, shift): exact matches count 1, a semitone off 0.25 (stepwise tunes make near misses cheap)"""
    k = best_shift(diffs)
    ex = sum(1 for d in diffs if d is not None and _wrap(d - k) == 0)
    nr = sum(1 for d in diffs if d is not None and abs(_wrap(d - k)) == 1)
    return ex + 0.25 * nr, k


def best_lag(expected, sung, reach=3.0, step=0.05):
    """Time offset (s) of the take against the written notes that lines up the most notes. Every offset within the
    note-overlap slack scores the same, so the middle of the best plateau is taken."""
    n = int(round(reach / step))
    rows = [(_near(time_locked(expected, sung, lag=i * step))[0], i) for i in range(-n, n + 1)]
    top = max(r[0] for r in rows)
    best = [i for h, i in rows if h == top]
    runs, cur = [], [best[0]]                  # contiguous runs of best offsets; take the longest, then its middle
    for i in best[1:]:
        if i == cur[-1] + 1:
            cur.append(i)
        else:
            runs.append(cur)
            cur = [i]
    runs.append(cur)
    run = max(runs, key=lambda r: (len(r), -min(abs(x) for x in r)))
    return round(run[len(run) // 2] * step, 2)


def best_shift(diffs):
    """Transposition (-6..5, octave-folded) under which most notes match exactly (then within a semitone)."""
    vals = [d for d in diffs if d is not None]
    if not vals:
        return 0
    return max(range(-6, 6), key=lambda k: (sum(1 for d in vals if _wrap(d - k) == 0),
                                            sum(1 for d in vals if abs(_wrap(d - k)) <= 1), -abs(k)))


def nw_align(exp_p, sung_p, shift, gap=-1.0):
    """One-to-one global alignment (Needleman-Wunsch) of two pitch sequences, octave-folded: exact +2, within a
    semitone +1, else -1; gaps -1. Returns for each expected index the aligned sung index or None. Tolerates timing
    drift and extra/missing notes without letting one sung note answer for many written ones."""
    n, m = len(exp_p), len(sung_p)

    def sc(i, j):
        d = abs(_wrap(sung_p[j] - exp_p[i] - shift))
        return 2.0 if d == 0 else 1.0 if d <= 1 else -1.0
    D = [[0.0] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        D[i][0] = i * gap
    for j in range(1, m + 1):
        D[0][j] = j * gap
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            D[i][j] = max(D[i - 1][j - 1] + sc(i - 1, j - 1), D[i - 1][j] + gap, D[i][j - 1] + gap)
    al = [None] * n
    i, j = n, m
    while i > 0 and j > 0:
        if D[i][j] == D[i - 1][j - 1] + sc(i - 1, j - 1):
            al[i - 1] = j - 1
            i, j = i - 1, j - 1
        elif D[i][j] == D[i - 1][j] + gap:
            i -= 1
        else:
            j -= 1
    return al


def _sign(x):
    return (x > 0) - (x < 0)


def sequence_scores(exp_p, sung_p, shift):
    """note match (within a semitone, octave-folded), contour (direction of each step) and interval (step size
    within a semitone) agreement along a one-to-one alignment, in % of the written notes / steps."""
    al = nw_align(exp_p, sung_p, shift)
    rep, hit = [], 0
    for i, j in enumerate(al):
        if j is None:
            rep.append(None)
            continue
        rep.append(sung_p[j] - shift)
        hit += abs(_wrap(sung_p[j] - exp_p[i] - shift)) <= 1
    con = itv = tot = 0
    for i in range(len(exp_p) - 1):
        e = exp_p[i + 1] - exp_p[i]
        tot += 1
        if rep[i] is None or rep[i + 1] is None:
            continue
        sd = rep[i + 1] - rep[i]
        sd = _wrap(sd) if abs(e) <= 6 else sd
        con += _sign(sd) == _sign(e)
        itv += abs(sd - e) <= 1
    n = float(len(exp_p)) or 1.0
    return {"note_pct": round(100 * hit / n, 1), "contour_pct": round(100.0 * con / tot, 1) if tot else None,
            "interval_pct": round(100.0 * itv / tot, 1) if tot else None, "steps": tot}


def melody_agreement(expected, sung, shuffles=20, seed=7, lag=None, reach=3.0):
    """How closely a take's sung melody follows the written (hummed) one. expected: [{t0, t1, midi}] in score
    seconds; sung: [{t0, t1, midi}] in audio seconds. First finds the take's time offset (lag, within +-reach s),
    then reports a time-locked view (note under note) and a sequence view (one-to-one alignment, drift tolerant),
    each next to a chance level: the same rhythm with the written pitches shuffled (lag searched the same way)."""
    if not expected:
        return {"error": "no written notes"}
    sung = sorted([x for x in sung if x.get("midi")], key=lambda x: x["t0"])
    if lag is None:
        lag = best_lag(expected, sung, reach)
    lo, hi = expected[0]["t0"] + lag - 1.0, expected[-1]["t1"] + lag + 1.0
    win = [x for x in sung if x["t1"] > lo and x["t0"] < hi]
    diffs = time_locked(expected, win, lag=lag)
    _, k = _near(diffs)
    got = [d for d in diffs if d is not None]
    near = sum(1 for d in got if abs(_wrap(d - k)) <= 1)
    exact = sum(1 for d in got if _wrap(d - k) == 0)
    exp_p = [e["midi"] for e in expected]
    sung_p = [x["midi"] for x in win]
    seq = sequence_scores(exp_p, sung_p, k)
    rng = random.Random(seed)
    ch_t, ch_s = [], []
    for _ in range(shuffles):
        sh = exp_p[:]
        rng.shuffle(sh)
        fake = [dict(e, midi=p) for e, p in zip(expected, sh)]
        fl = best_lag(fake, sung, reach, step=0.1)
        fd = time_locked(fake, sung, lag=fl)
        _, fk = _near(fd)
        ch_t.append(100.0 * sum(1 for d in fd if d is not None and _wrap(d - fk) == 0) / len(expected))
        ch_s.append(sequence_scores(sh, sung_p, fk)["note_pct"])
    n = float(len(expected))
    return {"notes_written": len(expected), "notes_sung": len(win), "covered_pct": round(100 * len(got) / n, 1),
            "lag_s": lag, "shift": k,
            "time_locked": {"within_1_pct": round(100 * near / n, 1), "exact_pct": round(100 * exact / n, 1)},
            "sequence": seq,
            "chance": {"time_locked_exact_pct": round(statistics.mean(ch_t), 1) if ch_t else None,
                       "sequence_note_pct": round(statistics.mean(ch_s), 1) if ch_s else None}}


def transcription_accuracy(truth, got, tol_on=0.15):
    """For test hums with known notes: share of true notes found (onset within tol_on s) with the right pitch
    (exactly / within a semitone, after the best octave-folded shift), and extra notes."""
    used, exact, near, found = set(), 0, 0, 0
    diffs = []
    for t in truth:
        cand = [(abs(g["t0"] - t["t0"]), i) for i, g in enumerate(got) if i not in used and abs(g["t0"] - t["t0"]) <= tol_on]
        if not cand:
            diffs.append(None)
            continue
        _, i = min(cand)
        used.add(i)
        found += 1
        diffs.append(got[i]["midi"] - t["midi"])
    k = best_shift(diffs)
    for d in diffs:
        if d is not None:
            exact += _wrap(d - k) == 0
            near += abs(_wrap(d - k)) <= 1
    n = float(len(truth)) or 1.0
    return {"truth": len(truth), "got": len(got), "onsets_found_pct": round(100 * found / n, 1),
            "pitch_exact_pct": round(100 * exact / n, 1), "pitch_within_1_pct": round(100 * near / n, 1),
            "extra": len(got) - found, "shift": k}


# ========================================================================================== plumbing

def ff(args, what="ffmpeg", timeout=600):
    r = S.audiolab._run(args, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError("%s failed: %s" % (what, r.stderr[-400:]))
    return r


def check_cancel(job):
    if job.cancel:
        raise S.Cancelled()


def mark(job, name):
    """end the outer tracker stage whose marker is '__create__ <name>'"""
    check_cancel(job)
    if job.tracker:
        job.tracker.line("__create__ " + name)


def run_child(job, runner, params, label):
    """Run a studio job function (e.g. S.job_song) in this process on a child Job, under the engine lock the parent
    already holds. A watcher thread copies the child's stage into the parent's detail, shares the running engine
    process (so Cancel on the parent kills it) and passes cancellation down, also to a process that started after it."""
    child = S.Job(params.get("_kind", "song"), dict((k, v) for k, v in params.items() if k != "_kind"))
    child.status, child.started = "running", time.time()
    stop = threading.Event()
    stopped = []

    def watch():
        while not stop.wait(0.4):
            proc = job.proc = child.proc
            if job.cancel:
                child.cancel = True
                if proc and proc not in stopped:
                    stopped.append(proc)
                    S.stop_process(proc)
            if child.tracker:
                try:
                    child.tracker.tick()
                except Exception:
                    pass
            bits = [label, child.stage or ""]
            if child.detail and child.detail != child.stage:
                bits.append(child.detail)
            job.detail = " · ".join(b for b in bits if b)
    th = threading.Thread(target=watch, daemon=True)
    th.start()
    try:
        runner(child)
        child.status = "done"
    except Exception:
        child.status = "cancelled" if job.cancel else "failed"
        if job.cancel:
            raise S.Cancelled()
        raise
    finally:
        stop.set()
        th.join(2)
        job.proc = None
        child.cleanup()
    return child


def song_seconds(p, abc=None):
    """Expected wall time of one YuE2 create job with its take check (the studio's own stage estimates)."""
    seconds = S.expected_seconds(p, abc)
    plan_needed = (p.get("cot") or "full") != "off" and not abc
    plan = S.song_plan(p, plan_needed, seconds, int(p.get("steps") or 8))
    t = sum(x[1] for x in plan)
    if plan_needed and p.get("length_guard", True) not in (False, "false", 0):
        t += S.RATES["load_s"]
    if p.get("auto_check", True) not in (False, "false", 0):
        t += 35 + 0.7 * seconds
    return t


def silences_of(wav):
    peak = S.audiolab.stats(wav).get("peak")
    thr = int(round(max(-50.0, min(-28.0, (peak if peak is not None else -6.0) - 32.0))))
    return S.audiolab.silences(wav, noise_db=thr, min_len=0.3)


def plan_chunks(duration, silences, max_len=CHUNK):
    """Cut a recording into pieces of at most max_len s, cutting in the middle of silences where possible."""
    if duration <= max_len:
        return [(0.0, duration)]
    cuts = [((a + (b if b is not None else duration)) / 2.0) for a, b in silences]
    out, start = [], 0.0
    while duration - start > max_len:
        ok = [c for c in cuts if start + 4.0 < c <= start + max_len]
        end = ok[-1] if ok else start + max_len
        out.append((start, end))
        start = end
    out.append((start, duration))
    return out


def read_notes(job, wav, tmp, log_path, label="Reading notes"):
    """ROSVOT notes [{t0, t1, midi}] for a mono recording (pieces of at most 28 s, one engine session)."""
    if not os.path.exists(NOTE_MODEL):
        raise RuntimeError("the note-reading model is not installed (audiocpp_model_manager install rosvot_f32)")
    dur = S.audiolab.duration(wav)
    chunks = plan_chunks(dur, silences_of(wav))
    ind, outd = os.path.join(tmp, "in"), os.path.join(tmp, "out")
    shutil.rmtree(ind, ignore_errors=True)
    shutil.rmtree(outd, ignore_errors=True)
    os.makedirs(ind)
    os.makedirs(outd)
    names = []
    for i, (a, b) in enumerate(chunks):
        name = "c%03d" % i
        ff(["-y", "-ss", "%.3f" % a, "-t", "%.3f" % (b - a), "-i", wav, "-ac", "1", "-ar", "24000", "-c:a", "pcm_s16le",
            os.path.join(ind, name + ".wav")], "chunking")
        names.append(name)
    S.run_cli(job, S.tool_args("rosvot", NOTE_MODEL, "midi") + [
        "--batch-audio-dir", ind, "--out-dir", outd, "--request-option", "output_format=json"], label, log_path)
    notes = []
    for name, (a, b) in zip(names, chunks):
        data = S.read_json(os.path.join(outd, name + ".json"), {}) or {}
        if "notes" not in data and isinstance(data.get("data"), dict):
            data = data["data"]
        for n in data.get("notes") or []:
            p = int(n.get("pitch") or 0)
            t0, t1 = a + float(n["start"]), min(b, a + float(n["end"]))
            if p > 0 and t1 - t0 >= 0.06:
                notes.append({"t0": round(t0, 3), "t1": round(t1, 3), "midi": p})
    shutil.rmtree(ind, ignore_errors=True)
    shutil.rmtree(outd, ignore_errors=True)
    notes.sort(key=lambda n: n["t0"])
    return notes


def clean_hum_notes(notes, min_len=0.09):
    """Drop blips and merge a note split in two by the reader (same pitch, touching, second one very short)."""
    out = []
    for n in notes:
        if n["t1"] - n["t0"] < min_len:
            if out and n["midi"] == out[-1]["midi"] and n["t0"] - out[-1]["t1"] < 0.03:
                out[-1]["t1"] = n["t1"]
            continue
        out.append(dict(n))
    return out


# ========================================================================================= 16. hum to song

def resolve_hum(p):
    """-> (path, description). `upload` (a file from /api/upload: webm/ogg/wav/m4a/mp3...) or `song` (a library
    song: its separated vocal when it has one, else the mix), optionally cut to start..end seconds."""
    up = (p.get("upload") or "").strip()
    if up:
        path = os.path.join(S.UPLOADS, os.path.basename(up))
        if not os.path.isfile(path):
            raise ValueError("upload not found: %s" % up)
        return path, "upload " + os.path.basename(up)
    sid = (p.get("song") or p.get("source") or "").strip()
    if sid:
        d = S.song_dir(sid)
        voc = os.path.join(d, "stems", "vocals.wav")
        if os.path.exists(voc):
            return voc, "vocal stem of " + sid
        if os.path.exists(os.path.join(d, "song.wav")):
            return os.path.join(d, "song.wav"), "mix of " + sid
        raise ValueError("song not found: %s" % sid)
    raise ValueError("record or upload a hum first (upload), or pick a library song (song)")


def prepare_hum(src, out, start=None, end=None):
    """Decode anything ffmpeg reads to mono 44.1 kHz, cut, high-pass the rumble, peak to -3 dBFS."""
    args = ["-y"]
    if start:
        args += ["-ss", "%.3f" % float(start)]
    args += ["-i", src]
    length = float(end) - float(start or 0) if end else MAX_HUM
    if length <= 0:
        raise ValueError("the end must come after the start")
    args += ["-t", "%.3f" % min(length, MAX_HUM)]
    raw = out[:-4] + "-raw.wav"
    ff(args + ["-ac", "1", "-ar", "44100", "-af", "highpass=f=70", "-c:a", "pcm_s16le", raw], "decoding the hum")
    peak = S.audiolab.stats(raw).get("peak")
    gain = -3.0 - peak if peak is not None and peak > -80 else 0.0
    ff(["-y", "-i", raw, "-af", "volume=%.2fdB" % gain, "-c:a", "pcm_s16le", out], "levelling the hum")
    os.remove(raw)
    dur = S.audiolab.duration(out)
    if dur < 2.0:
        raise ValueError("the recording is too short (%.1f s): hum at least a few bars" % dur)
    return dur


def hum_to_score(notes, p):
    """Everything between the note list and the score: tempo, key, grid, octave, sections, lyrics."""
    if len(notes) < 4:
        raise ValueError("found only %d notes in the recording: hum louder or closer, one clear note at a time"
                         % len(notes))
    style = p.get("style") or ""
    bpm_src = "given"
    bpm = float(p["bpm"]) if p.get("bpm") not in (None, "", "auto") else None
    bpm_conf = None
    if not bpm and p.get("bpm") != "auto" and bpm_from_style(style):
        bpm, bpm_src = bpm_from_style(style), "style"
    if not bpm:
        bpm, bpm_conf = detect_bpm(notes)
        bpm_src = "detected"
    lo, hi = float(p.get("bpm_min") or 60), float(p.get("bpm_max") or 180)
    if bpm <= 0 or not 0 < lo <= hi:
        raise ValueError("the tempo must be a positive number of BPM")
    grid = int(p.get("grid") or 2)
    if grid not in (1, 2, 4, 8):
        raise ValueError("grid must be 1, 2, 4 or 8 steps a beat")
    while bpm < lo:
        bpm *= 2
    while bpm > hi:
        bpm /= 2
    found = detect_key(notes)
    key, key_src = found, "detected"
    if p.get("key") not in (None, "", "auto"):
        given = parse_key(p["key"])
        if not given:
            raise ValueError("unknown key: %s (try 'A minor' or 'Eb major')" % p["key"])
        key, key_src = given, "given"
    elif p.get("key") != "auto" and key_from_style(style):
        key, key_src = key_from_style(style), "style"
    shift = 0
    if key_src in ("given", "style"):
        # transpose the hum into the asked key (nearest way round)
        shift = _wrap(key["tonic"] - found["tonic"] + (3 if found["mode"] == "major" and key["mode"] == "minor" else
                                                         -3 if found["mode"] == "minor" and key["mode"] == "major"
                                                         else 0))
        notes = [dict(n, midi=n["midi"] + shift) for n in notes]
    q = quantise(notes, bpm, grid_per_beat=grid)
    octave = p.get("octave")
    if octave in (None, "", "auto"):
        q["notes"], oshift = fit_octave(q["notes"])
    else:
        oshift = 12 * int(octave)
        q["notes"] = [dict(n, midi=n["midi"] + oshift) for n in q["notes"]]
    max_s = float(p.get("max_seconds") or 45)
    intro = int(p.get("intro_bars", 1))
    outro = int(p.get("outro_bars", 1))
    lyrics = (p.get("lyrics") or "").strip()
    plan, lyr, dropped = plan_sections(lyrics, q, bpm, max_s, intro, outro)
    vocables = lyr is None
    if vocables:
        lyr = vocable_lyrics(plan, q["notes"], q["bar_units"])
    abc, timeline, info = build_score(q, key, bpm, plan, intro, outro)
    return {"bpm": round(bpm, 1), "bpm_source": bpm_src, "bpm_confidence": bpm_conf, "key": key["name"],
            "key_abc": key["abc"], "key_source": key_src, "key_detected": found["name"],
            "key_confidence": found["confidence"], "transpose": shift + oshift, "grid": q["grid"],
            "snap_error_ms": q["error_ms"], "offset": q["offset"], "melody_bars": q["bars"], "notes": q["notes"],
            "plan": plan, "dropped_sections": dropped, "lyrics": lyr, "vocables": vocables, "abc": abc,
            "timeline": timeline, "score_seconds": info["seconds"], "score_bars": info["bars"]}


def hum_title(p):
    if p.get("title"):
        return str(p["title"])[:60]
    first = re.split(r"[,.;]", p.get("style") or "")[0].strip()
    return ("Hum · " + first)[:60] if first else "Hum to song"


def job_hum_song(job):
    """Hum / whistle / sung melody -> notes (ROSVOT) -> tempo, key, bar grid -> score with verse/chorus labels ->
    the studio's normal YuE2 score-first song job -> melody check of the new take against the hum."""
    p = job.params
    if not (p.get("style") or "").strip():
        raise ValueError("describe the style (genre, instruments, voice, language)")
    src, src_desc = resolve_hum(p)
    verify = p.get("verify", True) not in (False, "false", 0, "0")
    tmp = os.path.join(S.UPLOADS, ".hum-" + job.id)
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp)
    log_path = os.path.join(tmp, "run.log")
    try:
        hum = os.path.join(tmp, "hum.wav")
        dur = prepare_hum(src, hum, p.get("start"), p.get("end"))
        est_song = {"style": p.get("style"), "lyrics": p.get("lyrics") or "[Verse]\nla la", "cot": "melody",
                    "max_seconds": float(p.get("max_seconds") or 45), "steps": p.get("steps")}
        song_t = song_seconds(est_song, "X")
        plan = [["Reading the hum", 8 + 0.8 * dur, "__create__ notes"], ["Writing the score", 2, "__create__ score"],
                ["Making the song", song_t, "__create__ song"]]
        if verify:
            plan.append(["Checking the melody", 30, "__create__ verify"])
        job.tracker = S.Tracker(job, plan)
        t0 = time.time()
        raw = read_notes(job, hum, tmp, log_path, "Reading the hum")
        t_notes = time.time() - t0
        notes = clean_hum_notes(raw)
        mark(job, "notes")
        sc = hum_to_score(notes, p)
        mark(job, "score")
        title = hum_title(p)
        q = {k: v for k, v in p.items() if k not in ("upload", "song", "source", "start", "end", "verify", "octave",
                                                     "grid", "intro_bars", "outro_bars", "bpm_min", "bpm_max")}
        q.update({"mode": "hum", "cot": p.get("cot") if p.get("cot") in ("melody", "full") else "melody",
                  "abc": sc["abc"], "lyrics": sc["lyrics"], "title": title, "bpm": sc["bpm"], "key": sc["key"],
                  "max_seconds": float(p.get("max_seconds") or 45), "project": p.get("project") or PROJECT,
                  "note": "from a hum · notes read with ROSVOT", "autofix": False,
                  "auto_check": p.get("auto_check", True)})
        if job.tracker and len(job.tracker.plan) > 2:
            job.tracker.plan[2][1] = song_seconds(q, sc["abc"])
        t0 = time.time()
        child = run_child(job, S.job_song, q, "Making the song")
        t_song = time.time() - t0
        sid = (child.result or {}).get("song")
        if not sid:
            raise RuntimeError("the song job returned no song")
        mark(job, "song")
        d = S.song_dir(sid)
        shutil.copy(hum, os.path.join(d, "hum.wav"))
        doc = {"song": sid, "created": time.time(), "source": src_desc, "hum_seconds": round(dur, 2),
               "notes_raw": raw, "notes_hum": notes, "reader": "ROSVOT", "seconds": {"notes": round(t_notes, 1),
                                                                                    "song": round(t_song, 1)}}
        doc.update({k: v for k, v in sc.items()})
        S.write_json(os.path.join(d, "hum.json"), doc)
        res = {"song": sid, "bpm": sc["bpm"], "bpm_source": sc["bpm_source"], "key": sc["key"],
               "key_source": sc["key_source"], "notes": len(notes), "bars": sc["melody_bars"], "plan": sc["plan"],
               "vocables": sc["vocables"], "dropped_sections": sc["dropped_sections"]}
        job.result = dict(res)
        if verify:
            job.detail = "reading the new take's notes"
            t0 = time.time()
            try:
                agree = verify_song(job, sid, sc["timeline"], tmp)
            except S.Cancelled:
                raise
            except Exception as e:                  # the song is made; a failed check is reported, not fatal
                S.log("hum-song: melody check failed", sid, str(e)[:300])
                agree = {"error": str(e)[-300:]}
            doc["agreement"] = agree
            doc["seconds"]["verify"] = round(time.time() - t0, 1)
            S.write_json(os.path.join(d, "hum.json"), doc)
            res["agreement"] = dict((k, v) for k, v in agree.items() if k != "sung_notes")
            mark(job, "verify")
        summary = {"bpm": sc["bpm"], "key": sc["key"], "bars": sc["melody_bars"], "notes": len(notes),
                   "source": src_desc}
        if verify and isinstance(res.get("agreement"), dict) and "sequence" in res["agreement"]:
            a = res["agreement"]
            summary.update({"melody_match_pct": a["time_locked"]["exact_pct"], "lag_s": a["lag_s"],
                            "contour_pct": a["sequence"]["contour_pct"], "chance_pct": a["chance"]["time_locked_exact_pct"]})

        def record(meta):
            meta["hum"] = summary
            S.log_edit(meta, "made from a hum: notes read with ROSVOT, %s BPM, %s" % (sc["bpm"], sc["key"]))
        S.update_meta(sid, record)
        job.result = res
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def verify_song(job, sid, timeline, tmp):
    """Read the new take's sung notes (separated vocal, ROSVOT) and compare them with what the score asked for."""
    d = S.song_dir(sid)
    voc, _ = S.separate_vocals(job, sid, os.path.join(d, "check.log"))
    check_cancel(job)
    mono = os.path.join(tmp, "take_vocal.wav")
    ff(["-y", "-i", voc, "-ac", "1", "-ar", "44100", "-c:a", "pcm_s16le", mono], "vocal prep")
    sung = clean_hum_notes(read_notes(job, mono, tmp, os.path.join(d, "check.log"), "Reading the take's notes"))
    expected = [{"t0": n["t0"], "t1": n["t1"], "midi": n["midi"], "section": n.get("section")} for n in timeline]
    dur = S.audiolab.duration(voc)
    expected = [e for e in expected if e["t0"] - S.LEAD / float(S.FPS) < dur - 0.2]
    out = melody_agreement(expected, sung)
    out["per_section"] = []
    for name in sorted(set(e["section"] for e in expected), key=lambda s: min(e["t0"] for e in expected if e["section"] == s)):
        ex = [e for e in expected if e["section"] == name]
        a = melody_agreement(ex, sung, shuffles=10, lag=out["lag_s"])
        out["per_section"].append({"section": name, "t0": round(ex[0]["t0"] + out["lag_s"], 1),
                                   "exact_pct": a["time_locked"]["exact_pct"], "within_1_pct": a["time_locked"]["within_1_pct"],
                                   "contour_pct": a["sequence"]["contour_pct"], "covered_pct": a["covered_pct"]})
    out["sung_notes"] = sung
    out["note"] = ("lag_s: where the take's singing sits against the score (audio = score + lag; searched within "
                   "+-3 s). time_locked: each written note against the note sung at that moment. sequence: the two "
                   "note lists aligned one-to-one (tolerates drift). chance: the same with the written pitches "
                   "shuffled. Octave errors are folded out; shift = best transposition.")
    return out


def get_hum(params):
    sid = params.get("song")
    if not sid:
        raise ValueError("song is required")
    doc = S.read_json(os.path.join(S.song_dir(sid), "hum.json"), {}) or {}
    if doc and params.get("full") not in ("1", "true"):
        doc = dict(doc)
        doc.pop("notes_raw", None)
        if isinstance(doc.get("agreement"), dict):
            doc["agreement"] = dict(doc["agreement"])
            doc["agreement"].pop("sung_notes", None)
    return doc


# ========================================================================================== 17. take farm

DEFAULT_WEIGHTS = {"qc": 1.0, "lyric": 1.0, "genre": 1.0, "groove": 1.0}
FARM_DROP = ("n", "seeds", "weights", "genre", "reference", "analyze", "favorite_best", "_kind")


def farm_path(fid):
    if not re.fullmatch(r"farm-[0-9A-Za-z_-]+", fid or ""):
        raise ValueError("bad farm id")
    return os.path.join(FARMS, fid + ".json")


def parse_seeds(v, n):
    if v in (None, "", []):
        rng = random.Random()
        out = []
        while len(out) < n:
            s = rng.randrange(0, 2 ** 31)
            if s not in out:
                out.append(s)
        return out
    if isinstance(v, str):
        v = [x for x in re.split(r"[,\s]+", v) if x]
    seeds = [int(x) for x in v]
    if len(seeds) < n:                       # fill up with the next numbers after the last given seed
        last = seeds[-1] if seeds else 0
        while len(seeds) < n:
            last += 1
            if last not in seeds:
                seeds.append(last)
    return seeds[:n]


def parse_weights(v):
    if isinstance(v, str) and v.strip():
        try:
            v = json.loads(v)
        except ValueError:
            v = dict((a.strip(), b) for a, b in (x.split(":", 1) for x in v.split(",") if ":" in x))
    w = dict(DEFAULT_WEIGHTS)
    for k, x in (v or {}).items():
        if k not in DEFAULT_WEIGHTS:
            raise ValueError("unknown rank weight: %s (use %s)" % (k, ", ".join(DEFAULT_WEIGHTS)))
        w[k] = max(0.0, float(x))
    return w


def genre_from_style(style):
    """The atlas genre named in a style line (longest name or alias that appears), or None."""
    g = S.LAB.get("genre") if S else None
    if not g or not style:
        return None
    text = "-" + re.sub(r"[^a-z0-9]+", "-", style.lower()) + "-"       # slugify() stops at 48 characters
    best = None
    for e in g.all_genres():
        for name in [e["name"], e["slug"]] + list(e.get("aka") or []):
            sl = g.slugify(name)
            if len(sl) >= 3 and ("-" + sl + "-") in text and (best is None or len(sl) > best[0]):
                best = (len(sl), e["slug"])
    return best[1] if best else None


def has_words(lyrics):
    """lyrics with sung words (not just section tags or vocables)"""
    words = re.findall(r"[^\W\d_]+", re.sub(r"\[[^\]]*\]", " ", lyrics or ""))
    return len([w for w in words if w.lower() not in ("la", "na", "oh", "ah", "da", "mm", "hmm")]) >= 3


def rank_takes(takes, weights):
    """Score every finished take: weighted mean (0-100) of the parts every finished take has. Ranks in place."""
    ok = [t for t in takes if t.get("song") and not t.get("error")]
    parts = [k for k, w in weights.items() if w > 0 and ok and all(t["parts"].get(k) is not None for t in ok)]
    for t in takes:
        if t in ok and parts:
            t["score"] = round(sum(weights[k] * t["parts"][k] for k in parts) / sum(weights[k] for k in parts), 1)
        else:
            t["score"] = None
    order = sorted(ok, key=lambda t: (-(t["score"] if t["score"] is not None else -1), t["take"]))
    for i, t in enumerate(order):
        t["rank"] = i + 1
    for t in takes:
        if t not in ok:
            t["rank"] = None
    return parts


def farm_summary(doc):
    best = next((t for t in doc["takes"] if t.get("rank") == 1), None)
    return {"id": doc["id"], "title": doc.get("title"), "created": doc.get("created"), "status": doc.get("status"),
            "n": doc.get("n"), "done": len([t for t in doc["takes"] if t.get("song")]),
            "best": best["song"] if best else None, "best_score": best["score"] if best else None,
            "style": (doc.get("params") or {}).get("style", "")[:120]}


def job_take_farm(job):
    """N YuE2 takes of one prompt, one after another (the studio's own create job each), each take-checked and
    optionally analysed for genre fit / groove, then ranked. Takes share meta.group = farm id (the Create tab's
    side-by-side takes view) and get meta.farm = {id, rank, of, score, best}."""
    p = dict(job.params)
    n = int(p.get("n") or 3)
    if not 2 <= n <= 8:
        raise ValueError("n must be 2..8")
    if not (p.get("style") or "").strip():
        raise ValueError("style is required")
    seeds = parse_seeds(p.get("seeds"), n)
    weights = parse_weights(p.get("weights"))
    genre_mod, kits_mod = S.LAB.get("genre"), S.LAB.get("kits")
    genre = (p.get("genre") or "").strip() or None
    genre_src = "given" if genre else None
    if genre and genre_mod and not genre_mod.find_genre(genre):
        raise ValueError("unknown genre: %s" % genre)
    if genre and genre_mod:
        genre = genre_mod.find_genre(genre)["slug"]
    if not genre:
        genre = genre_from_style(p.get("style"))
        genre_src = "style" if genre else None
    ref = (p.get("reference") or "").strip() or None
    ref_an = None
    if ref:
        if not genre_mod:
            raise ValueError("the genre module is not loaded")
        ref_an = genre_mod.load_analysis(ref)       # raises ValueError when the reference has no analysis
    analyze = p.get("analyze", "auto")
    analyze = bool(genre or ref) if analyze in ("auto", None, "") else analyze not in (False, "false", 0, "0")
    if not has_words(p.get("lyrics")):
        weights["lyric"] = 0.0
    fid = "farm-" + S.new_id()
    os.makedirs(FARMS, exist_ok=True)
    base_title = (p.get("title") or S.title_from(p.get("lyrics"), p.get("style")))[:50]
    create = {k: v for k, v in p.items() if k not in FARM_DROP}
    create.update({"project": p.get("project") or PROJECT, "autofix": False, "auto_check": True, "group": fid,
                   "takes": n})
    create.pop("mode", None)
    if not create.get("bpm") and bpm_from_style(create.get("style")):       # as the Create tab does (styleFacts)
        create["bpm"] = bpm_from_style(create["style"])
    if not create.get("key") and key_from_style(create.get("style")):
        create["key"] = key_from_style(create["style"])["name"]
    doc = {"id": fid, "created": time.time(), "status": "running", "title": base_title, "n": n, "seeds": seeds,
           "weights": weights, "genre": genre, "genre_source": genre_src, "reference": ref, "analyze": analyze,
           "params": {k: v for k, v in create.items() if k not in ("group", "takes")},
           "takes": [{"take": i + 1, "seed": s, "song": None, "parts": {}} for i, s in enumerate(seeds)], "job": job.id}
    S.write_json(farm_path(fid), doc)
    per_take = song_seconds(create)
    plan = []
    for i in range(n):
        plan.append(["Take %d of %d" % (i + 1, n), per_take, "__create__ take %d" % (i + 1)])
        if analyze:
            plan.append(["Analysing take %d" % (i + 1), 90, "__create__ analyse %d" % (i + 1)])
    plan.append(["Ranking", 1, "__create__ rank"])
    job.tracker = S.Tracker(job, plan)
    job.result = {"farm": fid, "songs": []}
    for i, t in enumerate(doc["takes"]):
        check_cancel(job)
        q = dict(create, seed=t["seed"], take=t["take"], title="%s · take %d/%d" % (base_title, t["take"], n))
        t0 = time.time()
        try:
            child = run_child(job, S.job_song, q, "Take %d/%d" % (t["take"], n))
            sid = (child.result or {}).get("song")
            if not sid:
                raise RuntimeError("no song")
            t["song"] = sid
            job.result["songs"].append(sid)
        except S.Cancelled:
            doc["status"] = "cancelled"
            S.write_json(farm_path(fid), doc)
            raise
        except Exception as e:
            t["error"] = str(e)[-300:]
            S.log("take farm: take failed", fid, t["take"], str(e)[:200])
        t["seconds"] = round(time.time() - t0, 1)
        mark(job, "take %d" % t["take"])
        if t["song"]:
            meta = S.read_json(os.path.join(S.song_dir(t["song"]), "meta.json"), {}) or {}
            qc = meta.get("qc") or {}
            t.update({"title": meta.get("title"), "duration": meta.get("duration"), "verdict": qc.get("verdict"),
                      "loops": qc.get("loops"), "truncated": meta.get("truncated")})
            t["parts"]["qc"] = qc.get("score")
            t["parts"]["lyric"] = qc.get("lyric_match") if weights["lyric"] > 0 else None
        if analyze and t["song"]:
            try:
                run_child(job, S.job_analyze, {"_kind": "analyze", "song": t["song"]}, "Analysing take %d" % t["take"])
                if genre and genre_mod:
                    m = genre_mod.get_match({"song": t["song"], "genre": genre})
                    t["parts"]["genre"] = m.get("score")
                    t["genre_advice"] = [a.get("text") for a in (m.get("advice") or [])[:2]]
                if ref_an is not None and kits_mod:
                    cand = genre_mod.load_analysis(t["song"])
                    g = kits_mod.match(ref_an, cand)
                    t["parts"]["groove"] = g.get("score")
            except S.Cancelled:
                doc["status"] = "cancelled"
                S.write_json(farm_path(fid), doc)
                raise
            except Exception as e:
                t["analysis_error"] = str(e)[-300:]
        if analyze:
            mark(job, "analyse %d" % t["take"])
        doc["parts_used"] = rank_takes(doc["takes"], weights)
        S.write_json(farm_path(fid), doc)
    for t in doc["takes"]:
        if t["song"] and not os.path.exists(os.path.join(S.song_dir(t["song"]), "meta.json")):
            t["error"] = "deleted while the farm was running"
    parts = rank_takes(doc["takes"], weights)
    doc["parts_used"] = parts
    ok = [t for t in doc["takes"] if t.get("rank")]
    for t in ok:
        extra = {"farm": {"id": fid, "rank": t["rank"], "of": len(ok), "score": t["score"], "best": t["rank"] == 1,
                          "parts": t["parts"]}}
        if t["rank"] == 1 and p.get("favorite_best") in (True, "true", 1, "1"):
            extra["favorite"] = True
        S.update_meta(t["song"], extra)
    doc["status"] = "done" if ok else "failed"
    doc["finished"] = time.time()
    best = next((t for t in ok if t["rank"] == 1), None)
    doc["best"] = best["song"] if best else None
    if best and len(ok) > 1:
        second = next(t for t in ok if t["rank"] == 2)
        if best["score"] is not None and second["score"] is not None:
            doc["margin"] = round(best["score"] - second["score"], 1)
    S.write_json(farm_path(fid), doc)
    mark(job, "rank")
    if not ok:
        raise RuntimeError("every take failed: %s" % "; ".join(t.get("error", "") for t in doc["takes"])[:600])
    job.result = {"farm": fid, "songs": [t["song"] for t in doc["takes"] if t.get("song")], "best": doc["best"],
                  "parts_used": parts, "table": farm_table(doc)}


def farm_table(doc):
    rows = []
    for t in sorted(doc["takes"], key=lambda t: (t.get("rank") or 99, t["take"])):
        rows.append({"rank": t.get("rank"), "take": t["take"], "seed": t["seed"], "song": t.get("song"),
                     "title": t.get("title"), "score": t.get("score"), "parts": t.get("parts") or {},
                     "verdict": t.get("verdict"), "duration": t.get("duration"), "seconds": t.get("seconds"),
                     "error": t.get("error") or t.get("analysis_error")})
    return rows


def settle(doc):
    """A farm that was stopped between takes, crashed or lost its server never wrote its own ending."""
    if doc.get("status") == "running":
        job = S.JOBS.get(doc.get("job"))
        if not job or job.finished:
            doc["status"] = "cancelled" if job and job.cancel else "failed"
    return doc


def get_farm(params):
    fid = params.get("id") or params.get("farm")
    if not fid:
        raise ValueError("id is required")
    doc = S.read_json(farm_path(fid))
    if not doc:
        raise ValueError("farm not found: %s" % fid)
    settle(doc)
    for t in doc["takes"]:                      # songs deleted since: say so
        if t.get("song") and not os.path.exists(os.path.join(S.song_dir(t["song"]), "meta.json")):
            t["deleted"] = True
    out = dict(doc)
    out["table"] = farm_table(doc)
    out["summary"] = farm_summary(doc)
    return out


def get_farms(params):
    out = []
    if os.path.isdir(FARMS):
        for f in os.listdir(FARMS):
            if f.endswith(".json"):
                doc = S.read_json(os.path.join(FARMS, f))
                if doc:
                    out.append(farm_summary(settle(doc)))
    out.sort(key=lambda x: -(x.get("created") or 0))
    return {"farms": out}


# ======================================================================================== 18. prompt coach

STOP = set("a an and the of with in on at to for by from feat featuring very more less some lots lot style song vocal"
           " vocals music track".split())
MODE_WORDS = ("major", "minor")


def prompt_terms(style):
    """A style line -> (tags, words). Tags are the comma-separated phrases (lower case, tempo and key turned into
    'tempo 90s' / 'minor key'); words are single words from them, minus stopwords and numbers."""
    tags, words = set(), set()
    for part in re.split(r"[,;\n|]+", (style or "").lower()):
        t = re.sub(r"\s+", " ", part).strip(" .-")
        if not t:
            continue
        m = re.match(r"^(\d{2,3})\s*bpm$", t)
        if m:
            tags.add("tempo %d0s" % (int(m.group(1)) // 10))
            continue
        k = re.match(r"^[a-g][#b♯♭]?\s*(major|minor|maj|min|m)$", t)
        if k:
            tags.add(("minor" if k.group(1).startswith("min") or k.group(1) == "m" else "major") + " key")
            continue
        tags.add(t)
        for w in re.findall(r"[^\W\d_][\w'-]*", t):
            if w not in STOP and len(w) > 1:
                words.add(w)
    return tags, words


def song_outcome(meta):
    """Comparable outcome signals of one library song. Each is scaled to about -1..1 (0 = middling)."""
    sig = {}
    r = meta.get("rating")
    if isinstance(r, (int, float)) and r > 0:
        sig["rating"] = (float(r) - 3.0) / 2.0
    if meta.get("favorite"):
        sig["favorite"] = 1.0
    qc = meta.get("qc") or {}
    if isinstance(qc.get("score"), (int, float)):
        sig["qc"] = (qc["score"] - 50.0) / 50.0
    if isinstance(qc.get("lyric_match"), (int, float)) and has_words(meta.get("lyrics")):
        sig["lyric"] = (qc["lyric_match"] - 50.0) / 50.0
    farm = meta.get("farm") or {}
    if farm.get("of", 0) > 1 and farm.get("rank"):
        sig["farm"] = 1.0 - 2.0 * (farm["rank"] - 1) / (farm["of"] - 1)
    return sig


OUTCOME_W = {"rating": 2.0, "favorite": 1.5, "qc": 1.0, "lyric": 0.5, "farm": 0.5}


def library_rows(songs=None, engine="yue2"):
    """One row per distinct prompt (style line), with the mean outcome of its songs: takes of one prompt are not
    independent evidence, so they count once. Only songs with a prompt of their own and at least one outcome signal;
    derived versions (remixes, tuned, mastered copies) inherit the parent's prompt and are left out."""
    groups = {}
    for meta in (songs if songs is not None else S.list_songs()):
        if meta.get("derived") or not meta.get("style") or not meta.get("has_audio", True):
            continue
        if meta.get("kind") in ("plan", "render", "reference"):
            continue
        eng = meta.get("engine") or "yue2"
        if engine and engine != "all" and eng != engine:
            continue
        sig = song_outcome(meta)
        if not sig:
            continue
        score = sum(OUTCOME_W[k] * v for k, v in sig.items()) / sum(OUTCOME_W[k] for k in sig)
        key = re.sub(r"\s+", " ", meta["style"].lower()).strip()
        g = groups.setdefault(key, {"id": meta.get("id"), "title": meta.get("title"), "style": meta["style"],
                                    "engine": eng, "scores": [], "signals": {}, "songs": [], "liked": False,
                                    "user_tags": set()})
        g["scores"].append(score)
        g["songs"].append(meta.get("id"))
        g["liked"] = g["liked"] or bool(meta.get("favorite")) or (meta.get("rating") or 0) >= 4
        for k in sig:
            g["signals"][k] = g["signals"].get(k, 0) + 1
        user = meta.get("tags") or []
        if isinstance(user, str):
            user = [x.strip() for x in user.split(",") if x.strip()]
        g["user_tags"] |= set("#" + str(x).lower() for x in user)
    rows = []
    for g in groups.values():
        tags, words = prompt_terms(g["style"])
        words -= set(t for t in tags if " " not in t)          # a one-word tag is not counted twice
        rows.append({"id": g["id"], "title": g["title"], "engine": g["engine"], "score": _mean(g["scores"]),
                     "takes": len(g["scores"]), "songs": g["songs"], "signals": g["signals"],
                     "tags": tags | g["user_tags"], "words": words, "liked": g["liked"]})
    return rows


def _mean(xs):
    return sum(xs) / len(xs) if xs else 0.0


def _var(xs):
    if len(xs) < 2:
        return None
    m = _mean(xs)
    return sum((x - m) ** 2 for x in xs) / (len(xs) - 1)


def term_stats(rows, kind, min_n=2):
    """Per term: n songs with it, mean outcome with vs without, the difference, its standard error and a plain
    confidence label; plus how many of the best songs (top quarter by outcome, at least 3) carry it."""
    if not rows:
        return []
    allv = [r["score"] for r in rows]
    pooled = _var(allv) or 0.25
    top_n = max(3, int(round(len(rows) / 4.0)))
    best = set(r["id"] for r in sorted(rows, key=lambda r: -r["score"])[:top_n])
    terms = {}
    for r in rows:
        for t in r[kind]:
            terms.setdefault(t, []).append(r)
    out = []
    for t, have in terms.items():
        n = len(have)
        if n < min_n:
            continue
        hv = [r["score"] for r in have]
        ov = [r["score"] for r in rows if t not in r[kind]]
        if not ov:
            continue
        diff = _mean(hv) - _mean(ov)
        v1 = _var(hv) if _var(hv) is not None else pooled
        v2 = _var(ov) if _var(ov) is not None else pooled
        se = math.sqrt(v1 / n + v2 / len(ov))
        z = diff / se if se > 0 else 0.0
        if n >= 5 and abs(z) >= 2:
            conf = "strong"
        elif n >= 3 and abs(z) >= 1:
            conf = "suggestive"
        else:
            conf = "weak"
        in_best = len([r for r in have if r["id"] in best])
        liked = len([r for r in have if r["liked"]])
        out.append({"term": t, "kind": kind[:-1], "n": n, "mean_with": round(_mean(hv), 3),
                    "mean_without": round(_mean(ov), 3), "effect": round(diff, 3), "se": round(se, 3),
                    "z": round(z, 2), "confidence": conf, "in_best": in_best, "best_n": len(best), "liked": liked,
                    "share_all": round(n / float(len(rows)), 3), "takes": sum(r["takes"] for r in have),
                    "songs": [sid for r in have for sid in r["songs"]][:12]})
    out.sort(key=lambda x: (-abs(x["z"]), -x["n"]))
    return out


def _say(s, total_best):
    pct_all = int(round(100 * s["share_all"]))
    base = "'%s' is in %d of your %d best-scoring prompts (and in %d%% of all prompts; %d prompt%s, %d take%s)" % (
        s["term"], s["in_best"], total_best, pct_all, s["n"], "" if s["n"] == 1 else "s", s["takes"],
        "" if s["takes"] == 1 else "s")
    eff = " · outcome %+.2f vs prompts without it (± %.2f)" % (s["effect"], s["se"])
    if s["confidence"] == "weak":
        tail = " · too few prompts to tell" if s["n"] < 5 else " · no clear effect either way"
    else:
        tail = ""
    return base + eff + tail


def coach(prompt=None, songs=None, min_n=2, engine="yue2"):
    rows = library_rows(songs, engine)
    tags = term_stats(rows, "tags", min_n)
    words = term_stats(rows, "words", min_n)
    counts = {k: sum(r["signals"].get(k, 0) for r in rows) for k in OUTCOME_W}
    top_n = max(3, int(round(len(rows) / 4.0))) if rows else 0
    out = {"prompts": len(rows), "songs": sum(r["takes"] for r in rows), "engine": engine or "all",
           "signals": counts, "best_n": top_n,
           "outcome": "per prompt: mean over its songs of the weighted mean of rating (x2), favourite (x1.5), take-check score (x1), lyric match "
                      "(x0.5, songs with words), take-farm rank (x0.5); each scaled to -1..1",
           "caveats": []}
    if len(rows) < 20:
        out["caveats"].append("only %d distinct prompts have an outcome (takes of one prompt count once): treat "
                              "every pattern as a hint" % len(rows))
    if counts["rating"] + counts["favorite"] < 10:
        out["caveats"].append("only %d ratings/favourites so far: the outcome is mostly the automatic take check, which "
                              "measures clean vocals and lyric match, not taste. Rate songs to teach the coach."
                              % (counts["rating"] + counts["favorite"]))
    out["caveats"].append("language words track the take check's lyric reading (weaker for Punjabi/Hindi), so they "
                          "are shown but never suggested for removal")
    out["caveats"].append("songs deleted from the library are gone, so failed experiments that were deleted do not "
                          "count against their words")
    out["tags"] = tags[:40]
    out["words"] = words[:40]
    good = [s for s in tags + words if s["effect"] > 0 and s["confidence"] != "weak"]
    bad = [s for s in tags + words if s["effect"] < 0 and s["confidence"] != "weak"]
    good.sort(key=lambda s: -s["z"])
    bad.sort(key=lambda s: s["z"])
    out["works"] = [dict(s, text=_say(s, top_n)) for s in good[:10]]
    out["struggles"] = [dict(s, text=_say(s, top_n), **({"note": LANG_NOTE} if s["term"] in LANGUAGES else {}))
                        for s in bad[:10]]
    if prompt is not None:
        out["draft"] = advise(prompt, tags, words, top_n)
    return out


LANGUAGES = ("punjabi", "hindi", "urdu", "sanskrit", "english", "mandarin", "chinese", "tamil", "telugu", "bengali",
             "marathi", "gujarati", "spanish", "korean", "japanese", "cantonese")
LANG_NOTE = ("a language: the take check reads some languages less well (lyric match runs lower), so this partly "
             "measures the checker, not the song")


def advise(prompt, tags, words, top_n):
    ptags, pwords = prompt_terms(prompt)
    pwords -= set(t for t in ptags if " " not in t)
    known = dict(("t:" + s["term"], s) for s in tags)
    known.update(("w:" + s["term"], s) for s in words)
    have = []
    for t in sorted(ptags):
        s = known.get("t:" + t) or (known.get("w:" + t) if " " not in t else None)
        have.append({"term": t, "kind": "tag", "n": s["n"] if s else 0, "effect": s["effect"] if s else None,
                     "confidence": s["confidence"] if s else "unseen", "text": _say(s, top_n) if s else
                     "'%s' is new to your library: no evidence either way" % t})
    for w in sorted(pwords):
        s = known.get("w:" + w)
        if s:
            have.append({"term": w, "kind": "word", "n": s["n"], "effect": s["effect"], "confidence": s["confidence"],
                         "text": _say(s, top_n)})
    for h in have:
        if h["term"] in LANGUAGES:
            h["note"] = LANG_NOTE
    remove = [h for h in have if h["effect"] is not None and h["effect"] < 0 and h["confidence"] != "weak"
              and h["term"] not in LANGUAGES]
    add = []
    for s in sorted(tags + words, key=lambda s: -s["z"]):
        if s["effect"] <= 0 or s["confidence"] == "weak" or s["in_best"] < 2:
            continue
        if (s["kind"] == "tag" and s["term"] in ptags) or (s["kind"] == "word" and s["term"] in pwords):
            continue
        if s["term"].startswith("#"):
            continue
        add.append({"term": s["term"], "kind": s["kind"], "n": s["n"], "effect": s["effect"],
                    "confidence": s["confidence"], "text": _say(s, top_n)})
        if len(add) >= 6:
            break
    return {"prompt": prompt, "terms": have, "add": add, "remove": remove,
            "note": "suggestions need a term in at least 3 songs and an effect of at least one standard error"}


def get_coach(params):
    min_n = int(params.get("min_n") or 2)
    return coach(params.get("prompt"), min_n=max(2, min_n), engine=params.get("engine") or "yue2")


# ============================================================================================== loader

def CAPS():
    notes = os.path.exists(NOTE_MODEL)
    return {"hum": {"installed": notes, "model": "ROSVOT note reader (0.46 GB)", "license": "MIT",
                    "install": "audiocpp_model_manager install rosvot_f32",
                    "songs": "YuE2 (the studio's create job, cot=melody with the hum's score)"},
            "farm": {"installed": True, "max_takes": 8, "weights": DEFAULT_WEIGHTS,
                     "note": "genre fit and groove need an analysis per take (about 1.5-2 min each)"},
            "coach": {"installed": True, "model": None},
            "license": "songs: YuE2 licence (see Release); ROSVOT: MIT"}


JOBS = {"hum-song": job_hum_song, "take-farm": job_take_farm}
GET = {"hum": get_hum, "farm": get_farm, "farms": get_farms, "coach": get_coach}
