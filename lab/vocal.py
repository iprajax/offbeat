"""Vocal lab: sung notes with a pitch score, per-note tuning, a clarity chain and voice swap (docs/lab/vocal.md).

Jobs   vocal-notes, vocal-tune, vocal-clarity, voice-swap
GET    notes, voices          POST   voice-add, voice-delete          FILES  voices -> outputs/voices

Server side this is stdlib + ffmpeg. The two numeric helpers (tools/f0_track.py, tools/f0_tune.py) need numpy and run
through `uv run`. Every job works on the separated vocal stem and puts it back on the untouched instrumental stem
(the two null against the mix at about -89 dB), so nothing but the vocal changes.
"""
import math, os, re, shutil, statistics, subprocess, threading, time

from audiolab import uv_python

S = None
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VOICES = os.path.join(ROOT, "outputs", "voices")
NOTE_MODEL = os.path.join(ROOT, "models", "ROSVOT-GGUF", "rosvot-f32.gguf")
VOICE_MODEL = os.path.join(ROOT, "models", "SoulX-Singer-SVC-GGUF", "soulx-singer-svc-q8_0.gguf")
HOP = 0.02                      # pitch contour: 50 frames per second
CHUNK = 28.0                    # the note model's pitch stage slows down sharply past ~30 s per request
CONSENT = "This is my voice, or I have permission to use it."
NO_PITCH = "The pitch of this voice could not be measured. It is measured again when you use the voice."
VOICE_LOCK = threading.Lock()
HEADROOM = -4.0                 # both stems are pulled down before the sum, then the master restores the level
FILES = {"voices": VOICES}


def SEP_S(dur):
    """Expected seconds for vocal separation (measured: 104 s for a 150 s song on this Mac)."""
    return 10 + 0.65 * dur


def register(S_):
    global S
    S = S_


# ----------------------------------------------------------------------------------------- music maths

PCS = {"c": 0, "d": 2, "e": 4, "f": 5, "g": 7, "a": 9, "b": 11}
NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
MAJOR = (0, 2, 4, 5, 7, 9, 11)
MINOR = (0, 2, 3, 5, 7, 8, 10)
MODES = {"major": 0, "dorian": 2, "phrygian": 4, "lydian": 5, "mixolydian": 7, "minor": 9, "locrian": 11}
KK_MAJOR = (6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88)
KK_MINOR = (6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17)


def hz_to_midi(f):
    return 69.0 + 12.0 * math.log(f / 440.0, 2)


def parse_key(text):
    """'B minor', 'F# major', 'Bb min', 'C#m', 'E flat major', 'Ador' -> (tonic pitch class, mode), or None.
    mode is major or minor, or a church mode as the score format writes them (dorian, mixolydian, ...)."""
    m = re.match(r"^\s*([A-Ga-g])([#b♯♭]?)\s*(.*)$", text or "")
    if not m:
        return None
    pc = PCS[m.group(1).lower()] + {"#": 1, "♯": 1, "b": -1, "♭": -1, "": 0}[m.group(2)]
    rest = m.group(3).strip().lower()
    if rest.startswith("flat"):
        pc, rest = pc - 1, rest[4:].strip()
    elif rest.startswith("sharp"):
        pc, rest = pc + 1, rest[5:].strip()
    mode = "major"
    if rest.startswith("min") or rest == "m" or rest.startswith("m ") or rest.startswith("aeo"):
        mode = "minor"
    else:
        for name in ("dorian", "phrygian", "lydian", "mixolydian", "locrian"):
            if rest.startswith(name[:3]):
                mode = name
    return pc % 12, mode


def key_name(key):
    return "%s %s" % (NAMES[key[0]], key[1])


def scale_pcs(key):
    """Pitch classes of a key: the major scale that the mode is taken from."""
    root = key[0] - MODES.get(key[1], 0)
    return set((root + s) % 12 for s in MAJOR)


def pick_key(hist, declared):
    """Which key to judge the singing against. declared: [(text, source)] in order of trust (the score the engine
    wrote, the song analysis, the style prompt). A declared key is used only if the sung notes fit it about as well
    as the key estimated from the notes themselves: the model does not always sing in the key that was asked for.
    Returns (key, source, [{key, source, in_key_pct}])."""
    total = sum(hist)

    def share(k):
        return sum(hist[pc] for pc in scale_pcs(k)) / total if total else 0.0
    est = estimate_key(hist)
    rows, seen = [], set()
    for text, source in declared:
        k = parse_key(text)
        if k and (k, source) not in seen:
            seen.add((k, source))
            rows.append((k, source, share(k)))
    if est:
        rows.append((est, "estimated", share(est)))
    cands = [{"key": key_name(k), "source": src, "in_key_pct": round(100.0 * sh, 1)} for k, src, sh in rows]
    if not rows:
        return None, None, cands
    best = max(sh for _, _, sh in rows)
    for k, src, sh in rows:
        if sh >= best - 0.10 or not total:
            return k, src, cands
    return rows[-1][0], rows[-1][1], cands


def estimate_key(hist):
    """Krumhansl-Kessler key finding on a 12-bin pitch-class histogram (seconds sung per pitch class)."""
    if sum(hist) <= 0:
        return None

    def corr(a, b):
        ma, mb = sum(a) / 12.0, sum(b) / 12.0
        num = sum((x - ma) * (y - mb) for x, y in zip(a, b))
        den = math.sqrt(sum((x - ma) ** 2 for x in a) * sum((y - mb) ** 2 for y in b))
        return num / den if den else 0.0
    best = None
    for tonic in range(12):
        rot = [hist[(tonic + i) % 12] for i in range(12)]
        for mode, prof in (("major", KK_MAJOR), ("minor", KK_MINOR)):
            c = corr(rot, prof)
            if best is None or c > best[0]:
                best = (c, tonic, mode)
    return best[1], best[2]


def nearest_in_scale(pitch, pcs):
    """Closest MIDI note whose pitch class is in pcs (ties go down, like a singer settling)."""
    base = int(math.floor(pitch))
    cands = [n for n in range(base - 6, base + 8) if n % 12 in pcs]
    return min(cands, key=lambda n: (abs(pitch - n), n))


# ------------------------------------------------------------------------------- chunks, notes, score

def plan_chunks(duration, silences, max_len=CHUNK, pad=0.15, min_voice=0.25, min_len=1.0):
    """Stretches of singing to send to a model: the vocal stem minus its silences, grouped into pieces of at most
    max_len seconds and cut only inside a silence (or evenly, when someone sings longer than that without a gap)."""
    regions, t = [], 0.0
    for a, b in sorted((max(0.0, s), duration if e is None else min(duration, e)) for s, e in silences):
        if a - t >= min_voice:
            regions.append((t, a))
        t = max(t, b)
    if duration - t >= min_voice:
        regions.append((t, duration))
    pieces = []
    for a, b in regions:
        a, b = max(0.0, a - pad), min(duration, b + pad)
        n = int(math.ceil((b - a) / max_len))
        step = (b - a) / n
        for i in range(n):
            pieces.append((a + i * step, a + (i + 1) * step))
    chunks = []
    for a, b in pieces:
        if chunks and b - chunks[-1][0] <= max_len and a - chunks[-1][1] < 6.0:
            chunks[-1][1] = b
        else:
            chunks.append([a, b])
    out = []
    for a, b in chunks:
        if b - a < min_len:                      # very short blips: widen so the model has something to hold on to
            mid = (a + b) / 2.0
            a, b = max(0.0, mid - min_len / 2.0), min(duration, mid + min_len / 2.0)
        if out and a < out[-1][1]:
            a = out[-1][1]
        if b - a >= min_voice:
            out.append((round(a, 3), round(b, 3)))
    return out


def note_pitch(hz, t0, t1, hop=HOP):
    """Median sung pitch (MIDI, float) over the middle of a note, and how many voiced frames backed it."""
    a, b = max(0, int(round(t0 / hop))), min(len(hz), int(round(t1 / hop)))
    idx = [i for i in range(a, b) if hz[i] > 0]
    if b - a >= 8:
        cut = max(1, int((b - a) * 0.15))
        core = [i for i in idx if a + cut <= i < b - cut]
        if len(core) >= 3:
            idx = core
    if len(idx) < 2:
        return None, len(idx)
    return statistics.median(hz_to_midi(hz[i]) for i in idx), len(idx)


def vibrato_of(hz, t0, t1, hop=HOP):
    """(rate Hz, extent cents) when a held note wobbles regularly at 4-8.5 Hz by at least 15 cents, else None."""
    a, b = max(0, int(round(t0 / hop))), min(len(hz), int(round(t1 / hop)))
    seg = hz[a:b]
    if len(seg) < 25 or any(f <= 0 for f in seg[2:-2]):
        return None
    c = [hz_to_midi(f) * 100.0 for f in seg[2:-2]]
    w = 7                                              # +-7 frames: 0.3 s moving average removes drift and slides
    det = []
    for i in range(len(c)):
        lo, hi = max(0, i - w), min(len(c), i + w + 1)
        det.append(c[i] - sum(c[lo:hi]) / (hi - lo))
    det = det[w:-w] if len(det) > 2 * w + 8 else det
    cross = sum(1 for x, y in zip(det, det[1:]) if (x < 0) != (y < 0))
    rate = cross / 2.0 / (len(det) * hop)
    extent = math.sqrt(2.0 * sum(x * x for x in det) / len(det))
    if 4.0 <= rate <= 8.5 and extent >= 15.0:
        return rate, extent
    return None


def credit(cents):
    """How in tune one note counts: full marks within 10 cents, none from 45 cents."""
    return max(0.0, min(1.0, (45.0 - abs(cents)) / 35.0))


def measure(raw_notes, hz, key=None, ref_cents=0.0, words=None, hop=HOP):
    """Turn the note model's notes plus the pitch contour into the vocal_notes document.

    raw_notes  [{"pitch", "start", "end", "word_index"}] (pitch 0 = rest), times in seconds
    hz         contour at 1/hop frames per second, 0 = unvoiced
    key        "B minor", or [(text, source), ...] in order of trust; checked against the notes (see pick_key)
    ref_cents  how far the backing sits from A440 (the grid the voice is judged against)
    words      the take check's timed words; a note's word_index points into this list
    """
    notes, hist, voiced_midi = [], [0.0] * 12, []
    for rn in raw_notes:
        if not rn.get("pitch") or rn["end"] - rn["start"] < 0.03:
            continue
        t0, t1 = float(rn["start"]), float(rn["end"])
        label = int(rn["pitch"])
        m, nv = note_pitch(hz, t0, t1, hop)
        note = {"t0": round(t0, 3), "t1": round(t1, 3), "midi": label, "cents": None, "word_index": None,
                "group": rn.get("word_index")}
        if m is not None:
            rel = m - ref_cents / 100.0
            if abs(rel - label) >= 6.0:
                note["unsure"] = True            # the note model and the pitch tracker disagree by half an octave
            else:
                note["midi"] = int(math.floor(rel + 0.5))
                note["cents"] = round((rel - note["midi"]) * 100.0, 1)
                note["voiced"] = round(nv * hop, 2)
                if note["midi"] != label:
                    note["label"] = label
                a, b = int(round(t0 / hop)), min(len(hz), int(round(t1 / hop)))
                voiced_midi += [hz_to_midi(f) for f in hz[a:b] if f > 0]
                v = vibrato_of(hz, t0, t1, hop)
                if v:
                    note["vibrato"] = [round(v[0], 1), round(v[1])]
        notes.append(note)
    if words:
        for n in notes:
            best, bi = 0.0, None
            for i, w in enumerate(words):
                if w["t1"] <= n["t0"]:
                    continue
                if w["t0"] >= n["t1"]:
                    break
                ov = min(n["t1"], w["t1"]) - max(n["t0"], w["t0"])
                if ov > best:
                    best, bi = ov, i
            if bi is not None and best >= 0.02:
                n["word_index"] = bi
    scored = [n for n in notes if n["cents"] is not None and n["t1"] - n["t0"] >= 0.1]
    for n in scored:
        hist[n["midi"] % 12] += min(1.5, n["voiced"])
    declared = [(key, "song")] if isinstance(key, str) else list(key or [])
    k, source, cands = pick_key(hist, declared)
    wsum = sum(min(1.5, n["voiced"]) for n in scored)
    doc = {"notes": notes, "f0": {"hop": hop, "hz": [round(f, 1) for f in hz]}, "ref_cents": round(ref_cents, 1),
           "key": key_name(k) if k else None, "key_source": source, "key_candidates": cands}
    if voiced_midi:
        s = sorted(voiced_midi)
        doc["range"] = {"low": round(s[int(len(s) * 0.03)], 1), "high": round(s[min(len(s) - 1, int(len(s) * 0.97))], 1),
                        "median": round(statistics.median(s), 1)}
    else:
        doc["range"] = None
    held = [n for n in scored if n["t1"] - n["t0"] >= 0.25]
    doc["off"] = [{"t0": n["t0"], "t1": n["t1"], "cents": n["cents"], "midi": n["midi"]} for n in held
                  if abs(n["cents"]) > 35]
    if not wsum:
        doc.update({"pitch_score": None, "in_key_pct": None, "in_tune_pct": None, "mean_abs_cents": None})
    else:
        acc = sum(min(1.5, n["voiced"]) * credit(n["cents"]) for n in scored) / wsum
        doc["mean_abs_cents"] = round(sum(min(1.5, n["voiced"]) * abs(n["cents"]) for n in scored) / wsum, 1)
        doc["in_tune_pct"] = round(100.0 * sum(min(1.5, n["voiced"]) for n in scored if abs(n["cents"]) <= 20) / wsum, 1)
        if k:
            pcs = scale_pcs(k)
            in_key = sum(min(1.5, n["voiced"]) for n in scored if n["midi"] % 12 in pcs) / wsum
            doc["in_key_pct"] = round(100.0 * in_key, 1)
            doc["pitch_score"] = int(round(100.0 * (0.75 * acc + 0.25 * in_key)))
        else:
            doc["in_key_pct"] = None
            doc["pitch_score"] = int(round(100.0 * acc))
    vib = [n["vibrato"] for n in notes if n.get("vibrato")]
    long_notes = [n for n in scored if n["t1"] - n["t0"] >= 0.5]
    if vib:
        doc["vibrato"] = {"rate_hz": round(statistics.median(v[0] for v in vib), 1),
                          "extent_cents": int(round(statistics.median(v[1] for v in vib))),
                          "notes": len(vib), "of_long_notes": len(long_notes)}
    doc["counts"] = {"notes": len(notes), "scored": len(scored), "held": len(held), "off": len(doc["off"]),
                     "unsure": sum(1 for n in notes if n.get("unsure"))}
    return doc


def summary(doc):
    """The numbers a before/after comparison shows."""
    doc = doc or {}
    return {"pitch_score": doc.get("pitch_score"), "mean_abs_cents": doc.get("mean_abs_cents"),
            "in_tune_pct": doc.get("in_tune_pct"), "in_key_pct": doc.get("in_key_pct"),
            "off_notes": len(doc.get("off") or [])}


def tune_plan(doc, strength=0.8, scale="key", max_cents=60.0, deadband=4.0):
    """Per-frame pitch moves (cents) for tools/f0_tune.py: each note's voiced frames get one constant move that takes
    the note's *median* towards its target, so vibrato and slides inside the note keep their shape.
    scale 'chromatic': nearest semitone. 'key': nearest note of the key when that is within max_cents, otherwise
    the nearest semitone. Notes more than max_cents from their target are left alone."""
    hz = doc["f0"]["hz"]
    hop = doc["f0"].get("hop", HOP)
    cents = [0.0] * len(hz)
    k = parse_key(doc.get("key")) if scale == "key" else None
    pcs = scale_pcs(k) if k else None
    stats = {"notes": 0, "too_far": 0, "in_tune": 0, "moves": []}
    for n in doc.get("notes") or []:
        if n.get("cents") is None or n.get("unsure") or n["t1"] - n["t0"] < 0.08:
            continue
        pitch = n["midi"] + n["cents"] / 100.0
        target = n["midi"]
        if pcs is not None and target % 12 not in pcs:
            alt = nearest_in_scale(pitch, pcs)
            if abs(pitch - alt) * 100.0 <= max_cents:
                target = alt
        dev = (pitch - target) * 100.0
        if abs(dev) > max_cents:
            stats["too_far"] += 1
            continue
        if abs(dev) < deadband:
            stats["in_tune"] += 1
            continue
        move = -dev * strength
        a, b = max(0, int(round(n["t0"] / hop))), min(len(hz), int(round(n["t1"] / hop)))
        for i in range(a, b):
            if hz[i] > 0:
                cents[i] = move
        stats["notes"] += 1
        stats["moves"].append(abs(move))
    # leave consonants alone: no move on the first and last voiced frame of a run, so the glide stays inside the vowel
    edge = [i for i in range(len(hz)) if cents[i] and (i == 0 or hz[i - 1] <= 0 or i + 1 >= len(hz) or hz[i + 1] <= 0)]
    for i in edge:
        cents[i] = 0.0
    moves = stats.pop("moves")
    stats["mean_move_cents"] = round(sum(moves) / len(moves), 1) if moves else 0.0
    stats["max_move_cents"] = round(max(moves), 1) if moves else 0.0
    return {"hop": hop, "cents": [round(c, 1) for c in cents], "ramp": 0.04, "stats": stats}


# ------------------------------------------------------------------------------------- clarity chain

CLARITY = {  # hp Hz, mud dB @ 280 Hz, compressor threshold dB / ratio, presence dB @ 3.2 kHz, air dB shelf, de-ess, lift dB
    "light": {"hp": 80, "mud": -1.5, "thr": -20, "ratio": 2.0, "presence": 2.0, "air": 1.5, "deess": 0.25, "lift": 1.5},
    "medium": {"hp": 90, "mud": -2.5, "thr": -24, "ratio": 3.0, "presence": 3.5, "air": 2.5, "deess": 0.4, "lift": 3.0},
    "strong": {"hp": 100, "mud": -3.5, "thr": -28, "ratio": 4.0, "presence": 5.0, "air": 3.5, "deess": 0.55, "lift": 4.5},
}


def clarity_chain(amount):
    """ffmpeg filter chain for the vocal stem: rumble out, mud down, level the syllables, presence and air up, then a
    de-esser so the lift does not turn into hiss. (No loudness normaliser: the lift is set by measurement.)"""
    c = CLARITY.get(amount)
    if not c:
        raise ValueError("amount must be light, medium or strong")
    return ("highpass=f=%d:p=2,equalizer=f=280:t=q:w=1.0:g=%.1f,"
            "acompressor=threshold=%ddB:ratio=%.1f:attack=8:release=140:knee=6dB,"
            "equalizer=f=3200:t=q:w=1.1:g=%.1f,highshelf=f=9500:t=s:w=0.7:g=%.1f,deesser=i=%.2f:m=0.5:f=0.5:s=o"
            % (c["hp"], c["mud"], c["thr"], c["ratio"], c["presence"], c["air"], c["deess"]))


def mix_filter(vocal_db, inst_db, duck=None):
    """filter_complex for vocal (input 0) + instrumental (input 1) at 48 kHz stereo. duck = (threshold, ratio)."""
    fc = "[0:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,volume=%.2fdB" % vocal_db
    inst = "[1:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,volume=%.2fdB" % inst_db
    if duck:
        fc += ",asplit=2[v][key];%s[i0];[i0][key]sidechaincompress=threshold=%.5f:ratio=%.2f:attack=15:release=250:" \
              "knee=4:makeup=1:detection=rms[i];" % (inst, duck[0], duck[1])
    else:
        fc += "[v];%s[i];" % inst
    return fc + "[v][i]amix=inputs=2:normalize=0[out]"


# --------------------------------------------------------------------------------------- voice maths

def slugify(name):
    s = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")[:40].strip("-")
    return s or "voice"


def octave_shift(source_midi, voice_midi):
    """Semitones to move the song's vocal so it sits in the stored voice's range. Whole octaves only: any other
    shift would put the vocal in a different key from the backing."""
    if source_midi is None or voice_midi is None:
        return 0
    return int(max(-24, min(24, 12 * round((voice_midi - source_midi) / 12.0))))


def timbre_distance(a, b, lo=300.0, hi=8000.0):
    """RMS difference (dB) between two spectral envelopes from tools/f0_track.py `timbre`, level removed."""
    try:
        idx = [i for i, h in enumerate(a["band_hz"]) if lo <= h <= hi]
        x, y = [a["bands_db"][i] for i in idx], [b["bands_db"][i] for i in idx]
        mx, my = sum(x) / len(x), sum(y) / len(y)
        return round(math.sqrt(sum(((p - mx) - (q - my)) ** 2 for p, q in zip(x, y)) / len(x)), 2)
    except Exception:
        return None


def best_window(duration, silences, want=25.0, step=0.5):
    """Start of the `want`-second window with the least silence in it (for trimming a long voice recording)."""
    if duration <= want:
        return 0.0
    sil = [(max(0.0, a), duration if b is None else b) for a, b in silences]
    best, t = (None, 0.0), 0.0
    while t + want <= duration + 1e-6:
        quiet = sum(max(0.0, min(b, t + want) - max(a, t)) for a, b in sil)
        if best[0] is None or quiet < best[0] - 1e-6:
            best = (quiet, t)
        t += step
    return best[1]


# ------------------------------------------------------------------------------------------- plumbing

def ff(args, what="ffmpeg", timeout=900):
    r = S.audiolab._run(args, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError("%s failed: %s" % (what, r.stderr[-500:]))
    return r


def uv_bin():
    uv = shutil.which("uv") or "/opt/homebrew/bin/uv"
    return uv if os.path.exists(uv) else None


def np_tool(job, script, args, timeout=900):
    """Run a numpy helper from tools/ in a uv environment (the server itself stays stdlib-only)."""
    uv = uv_bin()
    if not uv:
        raise RuntimeError("uv is not installed (brew install uv): the pitch tools need it")
    cmd = uv_python(uv, "numpy") + [os.path.join(ROOT, "tools", script)] + list(args)
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace",
                            start_new_session=True)
    if job is not None:
        job.proc = proc
        if job.cancel:
            S.stop_process(proc)
    try:
        out = proc.communicate(timeout=timeout)[0]
    except subprocess.TimeoutExpired:
        S.stop_process(proc)
        raise RuntimeError("%s timed out" % script)
    finally:
        if job is not None:
            job.proc = None
    if job is not None and job.cancel:
        raise S.Cancelled()
    if proc.returncode != 0:
        raise RuntimeError("%s failed: %s" % (script, (out or "")[-600:]))
    return out


def tracker(job, plan):
    """S.Tracker, but a stage ends only on its *own* marker. The stock tracker scans ahead for any later stage with a
    matching marker, and these jobs run the same engine step twice (before and after), so that would skip stages."""
    class Strict(S.Tracker):
        def line(self, text):
            if self.i < len(self.plan) and self.plan[self.i][2] and self.plan[self.i][2] in text:
                S.Tracker.line(self, text)
    return Strict(job, plan)


def mark(job, name=None):
    """Cancel point between steps; with a name, also ends the tracker stage whose marker is '__vocal__ <name>'
    (or an engine step's '__run_end__ <label>' when that step was skipped because its output is cached)."""
    if job.cancel:
        raise S.Cancelled()
    if name and job.tracker:
        job.tracker.line(name if name.startswith("__") else "__vocal__ " + name)


def workdir(sid, name):
    d = os.path.join(S.song_dir(sid), name)
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    return d


def song_meta(sid):
    meta = S.read_json(os.path.join(S.song_dir(sid), "meta.json"))
    if not meta:
        raise ValueError("song not found: %s" % sid)
    return meta


def need_song(job):
    sid = job.params.get("song")
    if not sid:
        raise ValueError("song is required")
    d = S.song_dir(sid)
    if not os.path.exists(os.path.join(d, "song.wav")):
        raise ValueError("this song has no audio yet")
    return sid, d


def have_stems(sid):
    sd = os.path.join(S.song_dir(sid), "stems")
    return os.path.exists(os.path.join(sd, "vocals.wav")) and os.path.exists(os.path.join(sd, "instrumental.wav"))


def stem_silences(voc):
    """Silences in a vocal stem. The threshold follows the stem's own peak, because separated stems carry bleed from
    the band at around -40 dB that must count as silence."""
    peak = S.audiolab.stats(voc).get("peak")
    thr = int(round(max(-45.0, min(-28.0, (peak if peak is not None else -6.0) - 30.0))))
    return S.audiolab.silences(voc, noise_db=thr, min_len=0.4)


def track_pitch(job, wav, tmp, name="f0"):
    mono = os.path.join(tmp, name + ".wav")
    ff(["-y", "-i", wav, "-ac", "1", "-ar", "32000", "-c:a", "pcm_s16le", mono], "pitch prep")
    out = os.path.join(tmp, name + ".json")
    np_tool(job, "f0_track.py", ["track", mono, out])
    return (S.read_json(out, {}) or {}).get("hz") or []


def backing_tuning(job, inst, tmp):
    """Cents the backing sits from A440; 0 when the measurement is too vague to trust."""
    if not inst or not os.path.exists(inst):
        return 0.0
    mono = os.path.join(tmp, "backing.wav")
    ff(["-y", "-i", inst, "-ac", "1", "-ar", "22050", "-c:a", "pcm_s16le", mono], "tuning prep")
    out = os.path.join(tmp, "tuning.json")
    np_tool(job, "f0_track.py", ["tuning", mono, out])
    r = S.read_json(out, {}) or {}
    return float(r.get("cents") or 0.0) if (r.get("strength") or 0) >= 0.35 else 0.0


def timbre_of(job, wav, tmp, name):
    mono = os.path.join(tmp, name + ".wav")
    ff(["-y", "-i", wav, "-ac", "1", "-ar", "32000", "-c:a", "pcm_s16le", mono], "timbre prep")
    out = os.path.join(tmp, name + ".json")
    np_tool(job, "f0_track.py", ["timbre", mono, out])
    return S.read_json(out, {}) or {}


def median_midi(hz):
    v = [hz_to_midi(f) for f in hz if f > 0]
    return round(statistics.median(v), 1) if len(v) >= 25 else None


def cut_chunks(voc, chunks, folder, sr, tails=None):
    """Write each chunk as a mono WAV. tails[i] extra seconds are kept after chunk i (for a crossfade into the next)."""
    os.makedirs(folder, exist_ok=True)
    names = []
    for i, (a, b) in enumerate(chunks):
        name = "c%03d" % i
        n = b - a + (tails[i] if tails else 0.0)
        ff(["-y", "-ss", "%.3f" % a, "-t", "%.3f" % n, "-i", voc, "-ac", "1", "-ar", str(sr),
            "-c:a", "pcm_s16le", os.path.join(folder, name + ".wav")], "chunking")
        names.append(name)
    return names


def joins(chunks, overlap=0.06):
    """Chunks cut in the middle of singing (no silence to cut in) touch each other: those get `overlap` seconds of
    shared audio and a crossfade instead of two fades with a dip between them. Returns (tails, leads) per chunk."""
    touch = [i + 1 < len(chunks) and chunks[i + 1][0] - chunks[i][1] < 0.01 for i in range(len(chunks))]
    tails = [overlap if t else 0.0 for t in touch]
    leads = [overlap if i > 0 and touch[i - 1] else 0.0 for i in range(len(chunks))]
    return tails, leads


def read_notes(job, voc, tmp, log_path):
    """Note model over the sung stretches of a vocal stem, one engine session for all chunks."""
    if not os.path.exists(NOTE_MODEL):
        raise RuntimeError("the note-reading model is not installed (audiocpp_model_manager install rosvot_f32)")
    dur = S.audiolab.duration(voc)
    chunks = plan_chunks(dur, stem_silences(voc))
    if not chunks:
        return [], chunks
    ind, outd = os.path.join(tmp, "in"), os.path.join(tmp, "out")
    os.makedirs(outd, exist_ok=True)
    names = cut_chunks(voc, chunks, ind, 24000)
    S.run_cli(job, S.tool_args("rosvot", NOTE_MODEL, "midi") + [
        "--batch-audio-dir", ind, "--out-dir", outd, "--request-option", "output_format=json"], "Reading notes", log_path)
    raw, base = [], 0
    for name, (a, b) in zip(names, chunks):
        data = S.read_json(os.path.join(outd, name + ".json"), {}) or {}
        if "notes" not in data and isinstance(data.get("data"), dict):
            data = data["data"]
        top = 0
        for n in data.get("notes") or []:
            w = int(n.get("word_index") or 0)
            top = max(top, w)
            raw.append({"pitch": int(n.get("pitch") or 0), "start": a + float(n["start"]),
                        "end": min(b, a + float(n["end"])), "word_index": base + w})
        base += top
    return raw, chunks


def notes_seconds(voc):
    sung = sum(b - a for a, b in plan_chunks(S.audiolab.duration(voc), stem_silences(voc)))
    return sung, 6 + 0.72 * sung


def vocal_notes(job, sid, save=True):
    """Notes + pitch contour + score for a song's vocal stem (separating it first when needed)."""
    d = S.song_dir(sid)
    log_path = os.path.join(d, "vocal.log")
    voc, inst = S.separate_vocals(job, sid, log_path)
    mark(job)
    tmp = workdir(sid, ".vnotes")
    try:
        t0 = time.time()
        raw, chunks = read_notes(job, voc, tmp, log_path)
        t_notes = time.time() - t0
        mark(job, "__run_end__ Reading notes")
        job.detail = "tracking pitch"
        t0 = time.time()
        hz = track_pitch(job, voc, tmp)
        ref = backing_tuning(job, inst, tmp)
        words = S.read_json(os.path.join(d, "words.json"), None)
        doc = measure(raw, hz, key=declared_keys(sid), ref_cents=ref, words=words if isinstance(words, list) else None)
        doc.update({"song": sid, "created": time.time(), "duration": round(S.audiolab.duration(voc), 2),
                    "chunks": [list(c) for c in chunks],
                    "seconds": {"notes": round(t_notes, 1), "pitch": round(time.time() - t0, 1)}})
        mark(job, "pitch")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if save:
        S.write_json(os.path.join(d, "vocal_notes.json"), doc)
    return doc


def declared_keys(sid):
    """Keys this song claims, most trusted first: the K: field of its score, the analysis, the style prompt."""
    d = S.song_dir(sid)
    out = []
    try:
        with open(os.path.join(d, "score.abc"), encoding="utf-8") as f:
            m = re.search(r"^K:\s*([^\n%]+)", f.read(), re.M)
        if m:
            out.append((m.group(1).strip(), "score"))
    except OSError:
        pass
    a = S.read_json(os.path.join(d, "analysis.json"), {}) or {}
    if isinstance(a.get("key"), str) and a["key"].strip():
        out.append((a["key"].strip(), "analysis"))
    k = song_meta(sid).get("key")
    if isinstance(k, str) and k.strip():
        out.append((k.strip(), "song"))
    return out


def notes_plan(sid):
    """Tracker stages for one notes pass on a song."""
    plan = []
    if have_stems(sid):
        _, est = notes_seconds(os.path.join(S.song_dir(sid), "stems", "vocals.wav"))
    else:
        dur = S.audiolab.duration(os.path.join(S.song_dir(sid), "song.wav"))
        plan.append(["Isolating vocals", SEP_S(dur), "__run_end__ Isolating vocals"])
        est = 6 + 0.72 * 0.65 * dur
    plan.append(["Reading notes", est, "__run_end__ Reading notes"])
    plan.append(["Tracking pitch", 5, "__vocal__ pitch"])
    return plan


def parent_lufs(sid):
    m = S.audiolab.loudness(os.path.join(S.song_dir(sid), "song.wav"))
    return m["i"] if m["i"] is not None else -14.0


def finish_version(job, sid, vocal, inst, what, note, extra, duck=None, vocal_db=0.0):
    """New vocal + untouched instrumental -> mix (gains pulled down) -> transparent master at the parent's loudness
    -> library version. Returns the new song id."""
    d = S.song_dir(sid)
    tmp = os.path.join(d, ".vmix")
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp)
    try:
        mix = os.path.join(tmp, "mix.wav")
        ff(["-y", "-i", vocal, "-i", inst, "-filter_complex", mix_filter(vocal_db + HEADROOM, HEADROOM, duck),
            "-map", "[out]", "-c:a", "pcm_f32le", mix], "mixing")     # float: the sum cannot clip before the master
        out = os.path.join(tmp, "master.wav")
        res = S.audiolab.master(mix, out, "transparent", target=parent_lufs(sid), log=S.log)
        pm = song_meta(sid)
        ex = {"has_stems": False, "stems": [], "edits": [{"t": time.time(), "what": note}],
              "meters": {k: res["meters"].get(k) for k in ("lufs", "true_peak", "lra", "plr")}}
        ex.update(extra or {})
        if job.params.get("project"):
            ex["project"] = str(job.params["project"])[:80]
        new = S.derive_song(job, sid, out, "%s · %s" % (pm.get("title") or "song", what), kind=job.kind, note=note,
                            extra=ex)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return new


def tools_used(sid, *keys):
    return sorted(set((song_meta(sid).get("tools_used") or []) + ["mel_band_roformer"] + list(keys)))


# ------------------------------------------------------------------------------------------------ jobs

def job_notes(job):
    """vocal-notes: what was sung, note by note, and how in tune it is."""
    sid, _ = need_song(job)
    job.tracker = tracker(job, notes_plan(sid))
    doc = vocal_notes(job, sid)
    job.result = {"song": sid, "pitch_score": doc["pitch_score"], "in_key_pct": doc["in_key_pct"],
                  "mean_abs_cents": doc["mean_abs_cents"], "notes": doc["counts"]["notes"], "off": doc["counts"]["off"],
                  "key": doc["key"], "range": doc["range"]}


def render_tuned(job, voc, plan, tmp):
    """Vocal stem -> 48 kHz stereo float -> tools/f0_tune.py -> 24-bit WAV."""
    raw_in, raw_out = os.path.join(tmp, "in.f32"), os.path.join(tmp, "out.f32")
    ff(["-y", "-i", voc, "-ar", "48000", "-ac", "2", "-f", "f32le", raw_in], "tune prep")
    plan_path = os.path.join(tmp, "plan.json")
    S.write_json(plan_path, {k: plan[k] for k in ("hop", "cents", "ramp")})
    out = np_tool(job, "f0_tune.py", [raw_in, raw_out, "--sr", "48000", "--ch", "2", "--plan", plan_path])
    wav = os.path.join(tmp, "vocals-tuned.wav")
    ff(["-y", "-f", "f32le", "-ar", "48000", "-ac", "2", "-i", raw_out, "-c:a", "pcm_s24le", wav], "tune write")
    for f in (raw_in, raw_out):
        os.remove(f)
    return wav, out.strip().splitlines()[-1] if out.strip() else ""


def job_tune(job):
    """vocal-tune: move each off-pitch note's median to its target; put the vocal back; master; re-measure."""
    p = job.params
    sid, d = need_song(job)
    try:
        strength = max(0.0, min(1.0, float(p.get("strength", 0.8))))
        max_cents = max(5.0, min(100.0, float(p.get("max_cents") or 60)))
    except (TypeError, ValueError):
        raise ValueError("strength and max_cents must be numbers")
    scale = p.get("scale") or "key"
    if scale not in ("key", "chromatic"):
        raise ValueError("scale must be key or chromatic")
    if strength <= 0:
        raise ValueError("strength 0 changes nothing")
    verify = p.get("verify") or "full"
    if verify not in ("full", "quick"):
        raise ValueError("verify must be full or quick")
    doc = S.read_json(os.path.join(d, "vocal_notes.json"))
    fresh = not doc or p.get("fresh")
    dur = S.audiolab.duration(os.path.join(d, "song.wav"))
    plan = (notes_plan(sid) if fresh else []) + [
        ["Tuning", 6 + dur * 0.06, "__vocal__ tune"], ["Mixing and mastering", 10 + dur * 0.08, "__vocal__ mix"]]
    if verify == "full":
        plan += [["Isolating the new vocal", SEP_S(dur), "__run_end__ Isolating vocals"],
                 ["Measuring the result", 6 + 0.72 * 0.65 * dur, "__vocal__ pitch"]]
    job.tracker = tracker(job, plan)
    if fresh:
        doc = vocal_notes(job, sid)
    tp = tune_plan(doc, strength, scale, max_cents)
    if not tp["stats"]["notes"]:
        raise ValueError("Nothing to tune: every note is already within a few cents of its target.")
    voc, inst = S.separate_vocals(job, sid, os.path.join(d, "vocal.log"))
    tmp = workdir(sid, ".vtune")
    try:
        job.detail = "tuning %d notes" % tp["stats"]["notes"]
        tuned, report = render_tuned(job, voc, tp, tmp)
        mark(job, "tune")
        st = tp["stats"]
        note = ("Vocal tuned: %d notes moved by %.0f cents on average (largest %.0f), strength %d%%, %s. "
                "Notes read with ROSVOT; pitch moved per note with WSOLA + resampling (tools/f0_tune.py)."
                % (st["notes"], st["mean_move_cents"], st["max_move_cents"], round(strength * 100),
                   ("to " + doc["key"]) if scale == "key" and doc.get("key") else "to the nearest semitone"))
        job.detail = "mixing and mastering"
        new = finish_version(job, sid, tuned, inst, "tuned", note, {
            "tools_used": tools_used(sid, "rosvot"),
            "vocal_edit": {"tool": "vocal-tune", "strength": strength, "scale": scale, "max_cents": max_cents,
                           "notes_moved": st["notes"], "mean_move_cents": st["mean_move_cents"]}})
        mark(job, "mix")
        # the same pitch contour measured on the tuned stem with the parent's own note boundaries
        same = measure_same_notes(job, doc, tuned, tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    before, after = summary(doc), summary(same)
    if verify == "full":
        # the same measurement as before, from scratch: separate the vocal from the new mix, read its notes again
        after = summary(vocal_notes(job, new))
        S.update_meta(new, {"has_stems": True})
    job.result = {"song": new, "before": before, "after": after, "after_same_notes": summary(same), "verify": verify,
                  "notes_moved": st["notes"], "notes_left": st["too_far"], "mean_move_cents": st["mean_move_cents"],
                  "scale": scale, "key": doc.get("key"), "shifter": report}
    S.update_meta(new, lambda m: m.update(vocal_edit=dict(m.get("vocal_edit") or {}, before=before, after=after,
                                                          verify=verify)))


def measure_same_notes(job, doc, wav, tmp):
    hz = track_pitch(job, wav, tmp, "f0-tuned")
    raw = [{"pitch": n.get("label", n["midi"]), "start": n["t0"], "end": n["t1"], "word_index": n.get("group")}
           for n in doc.get("notes") or []]
    return measure(raw, hz, key=[(doc.get("key") or "", doc.get("key_source") or "song")],
                   ref_cents=doc.get("ref_cents") or 0.0)


def sung_level(qc):
    """Mean level (dB) of the separated vocal over the sung sections of a take check, weighted by section length."""
    rows = [(v["t1"] - v["t0"], v["db"]) for v in (qc or {}).get("vocal_sections") or []
            if v.get("db") is not None and v.get("name", "").split()[0] in S.qc.SUNG and v["t1"] > v["t0"]]
    if not rows:
        rows = [(v["t1"] - v["t0"], v["db"]) for v in (qc or {}).get("vocal_sections") or []
                if v.get("db") is not None and v["db"] > -45 and v["t1"] > v["t0"]]
    tot = sum(w for w, _ in rows)
    return round(sum(w * db for w, db in rows) / tot, 1) if tot else None


def balance_db(sid):
    """Vocal stem level minus instrumental stem level (integrated LUFS): how far forward the voice sits."""
    sd = os.path.join(S.song_dir(sid), "stems")
    v = S.audiolab.loudness(os.path.join(sd, "vocals.wav"))["i"]
    i = S.audiolab.loudness(os.path.join(sd, "instrumental.wav"))["i"]
    return round(v - i, 1) if v is not None and i is not None else None


def duck_setting(voc_out, inst, vocal_db, cuts, tmp, want=1.5):
    """Sidechain (threshold, ratio) that takes about `want` dB off the backing while the voice sings, and the depth
    actually measured. Start from the static curve (reduction = level over threshold x (1 - 1/ratio), threshold 12 dB
    under the vocal), render the ducked backing, measure it over the sung sections, correct once or twice."""
    rms = S.audiolab.stats(voc_out).get("rms")
    level = (rms if rms is not None else -24.0) + vocal_db + HEADROOM + 6.0    # sung parts sit above the file RMS
    thr = max(0.001, min(0.9, 10 ** ((level - 12.0) / 20.0)))
    total = S.audiolab.duration(inst)
    cuts = [c for c in cuts if c[1] - c[0] >= 2.0] or [(0.0, total)]
    plain = os.path.join(tmp, "backing.wav")
    ducked = os.path.join(tmp, "backing-ducked.wav")
    ff(["-y", "-i", inst, "-af", "aresample=48000,volume=%.2fdB" % HEADROOM, "-c:a", "pcm_f32le", plain], "duck prep")
    base = S.audiolab.section_levels(plain, cuts, total)
    aim, depth, ratio = want, None, 1.0 / (1.0 - want / 12.0)
    for _ in range(3):
        ratio = max(1.02, min(4.0, 1.0 / (1.0 - min(0.75, aim / 12.0))))
        fc = mix_filter(vocal_db + HEADROOM, HEADROOM, (thr, ratio)).replace("[v][i]amix=inputs=2:normalize=0[out]",
                                                                             "[v]anullsink")
        ff(["-y", "-i", voc_out, "-i", inst, "-filter_complex", fc, "-map", "[i]", "-c:a", "pcm_f32le", ducked], "duck test")
        got = S.audiolab.section_levels(ducked, cuts, total)
        rows = [(c[1] - c[0], a - b) for c, a, b in zip(cuts, base, got) if a is not None and b is not None]
        depth = sum(w * x for w, x in rows) / max(1e-9, sum(w for w, _ in rows)) if rows else 0.0
        if abs(depth - want) <= 0.3 or depth <= 0.05:
            break
        aim = max(0.2, min(8.0, aim * want / depth))
    for f in (plain, ducked):
        if os.path.exists(f):
            os.remove(f)
    return (thr, round(ratio, 3)), round(depth, 2)


def shape_vocal(voc, amount, tmp):
    """Clarity chain on a vocal stem, then the level lift. The chain (compression above all) changes the level, so the
    lift is set by measuring: chain -> measure -> gain + a peak limiter at -1 dBFS -> measure -> correct.
    Returns (path of the shaped 48 kHz vocal, lift actually reached in LU)."""
    cfg = CLARITY[amount]
    a = S.audiolab.loudness(voc)["i"]
    toned = os.path.join(tmp, "vocals-toned.wav")
    ff(["-y", "-i", voc, "-af", "aresample=48000," + clarity_chain(amount), "-c:a", "pcm_f32le", toned], "clarity chain")
    b = S.audiolab.loudness(toned)["i"]
    if a is None or b is None:
        raise RuntimeError("the vocal stem is silent")
    out = os.path.join(tmp, "vocals-clear.wav")
    gain, got = (a + cfg["lift"]) - b, None
    for _ in range(3):
        ff(["-y", "-i", toned, "-af", "volume=%.2fdB,alimiter=limit=-1dB:level=false:attack=3:release=60:asc=1:latency=1"
            % gain, "-c:a", "pcm_s24le", out], "vocal level")
        got = S.audiolab.loudness(out)["i"]
        if got is None or abs((a + cfg["lift"]) - got) < 0.2:
            break
        gain += (a + cfg["lift"]) - got
    os.remove(toned)
    return out, round((got if got is not None else a) - a, 1)


def job_clarity(job):
    """vocal-clarity: tone + dynamics chain on the vocal stem, a measured level lift, optional ducking of the backing,
    then a real take check on the new version to see whether the words are understood better."""
    p = job.params
    sid, d = need_song(job)
    amount = p.get("amount") or "medium"
    clarity_chain(amount)                        # validates the amount
    cfg = CLARITY[amount]
    duck = bool(p.get("duck"))
    dur = S.audiolab.duration(os.path.join(d, "song.wav"))
    before_qc = S.read_json(os.path.join(d, "qc.json"))
    plan = []
    if not before_qc:
        plan += ([] if have_stems(sid) else [["Isolating vocals", SEP_S(dur), "__run_end__ Isolating vocals"]]) + [
            ["Checking the original", 20 + dur * 0.3, "__run_end__ Transcribing vocals"]]
    elif not have_stems(sid):
        plan.append(["Isolating vocals", SEP_S(dur), "__run_end__ Isolating vocals"])
    plan += [["Shaping the vocal", 8 + dur * 0.05, "__vocal__ shape"],
             ["Mixing and mastering", 10 + dur * 0.08, "__vocal__ mix"],
             ["Isolating the new vocal", SEP_S(dur), "__run_end__ Isolating vocals"],
             ["Reading the words back", 20 + dur * 0.3, "__run_end__ Transcribing vocals"], ["Scoring", 6, None]]
    job.tracker = tracker(job, plan)
    if not before_qc:
        before_qc = S.check_song(job, sid)
    voc, inst = S.separate_vocals(job, sid, os.path.join(d, "vocal.log"))
    mark(job)
    tmp = workdir(sid, ".vclear")
    try:
        job.detail = "shaping the vocal"
        shaped, lift = shape_vocal(voc, amount, tmp)
        gain = 0.0
        ds, depth = None, None
        if duck:
            cuts = [(v["t0"], v["t1"]) for v in before_qc.get("vocal_sections") or []
                    if v.get("db") is not None and v["db"] > -35]
            ds, depth = duck_setting(shaped, inst, gain, cuts, tmp)
        mark(job, "shape")
        note = ("Vocal clarity (%s): high-pass %d Hz, %.1f dB at 280 Hz, compression %.0f:1, +%.1f dB presence at "
                "3.2 kHz, +%.1f dB air, de-esser, vocal +%.1f dB%s (ffmpeg filters)."
                % (amount, cfg["hp"], cfg["mud"], cfg["ratio"], cfg["presence"], cfg["air"], lift,
                   ", backing ducked %.1f dB under the voice" % depth if duck and depth is not None else ""))
        job.detail = "mixing and mastering"
        new = finish_version(job, sid, shaped, inst, "clearer vocal", note, {
            "tools_used": tools_used(sid),
            "vocal_edit": {"tool": "vocal-clarity", "amount": amount, "duck": duck, "lift_db": lift,
                           "duck_db": depth}},
            duck=ds, vocal_db=gain)
        mark(job, "mix")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    job.detail = "checking the new version"
    after_qc = S.check_song(job, new)
    res = {"song": new, "amount": amount, "duck": duck, "duck_db": depth,
           "lyric_match_before": before_qc.get("lyric_match"), "lyric_match_after": after_qc.get("lyric_match"),
           "vocal_db_before": sung_level(before_qc), "vocal_db_after": sung_level(after_qc),
           "balance_db_before": balance_db(sid), "balance_db_after": balance_db(new),
           "qc_before": before_qc.get("score"), "qc_after": after_qc.get("score"),
           "words_before": len((S.read_json(os.path.join(d, "words.json"), []) or [])),
           "words_after": len((S.read_json(os.path.join(S.song_dir(new), "words.json"), []) or []))}
    job.result = res
    S.update_meta(new, lambda m: m.update(vocal_edit=dict(
        m.get("vocal_edit") or {}, **{k: v for k, v in res.items() if k.endswith(("_before", "_after"))})))


def load_voice(slug):
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,60}", slug or ""):
        raise ValueError("voice not found")
    d = os.path.join(VOICES, slug)
    info = S.read_json(os.path.join(d, "voice.json"))
    if not info or not os.path.exists(os.path.join(d, "ref.wav")):
        raise ValueError("voice not found")
    return d, info


def envelope_lag(a, b, reach=0.3):
    """Seconds by which b lags a, from 10 ms loudness envelopes (positive = b is late)."""
    import array

    def env(path):
        r = subprocess.run([S.audiolab.FFMPEG, "-v", "error", "-i", path, "-ac", "1", "-ar", "8000", "-f", "s16le", "-"],
                           capture_output=True, timeout=300)
        x = array.array("h")
        x.frombytes(r.stdout[:len(r.stdout) // 2 * 2])
        return [sum(abs(v) for v in x[i:i + 80]) for i in range(0, len(x) - 80, 80)]
    ea, eb = env(a), env(b)
    n = min(len(ea), len(eb))
    if n < 200:
        return 0.0
    best, lag = None, 0
    k = int(reach * 100)
    for d in range(-k, k + 1):
        s = sum(ea[i] * eb[i + d] for i in range(max(0, -d), min(n, n - d), 3))
        if best is None or s > best:
            best, lag = s, d
    return lag / 100.0


def job_swap(job):
    """voice-swap: singing voice conversion of the vocal stem to a stored voice, chunk by chunk, back at 48 kHz."""
    p = job.params
    sid, d = need_song(job)
    vdir, voice = load_voice(p.get("voice"))
    if not os.path.exists(VOICE_MODEL):
        raise RuntimeError("the voice model is not installed (audiocpp_model_manager install soulx_singer_svc_q8_0)")
    try:
        blend = max(0.0, min(1.0, float(p.get("mix", 1.0) if p.get("mix") is not None else 1.0)))
        steps = int(max(8, min(64, int(p.get("steps") or 32))))
    except (TypeError, ValueError):
        raise ValueError("mix and steps must be numbers")
    if blend <= 0:
        raise ValueError("mix 0 keeps the original voice: nothing to do")
    dur = S.audiolab.duration(os.path.join(d, "song.wav"))
    log_path = os.path.join(d, "vocal.log")
    if have_stems(sid):
        sung = notes_seconds(os.path.join(d, "stems", "vocals.wav"))[0]
        plan = []
    else:
        sung = 0.65 * dur
        plan = [["Isolating vocals", SEP_S(dur), "__run_end__ Isolating vocals"]]
    plan += [["Converting the voice", 30 + sung * (0.5 + 3.0 * steps / 32.0), "__run_end__ Converting the voice"],
             ["Rebuilding the vocal", 10 + dur * 0.05, "__vocal__ rebuild"],
             ["Mixing and mastering", 10 + dur * 0.08, "__vocal__ mix"]]
    job.tracker = tracker(job, plan)
    voc, inst = S.separate_vocals(job, sid, log_path)
    mark(job)
    tmp = workdir(sid, ".vswap")
    try:
        chunks = plan_chunks(S.audiolab.duration(voc), stem_silences(voc))
        if not chunks:
            raise ValueError("no singing found in this song's vocal stem")
        src_hz = track_pitch(job, voc, tmp, "src")
        src_mid = median_midi(src_hz)
        shift = p.get("pitch_shift", "auto")
        if shift in (None, "", "auto"):
            if voice.get("median_midi") is None:          # the pitch tools failed when this voice was added
                voice["median_midi"] = median_midi(track_pitch(job, os.path.join(vdir, "ref.wav"), tmp, "voice"))
            shift, auto = octave_shift(src_mid, voice.get("median_midi")), True
        else:
            try:
                shift, auto = int(max(-24, min(24, round(float(shift))))), False
            except (TypeError, ValueError):
                raise ValueError("pitch_shift must be a number of semitones or \"auto\"")
        ind, outd = os.path.join(tmp, "in"), os.path.join(tmp, "out")
        os.makedirs(outd)
        tails, leads = joins(chunks)
        names = cut_chunks(voc, chunks, ind, 44100, tails)
        t0 = time.time()
        S.run_cli(job, S.tool_args("soulx_singer", VOICE_MODEL, "svc") + [
            "--batch-audio-dir", ind, "--voice-ref", os.path.join(vdir, "ref.wav"), "--out-dir", outd,
            "--out-format", "float32", "--request-option", "seed=%d" % int(p.get("seed") or 2026),
            "--request-option", "pitch_shift=%d" % shift, "--request-option", "num_steps=%d" % steps],
            "Converting the voice", log_path)
        t_model = time.time() - t0
        job.detail = "rebuilding the vocal"
        # each converted chunk goes back at its own time, at the level of the stretch it replaces
        inputs, parts, labels = [], [], []
        made = sorted(f for f in os.listdir(outd) if f.endswith(".wav"))
        for k, (name, (a, b)) in enumerate(zip(names, chunks)):
            hit = [f for f in made if f.startswith(name)]
            if not hit:
                raise RuntimeError("the voice model returned nothing for %.0f-%.0f s" % (a, b))
            conv = os.path.join(outd, hit[0])
            want = S.audiolab.stats(os.path.join(ind, name + ".wav")).get("rms")
            got = S.audiolab.stats(conv).get("rms")
            g = max(-24.0, min(24.0, (want - got))) if want is not None and got is not None else 0.0
            n = b - a + tails[k]
            fin, fout = leads[k] or 0.02, tails[k] or 0.03
            inputs += ["-i", conv]
            parts.append("[%d:a]aresample=48000,atrim=0:%.3f,volume=%.2fdB,afade=t=in:d=%.3f,"
                         "afade=t=out:st=%.3f:d=%.3f,adelay=%d:all=1[c%d]"
                         % (k, n, g, fin, max(0.0, n - fout), fout, int(round(a * 1000)), k))
            labels.append("[c%d]" % k)
        conv48 = os.path.join(tmp, "converted.wav")
        fc = ";".join(parts) + ";" + "".join(labels) + ("amix=inputs=%d:normalize=0," % len(labels) if len(labels) > 1
                                                       else "") + "apad=whole_dur=%.3f[out]" % dur
        ff(["-y"] + inputs + ["-filter_complex", fc, "-map", "[out]", "-t", "%.3f" % dur, "-ac", "1",
                              "-c:a", "pcm_f32le", conv48], "placing chunks")
        lag = envelope_lag(voc, conv48)
        # the model writes 24 kHz: nothing of the new voice exists above 12 kHz. The breath/sibilance band above that
        # is taken from the original stem (not pitched, so it survives an octave shift), then the original is blended in
        # if asked for.
        new_voc = os.path.join(tmp, "vocals-swapped.wav")
        fix = ("adelay=%d:all=1" % int(-lag * 1000)) if lag <= -0.015 else (
            "atrim=start=%.3f,asetpts=PTS-STARTPTS" % lag if lag >= 0.015 else "anull")
        ff(["-y", "-i", conv48, "-i", voc, "-filter_complex",
            "[0:a]%s,pan=stereo|c0=c0|c1=c0,volume=%.3f[c];"
            "[1:a]aresample=48000,aformat=channel_layouts=stereo,asplit=2[o1][o2];"
            "[o1]highpass=f=12000:p=2,highpass=f=12000:p=2,volume=%.3f[air];[o2]volume=%.3f[dry];"
            "[c][air][dry]amix=inputs=3:normalize=0,apad=whole_dur=%.3f,atrim=0:%.3f[out]"
            % (fix, blend, blend, 1.0 - blend, dur, dur), "-map", "[out]", "-c:a", "pcm_s24le", new_voc], "rebuilding")
        mark(job, "rebuild")
        # what changed, measured on the stems
        new_hz = track_pitch(job, new_voc, tmp, "new")
        tb_src, tb_new = timbre_of(job, voc, tmp, "tb-src"), timbre_of(job, new_voc, tmp, "tb-new")
        tb_ref = timbre_of(job, os.path.join(vdir, "ref.wav"), tmp, "tb-ref")
        both = [abs(1200.0 * math.log((y / x) / (2.0 ** (shift / 12.0)), 2)) for x, y in zip(src_hz, new_hz)
                if x > 0 and y > 0]
        air = S.audiolab._run(["-i", voc, "-af", "highpass=f=12000:p=2,highpass=f=12000:p=2,astats=measure_perchannel=none",
                               "-f", "null", "-"]).stderr
        m_air = re.search(r"RMS level dB:\s+(-?[\d.]+|-inf)", air)
        change = {"pitch_shift": shift, "auto": auto, "lag_ms": int(round(lag * 1000)),
                  "median_midi_before": src_mid, "median_midi_after": median_midi(new_hz),
                  "voice_median_midi": voice.get("median_midi"),
                  "centroid_hz_before": tb_src.get("centroid_hz"), "centroid_hz_after": tb_new.get("centroid_hz"),
                  "voice_centroid_hz": tb_ref.get("centroid_hz"),
                  "envelope_db_to_original": timbre_distance(tb_new, tb_src),
                  "envelope_db_to_voice_before": timbre_distance(tb_src, tb_ref),
                  "envelope_db_to_voice_after": timbre_distance(tb_new, tb_ref),
                  "melody_kept_pct": round(100.0 * sum(1 for c in both if c < 50) / len(both), 1) if both else None,
                  "melody_median_cents": round(statistics.median(both), 1) if both else None,
                  "original_above_12k_db": None if not m_air or m_air.group(1) == "-inf" else round(float(m_air.group(1)), 1),
                  "original_vocal_db": S.audiolab.stats(voc).get("rms"),
                  "chunks": len(chunks), "sung_seconds": round(sum(b - a for a, b in chunks), 1),
                  "model_seconds": round(t_model, 1), "steps": steps}
        note = ("Vocal converted to the stored voice “%s” (%s%d semitones, %d%% new voice). Singing voice "
                "conversion: SoulX-Singer SVC, %d steps, 24 kHz mono output; the band above 12 kHz is kept from the "
                "original vocal." % (voice.get("name") or voice["slug"], "auto: " if auto else "", shift,
                                     round(blend * 100), steps))
        job.detail = "mixing and mastering"
        pm = song_meta(sid)
        new = finish_version(job, sid, new_voc, inst, "new voice", note, {
            "rights_flags": sorted(set((pm.get("rights_flags") or []) + ["voice_clone"])), "voice": voice["slug"],
            "tools_used": tools_used(sid, "soulx_singer"),
            "vocal_edit": dict(change, tool="voice-swap", voice=voice["slug"], voice_name=voice.get("name"), mix=blend)})
        mark(job, "mix")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    warn = []
    if shift % 12:
        warn.append("A shift of %d semitones is not a whole octave: the vocal is now in a different key from the backing." % shift)
    job.result = {"song": new, "voice": voice["slug"], "pitch_shift": shift, "mix": blend, "voice_change": change,
                  "warnings": warn}


# ------------------------------------------------------------------------------------- GET / POST

def get_notes(params):
    sid = params.get("song") or ""
    return S.read_json(os.path.join(S.song_dir(sid), "vocal_notes.json"), {}) or {}


def get_voices(params):
    out = []
    if os.path.isdir(VOICES):
        for slug in sorted(os.listdir(VOICES)):
            info = S.read_json(os.path.join(VOICES, slug, "voice.json"))
            if slug.startswith(".") or not info or not os.path.exists(os.path.join(VOICES, slug, "ref.wav")):
                continue
            row = {"slug": slug, "name": info.get("name") or slug, "url": "/files/x/voices/%s/ref.wav" % slug,
                   "dur": info.get("dur"), "created": info.get("created"), "notes": info.get("notes") or ""}
            if info.get("median_midi") is not None:
                row["median_midi"] = info["median_midi"]
            if info.get("pitch_error"):
                row["warnings"] = [NO_PITCH]
            out.append(row)
    out.sort(key=lambda v: -(v["created"] or 0))
    return {"voices": out}


def voice_add(body):
    """Store a cleaned mono reference of a voice. Refuses without consent: `consent` must be JSON true."""
    with VOICE_LOCK:
        return _voice_add(body)


def _voice_add(body):
    if body.get("consent") is not True:
        raise ValueError("Consent is required: tick “%s”" % CONSENT)
    name = re.sub(r"\s+", " ", str(body.get("name") or "")).strip()[:60]
    if not name:
        raise ValueError("Give the voice a name.")
    up = str(body.get("upload") or "")
    src = os.path.join(S.UPLOADS, up)
    if not up or up != os.path.basename(up) or up.startswith(".") or not os.path.isfile(src):
        raise ValueError("Upload the recording first (upload not found).")
    os.makedirs(VOICES, exist_ok=True)
    base = slug = slugify(name)
    k = 2
    while os.path.exists(os.path.join(VOICES, slug)):
        slug, k = "%s-%d" % (base, k), k + 1
    tmp = os.path.join(VOICES, ".tmp-" + slug)
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp)
    try:
        cut = []
        if body.get("start") not in (None, ""):
            cut += ["-ss", "%.3f" % max(0.0, float(body["start"]))]
        cut += ["-to", "%.3f" % float(body["end"])] if body.get("end") not in (None, "") else ["-t", "600"]
        a = os.path.join(tmp, "a.wav")
        r = S.audiolab._run(["-y"] + cut + ["-i", src, "-vn", "-ac", "1", "-ar", "44100",
                                           "-af", "highpass=f=70:p=2", "-c:a", "pcm_s16le", a], timeout=300)
        if r.returncode != 0 or not os.path.exists(a):
            raise ValueError("Could not read that recording as audio.")
        dur = S.audiolab.duration(a)
        peak = S.audiolab.stats(a).get("peak")
        if peak is None or peak < -50:
            raise ValueError("That recording is silent.")
        sil = S.audiolab.silences(a, noise_db=int(round(max(-50.0, peak - 35.0))), min_len=0.3)
        quiet = sum((dur if e is None else e) - s for s, e in sil)
        if dur - quiet < 5.0:
            raise ValueError("Only %.0f s of voice in that recording. Give 10 to 60 seconds of one voice, without "
                             "music behind it." % max(0.0, dur - quiet))
        # keep the 25 s with the most voice in them; trim silence at the ends of shorter recordings
        if dur > 30.0:
            t0 = best_window(dur, sil, 25.0)
            t1 = t0 + 25.0
        else:
            t0 = sil[0][1] if sil and sil[0][0] <= 0.05 and sil[0][1] else 0.0
            t1 = sil[-1][0] if sil and (sil[-1][1] is None or sil[-1][1] >= dur - 0.05) else dur
            t0, t1 = max(0.0, t0 - 0.1), min(dur, t1 + 0.2)
        n = t1 - t0
        ref = os.path.join(tmp, "ref.wav")
        gain = max(-30.0, min(30.0, -3.0 - peak))             # static gain to a -3 dBFS peak (never a normaliser)
        ff(["-y", "-ss", "%.3f" % t0, "-t", "%.3f" % n, "-i", a, "-af",
            "volume=%.2fdB,afade=t=in:d=0.02,afade=t=out:st=%.3f:d=0.05" % (gain, max(0.0, n - 0.05)),
            "-c:a", "pcm_s16le", ref], "voice trim")
        os.remove(a)
        info = {"slug": slug, "name": name, "notes": str(body.get("notes") or "").strip()[:200],
                "created": time.time(), "dur": round(S.audiolab.duration(ref), 1), "source": up,
                "window": [round(t0, 2), round(t1, 2)], "sample_rate": 44100,
                "consent": {"given": True, "statement": CONSENT, "at": time.time()}}
        try:                                                    # where the voice sits: used for the octave choice
            hz = track_pitch(None, ref, tmp, "f0")
            v = sorted(hz_to_midi(f) for f in hz if f > 0)
            if len(v) >= 25:
                info["median_midi"] = round(statistics.median(v), 1)
                info["range"] = {"low": round(v[int(len(v) * 0.03)], 1), "high": round(v[int(len(v) * 0.97)], 1)}
                info["voiced_pct"] = round(100.0 * len(v) / max(1, len(hz)), 1)
            for f in ("f0.wav", "f0.json"):
                if os.path.exists(os.path.join(tmp, f)):
                    os.remove(os.path.join(tmp, f))
        except Exception as e:                                  # the pitch tools are optional here
            info["pitch_error"] = str(e)[:200]
        S.write_json(os.path.join(tmp, "voice.json"), info)
        os.rename(tmp, os.path.join(VOICES, slug))
    except Exception:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return {"voice": slug, "name": name, "dur": info["dur"], "median_midi": info.get("median_midi"),
            "warnings": [NO_PITCH] if info.get("pitch_error") else []}


def voice_delete(body):
    d, _ = load_voice(body.get("voice"))
    shutil.rmtree(d)
    return {"ok": True}


def CAPS():
    uv = bool(uv_bin())
    tools = getattr(S, "TOOLS", {}) if S else {}
    notes_ok, voice_ok = os.path.exists(NOTE_MODEL), os.path.exists(VOICE_MODEL)
    sep_ok = os.path.exists(tools.get("separator", "")) if tools else False
    asr_ok = os.path.exists(tools.get("asr", "")) if tools else False
    return {
        "notes": {"installed": notes_ok, "model": "ROSVOT note reader (0.46 GB)", "license": "MIT",
                  "install": "audiocpp_model_manager install rosvot_f32",
                  "limits": "Reads sung notes and word boundaries, not the words. Runs on the sung stretches only, in "
                            "pieces of up to %d s: about 0.7 s per second of singing, 1.2 GB." % CHUNK},
        "pitch_tools": {"installed": uv, "model": "uv + numpy pitch tools", "license": "BSD (numpy), MIT/Apache-2.0 (uv)",
                        "install": "brew install uv",
                        "limits": "Pitch contour, tuning and the per-note pitch shifter. Tuning moves formants with "
                                  "the pitch, so it is meant for moves of a semitone or less."},
        "voice": {"installed": voice_ok, "model": "SoulX-Singer SVC Q8 (1.6 GB)",
                  "license": "Apache-2.0 (bundles Whisper-base, MIT, and RMVPE, MIT)",
                  "install": "audiocpp_model_manager install soulx_singer_svc_q8_0",
                  "limits": "Singing voice conversion at 24 kHz mono: the new voice has nothing above 12 kHz (that "
                            "band is kept from the original vocal) and sits in the centre. About 3.5 s per second of "
                            "singing at 32 steps, 2.4 GB. Whole-octave pitch shifts only keep the song in key."},
        "separator": {"installed": sep_ok, "model": "Mel-Band RoFormer vocal separation", "license": "MIT"},
        "asr": {"installed": asr_ok, "model": "Qwen3-ASR (reads the words back for the clarity check)",
                "license": "Apache-2.0"},
        "features": {"vocal-notes": notes_ok and uv and sep_ok, "vocal-tune": notes_ok and uv and sep_ok,
                     "vocal-clarity": sep_ok and asr_ok, "voice-swap": voice_ok and uv and sep_ok,
                     "voice-add": True},
        "resing": {"available": False,
                   "note": "Re-singing a melody from notes is not offered: that model supports only Mandarin, English "
                           "and Cantonese and needs phoneme-aligned lyrics."},
        "consent": CONSENT,
        "license": "ROSVOT MIT; SoulX-Singer SVC Apache-2.0; outputs may be used commercially. A swapped voice needs "
                   "the consent of the person whose voice it is: songs made with it carry the voice_clone rights flag.",
        "clarity_amounts": sorted(CLARITY.keys()), "tune_scales": ["key", "chromatic"],
    }


JOBS = {"vocal-notes": job_notes, "vocal-tune": job_tune, "vocal-clarity": job_clarity, "voice-swap": job_swap}
GET = {"notes": get_notes, "voices": get_voices}
POST = {"voice-add": voice_add, "voice-delete": voice_delete}
