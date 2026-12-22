"""Kits: real drum one-shots from a sound model, a groove engine that plays them on a measured step grid, ear candy
at section boundaries and texture layers. Contract: docs/LAB.md section 1. How-to + measurements: docs/lab/kits.md.

Server code: Python stdlib + ffmpeg (runs on 3.9). Per-sample work stays in `array` + C-level map(), or in ffmpeg.
The pure helpers (analysis, planning, scoring) need no running studio; only the job runners use `S`.
"""
import array, json, math, operator, os, random, re, shutil, subprocess, sys, threading, time
from itertools import accumulate, repeat

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
import audiolab, emotion  # noqa: E402  (local modules, stdlib + ffmpeg only)

S = None                      # the running songstudio module (set by register)
SR = 48000
OUT = os.path.join(ROOT, "outputs")
SONGS = os.path.join(OUT, "songs")
KITS = os.path.join(OUT, "kits")
MODELS = os.path.join(ROOT, "models")
GENRES = os.path.join(ROOT, "lab", "data", "genres.json")
ATLAS_GENRES = GENRES          # the genre atlas file lab/genre.py reads (tests repoint GENRES at their own file)

ENGINES = {
    "sfx": {"name": "Stable Audio 3 Small SFX", "family": "stable_audio", "package": "stable_audio_3_small_sfx_q8_0",
            "path": os.path.join(MODELS, "Stable-Audio-3-Small-SFX-GGUF", "stable-audio-3-small-sfx-q8_0.gguf"),
            "key": "stable_audio", "used_for": "drum one-shots, ear candy, ambience layers"},
    "music": {"name": "Stable Audio 3 Small Music", "family": "stable_audio", "package": "stable_audio_3_small_music_q8_0",
              "path": os.path.join(MODELS, "Stable-Audio-3-Small-Music-GGUF", "stable-audio-3-small-music-q8_0.gguf"),
              "key": "stable_audio", "used_for": "tonal texture layers (pads, drones)"},
    "magenta": {"name": "Magenta RealTime 2 small", "family": "magenta_realtime_2", "package": "magenta_realtime_2_small_q8_0",
                "path": os.path.join(MODELS, "Magenta-RealTime-2-GGUF", "magenta-rt2-small-q8_0.gguf"),
                "key": "magenta_rt2", "used_for": "texture layers that follow the song's chords (experimental)"},
}
LICENSE = ("Stable Audio 3 Small (SFX, Music): Stability AI Community License: free for commercial use below US$1M "
           "annual revenue, above that a paid licence is needed. Magenta RealTime 2: weights CC BY 4.0 plus the "
           "upstream usage terms. The built-in synth kit is plain code: no model licence.")

# Per piece: prompt for the sound model, expected power-weighted spectral centroid (Hz), slowest acceptable attack
# (ms), length range (s), pan (-1..1), level relative to the kick (dB, on the first 60 ms), room send, timing looseness.
PIECES = {
    "kick": {"prompt": "single acoustic kick drum hit, deep round low thump, soft felt beater",
             "centroid": (40, 260), "attack": 22, "len": (0.10, 0.55), "pan": 0.0, "level": 0.0, "send": 0.04, "loose": 0.35},
    "dagga": {"prompt": "single hit on the bass side of a dhol drum, deep booming open low drum stroke",
              "centroid": (60, 500), "attack": 20, "len": (0.12, 0.80), "pan": 0.2, "level": -4.0, "send": 0.10, "loose": 0.7},
    "tilli": {"prompt": "single stick slap on the treble side of a dhol drum, sharp cracking high drum skin hit",
              "centroid": (300, 5000), "attack": 8, "len": (0.04, 0.45), "pan": -0.25, "level": -7.0, "send": 0.18, "loose": 1.0},
    "clap": {"prompt": "single hand clap, one clap", "centroid": (700, 5000), "attack": 25, "len": (0.04, 0.45),
             "pan": 0.0, "level": -8.0, "send": 0.28, "loose": 0.8, "late": 0.005},
    "snare": {"prompt": "single acoustic snare drum hit, crisp", "centroid": (220, 6000), "attack": 10, "len": (0.07, 0.50),
              "pan": 0.0, "level": -5.0, "send": 0.20, "loose": 0.6, "late": 0.004},
    "hat": {"prompt": "single closed hi-hat cymbal hit, short tight tick", "centroid": (3500, 15000), "attack": 6,
            "len": (0.015, 0.25), "pan": 0.35, "level": -14.0, "send": 0.10, "loose": 0.8},
    "shaker": {"prompt": "single short shake of a seed shaker, one stroke", "centroid": (2500, 13000), "attack": 40,
               "len": (0.03, 0.30), "pan": 0.45, "level": -13.0, "send": 0.12, "loose": 1.0},
    "conga_lo": {"prompt": "single open tone hit on a low conga drum, warm resonant hand drum",
                 "centroid": (100, 800), "attack": 12, "len": (0.08, 0.70), "pan": -0.4, "level": -9.0, "send": 0.20, "loose": 1.2},
    "conga_hi": {"prompt": "single slap hit on a high conga drum, bright hand drum",
                 "centroid": (180, 2500), "attack": 10, "len": (0.06, 0.50), "pan": -0.4, "level": -10.0, "send": 0.20, "loose": 1.2},
    "rim": {"prompt": "single side stick click on a snare drum rim, woody", "centroid": (400, 6000), "attack": 6,
            "len": (0.015, 0.30), "pan": 0.15, "level": -10.0, "send": 0.20, "loose": 0.8},
}
# Optional pitched piece: one bass-guitar note. The groove engine re-pitches it to the song's chord roots; a kit
# without it (and the synth kit) gets the computed bass. Generated without the kit's style words.
PIECES["bass"] = {"prompt": "single plucked electric bass guitar note, low E string, sustained, clean direct recording",
                  "centroid": (40, 500), "attack": 30, "len": (0.35, 1.6), "pan": 0.0, "level": 0.0, "send": 0.0, "loose": 0.4,
                  "pitched": True, "plain": True, "seconds": 2.5}
DEFAULT_PIECES = ["kick", "dagga", "tilli", "clap", "snare", "hat", "shaker", "conga_lo", "conga_hi", "rim"]
PROMPT_TAIL = "one shot, isolated single hit, dry studio recording, silence after"
SYNTH = "synth"
SYNTH_VERSION = 3
SYNTH_LOCK = threading.Lock()
STEMS = ("vocals", "drums", "bass", "guitar", "piano", "other")
TAKE_SECONDS = 2.0


def register(S_):
    global S
    S = S_


def _db(v):
    return 20 * math.log10(v) if v > 1e-9 else -180.0


def _read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def _write_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def _zeros(n):
    return array.array("f", bytes(4 * max(0, n)))


# --------------------------------------------------------------------------------------- audio I/O

def read_f32(path, ch=1, sr=SR, af=None, ss=None, t=None):
    """decode (part of) a file to float32 samples (interleaved when ch=2)"""
    args = [audiolab.FFMPEG, "-v", "error"]
    if ss is not None:
        args += ["-ss", "%.4f" % ss]
    if t is not None:
        args += ["-t", "%.4f" % t]
    args += ["-i", path]
    if af:
        args += ["-af", af]
    r = subprocess.run(args + ["-ac", str(ch), "-ar", str(sr), "-f", "f32le", "-"], capture_output=True, timeout=600)
    if r.returncode != 0:
        raise RuntimeError("could not decode %s: %s" % (os.path.basename(path), r.stderr.decode(errors="replace")[-300:]))
    a = array.array("f")
    a.frombytes(r.stdout[:len(r.stdout) // 4 * 4])
    return a


def write_wav(path, x, ch=1, sr=SR, af=None, codec="pcm_s24le"):
    args = [audiolab.FFMPEG, "-v", "error", "-y", "-f", "f32le", "-ar", str(sr), "-ac", str(ch), "-i", "-"]
    if af:
        args += ["-af", af]
    r = subprocess.run(args + ["-c:a", codec, path], input=x.tobytes(), capture_output=True, timeout=600)
    if r.returncode != 0 or not os.path.exists(path):
        raise RuntimeError("could not write %s: %s" % (os.path.basename(path), r.stderr.decode(errors="replace")[-300:]))
    return path


def write_pcm24(path, x, ch=1, sr=SR):
    """short clips (one-shots): 24-bit WAV written directly, without starting ffmpeg"""
    import wave
    data = b"".join([int(max(-1.0, min(1.0, v)) * 8388607).to_bytes(3, "little", signed=True) for v in x])
    w = wave.open(path, "wb")
    try:
        w.setnchannels(ch)
        w.setsampwidth(3)
        w.setframerate(sr)
        w.writeframes(data)
    finally:
        w.close()
    return path


def read_clip(path):
    """mono 48 kHz samples of a kit file: our own 24-bit files are read directly, anything else through ffmpeg"""
    import wave
    try:
        w = wave.open(path, "rb")
        try:
            ok = (w.getnchannels(), w.getsampwidth(), w.getframerate()) == (1, 3, SR)
            raw = w.readframes(w.getnframes()) if ok else b""
        finally:
            w.close()
    except Exception:
        ok = False
    if not ok:
        return read_f32(path)
    fb = int.from_bytes
    return array.array("f", [fb(raw[i:i + 3], "little", signed=True) / 8388607.0 for i in range(0, len(raw) - 2, 3)])


def _ff(args, what, timeout=900):
    r = audiolab._run(["-y"] + args, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError("%s failed: %s" % (what, r.stderr[-700:]))
    return r


# ------------------------------------------------------------------------------- one-shot analysis

def envelope(x, hop=48):
    """peak level per hop (1 ms at 48 kHz)"""
    return [max(max(x[i:i + hop]), -min(x[i:i + hop])) for i in range(0, len(x) - hop + 1, hop)]


def running_max(e, w):
    """causal running maximum over w frames: bridges the ripple of low notes without moving the attack"""
    return [max(e[max(0, i - w + 1):i + 1]) for i in range(len(e))]


def find_onsets(e, floor_db=-30.0, rise_db=8.0, gap=60, win=14, look=40):
    """Onset frames in a peak envelope: the level is above floor_db (re the loudest frame) and rise_db above the
    quietest point of the preceding `look` frames; `gap` frames must pass before the next one. Returns (onsets, smooth)."""
    s = running_max(e, win)
    g = max(s) if s else 0.0
    if g <= 0:
        return [], s
    thr, k = g * 10 ** (floor_db / 20.0), 10 ** (rise_db / 20.0)
    ons = []
    for i, v in enumerate(s):
        if v < thr or (ons and i - ons[-1] < gap):
            continue
        lo = min(s[max(0, i - look):max(1, i - 3)]) if i > 3 else 0.0
        if v >= lo * k:
            ons.append(i)
    return ons, s


_TW = {}


def power_spectrum(x, n=8192):
    """|X|^2 for bins 0..n/2 of the first n samples (zero-padded). Pure-Python radix-2 FFT: ~40 ms for n=8192."""
    if n not in _TW:
        _TW[n] = ([math.cos(2 * math.pi * k / n) for k in range(n // 2)],
                  [math.sin(2 * math.pi * k / n) for k in range(n // 2)])
    cs, sn = _TW[n]
    m = min(len(x), n)
    re_ = list(x[:m]) + [0.0] * (n - m)
    if len(x) > n:                      # the sound runs past the window: fade the cut
        f = n // 16
        for i in range(f):
            re_[n - 1 - i] *= i / float(f)
    im = [0.0] * n
    j = 0
    for i in range(1, n):
        bit = n >> 1
        while j & bit:
            j ^= bit
            bit >>= 1
        j |= bit
        if i < j:
            re_[i], re_[j] = re_[j], re_[i]
    size = 2
    while size <= n:
        half, step = size >> 1, n // size
        for k in range(half):
            wr, wi = cs[k * step], -sn[k * step]
            for i in range(k, n, size):
                q = i + half
                tr = re_[q] * wr - im[q] * wi
                ti = re_[q] * wi + im[q] * wr
                re_[q], im[q] = re_[i] - tr, im[i] - ti
                re_[i] += tr
                im[i] += ti
        size <<= 1
    return [re_[k] * re_[k] + im[k] * im[k] for k in range(n // 2)]


def spectral_centroid(x, sr=SR, n=8192, lo=20.0, hi=20000.0):
    """power-weighted spectral centroid (Hz) of the start of a sound"""
    p = power_spectrum(x, n)
    df = sr / float(n)
    a, b = max(1, int(lo / df)), min(len(p), int(hi / df))
    tot = sum(p[a:b])
    if tot <= 0:
        return 0.0
    return sum(k * p[k] for k in range(a, b)) * df / tot


def slice_hits(x, sr=SR, max_hits=6):
    """Cut every hit out of a generated take. Each result is {samples, onsets_in_take, sep_db, pre_db, rel_db,
    attack_ms, dur (to -40 dB), centroid_hz, peak_db}: `sep_db` says how far the hit had died away before the next
    sound (or the end of the take) and `pre_db` how quiet it was just before, so a hit is only used as a one-shot
    when it stands alone."""
    hop = max(1, sr // 1000)
    e = envelope(x, hop)
    if not e or max(e) <= 0:
        return []
    ons, s = find_onsets(e)
    out = []
    for k, on in enumerate(ons[:max_hits]):
        nxt = ons[k + 1] if k + 1 < len(ons) else None
        lim = nxt if nxt is not None else len(e)
        head = e[on:min(lim, on + 80)]
        rel = max(range(len(head)), key=head.__getitem__)
        peak, pk = head[rel], on + rel
        a = on
        while a > 0 and on - a < 25 and e[a - 1] > 0.03 * peak:
            a -= 1
        b = lim - 2 if nxt is not None else lim
        t40 = None
        for j in range(pk + 1, b):
            if t40 is None and s[j] < peak * 0.01:
                t40 = j
            if s[j] < peak * 0.005:             # -46 dB: the hit is over
                b = j
                break
        if nxt is not None:
            gapv = s[max(pk + 1, nxt - 12):max(pk + 2, nxt - 1)]
            floor = min(gapv) if gapv else peak
        else:
            floor = s[-1] if b >= len(e) else s[b]
        pre = e[max(0, a - 30):a]
        seg = x[max(0, a * hop - hop // 2):b * hop]
        if len(seg) < sr // 200:
            continue
        top = max(max(seg), -min(seg)) or 1e-9
        i10 = next((i for i, v in enumerate(seg) if abs(v) >= 0.1 * top), 0)
        i90 = next((i for i, v in enumerate(seg) if abs(v) >= 0.9 * top), i10)
        out.append({"samples": seg, "onsets_in_take": len(ons), "index": k,
                    "sep_db": round(min(60.0, _db(peak) - _db(floor)), 1),
                    "pre_db": round(min(60.0, _db(peak) - _db(max(pre))), 1) if pre and max(pre) > 0 else None,
                    "attack_ms": round((i90 - i10) * 1000.0 / sr, 2),
                    "dur": round(((t40 or b) - a) * hop / float(sr), 3),
                    "centroid_hz": round(spectral_centroid(seg, sr), 1), "peak_db": round(_db(top), 1)})
    loudest = max([h["peak_db"] for h in out] or [0.0])
    for h in out:
        h["rel_db"] = round(h["peak_db"] - loudest, 1)          # level against the loudest hit of the same take
    return out


def piece_spec(name):
    return PIECES.get(name) or {"prompt": "single %s hit" % name.replace("_", " "), "centroid": (40, 16000), "attack": 40,
                                "len": (0.03, 1.5), "pan": 0.0, "level": -8.0, "send": 0.15, "loose": 1.0}


def rate_hit(f, spec):
    """Quality 0-1 from simple features (centroid in the expected band, attack time, length, how alone the hit
    stands) plus a reject reason for takes that are not usable one-shots."""
    lo, hi = spec["centroid"]
    c = f["centroid_hz"] or 1.0
    octs = 0.0 if lo <= c <= hi else abs(math.log((c / lo) if c < lo else (c / hi), 2))
    sc_c = max(0.0, 1 - octs / 1.5)
    at = spec["attack"]
    sc_a = 1.0 if f["attack_ms"] <= at else max(0.0, 1 - (f["attack_ms"] - at) / (3.0 * at))
    dmin, dmax = spec["len"]
    d = f["dur"]
    sc_l = 1.0 if dmin <= d <= dmax else (d / dmin if d < dmin else max(0.3, 1 - (d - dmax) / (3.0 * dmax)))
    sc_s = min(1.0, max(0.0, (f["sep_db"] - 12) / 24.0))
    if f.get("pre_db") is not None:
        sc_s *= min(1.0, max(0.3, f["pre_db"] / 25.0))
    score = 0.4 * sc_c + 0.25 * sc_a + 0.2 * sc_l + 0.15 * sc_s
    reject = None
    if f["peak_db"] < -40:
        reject = "silent"
    elif f.get("rel_db", 0.0) < -14:
        reject = "echo or ghost of a louder hit"
    elif f.get("pre_db") is not None and f["pre_db"] < 6:
        reject = "starts inside another sound"
    elif f["sep_db"] < 12:
        reject = "runs into the next sound"
    elif sc_c <= 0:
        reject = "wrong sound (centroid %d Hz, expected %d-%d)" % (c, lo, hi)
    elif d < 0.5 * dmin:
        reject = "too short"
    elif sc_a <= 0:
        reject = "no clear attack"
    return round(score, 3), reject, {"centroid": round(sc_c, 2), "attack": round(sc_a, 2), "length": round(sc_l, 2),
                                     "alone": round(sc_s, 2)}


def finish_hit(seg, sr=SR, max_len=None, peak=0.891):
    """trim to max_len, remove DC, 0.3 ms fade-in, cosine fade-out over the last fifth, peak-normalise to -1 dBFS"""
    y = array.array("f", seg[:int(max_len * sr)] if max_len else seg)
    n = len(y)
    if not n:
        return y
    m = sum(y) / n
    if abs(m) > 1e-3:
        y = array.array("f", map(operator.sub, y, repeat(m)))
    fi = max(2, int(0.0003 * sr))
    for i in range(min(fi, n)):
        y[i] *= i / float(fi)
    fo = min(n, max(int(0.005 * sr), n // 5))
    for i in range(fo):
        y[n - 1 - i] *= 0.5 * (1 - math.cos(math.pi * i / fo))
    top = max(max(y), -min(y)) or 1.0
    return array.array("f", map(operator.mul, y, repeat(peak / top)))


def loudness60(x, sr=SR):
    """RMS (dB) of the first 60 ms: the 'punch' level used to balance pieces against the kick"""
    seg = x[:max(1, int(0.06 * sr))]
    return _db(math.sqrt(sum(map(operator.mul, seg, seg)) / len(seg)))


def pitch_of(x, sr=SR, lo=35.0, hi=350.0):
    """(f0 in Hz, clarity 0-1, steady?) of a held note: normalised autocorrelation on an 8 kHz copy, measured in two
    windows after the attack. `steady` is False when the two windows disagree by more than 3 % (a slide or a riff)."""
    k = max(1, sr // 8000)
    y = [sum(x[i:i + k]) / k for i in range(0, len(x) - k + 1, k)]
    fs = sr / float(k)
    lmin, lmax = int(fs / hi), int(fs / lo)
    first = int(0.05 * fs)
    win = min(int(0.25 * fs), (len(y) - first - lmax - 1) // 2)
    if win < 2 * lmax:
        return 0.0, 0.0, False
    found = []
    for a in (first, first + win):
        seg = y[a:a + win]
        e0 = sum(map(operator.mul, seg, seg))
        r = []
        for lag in range(lmin, lmax + 1):
            sh = y[a + lag:a + lag + win]
            den = math.sqrt(e0 * sum(map(operator.mul, sh, sh)))
            r.append(sum(map(operator.mul, seg, sh)) / den if den > 0 else 0.0)
        top = max(r)
        if top <= 0:
            return 0.0, 0.0, False
        # the first clear peak, not the highest: a later multiple of the period scores just as well
        i = next((j for j in range(1, len(r) - 1) if r[j] >= 0.9 * top and r[j - 1] <= r[j] >= r[j + 1]), r.index(top))
        d = 0.0
        if 0 < i < len(r) - 1:
            curve = r[i - 1] - 2 * r[i] + r[i + 1]
            d = 0.5 * (r[i - 1] - r[i + 1]) / curve if curve else 0.0
        found.append((fs / (lmin + i + d), top))
    f0 = (found[0][0] + found[1][0]) / 2
    return round(f0, 2), round(min(found[0][1], found[1][1]), 3), abs(found[0][0] - found[1][0]) / f0 <= 0.03


def repitch(x, ratio):
    """resample by `ratio` (2 = an octave up, half as long): linear interpolation, enough for a bass note"""
    n = int((len(x) - 1) / ratio)
    out = _zeros(n)
    for i in range(n):
        p = i * ratio
        j = int(p)
        out[i] = x[j] + (x[j + 1] - x[j]) * (p - j)
    return out


# --------------------------------------------------------------------------------- built-in synth kit

def _modes(rng, dur, partials, noise=0.0, noise_tau=0.01, bend=0.0, bend_tau=0.02, lp_coef=0.3, hp=False):
    """modal drum: decaying partials (freq, amp, tau) with a pitch drop and a filtered noise skin"""
    n = int(dur * SR)
    out = _zeros(n)
    sin, rnd = math.sin, rng.random
    phs = [rnd() * 6.28 for _ in partials]
    ws = [2 * math.pi * f / SR for f, _, _ in partials]
    amps = [a for _, a, _ in partials]
    dks = [math.exp(-1.0 / (tau * SR)) for _, _, tau in partials]      # per-sample decay factors (no exp in the loop)
    eb, db, en, dn = bend, math.exp(-1.0 / (bend_tau * SR)), noise, math.exp(-1.0 / (noise_tau * SR))
    lp, fade = 0.0, int(0.0008 * SR)
    for i in range(n):
        b = 1 + eb
        eb *= db
        s = 0.0
        for k in range(len(ws)):
            phs[k] += ws[k] * b
            s += amps[k] * sin(phs[k])
            amps[k] *= dks[k]
        if noise:
            nz = rnd() * 2 - 1
            lp += lp_coef * (nz - lp)
            s += en * ((nz - lp) if hp else lp)
            en *= dn
        out[i] = s * i / fade if i < fade else s
    return out


def _noise_hit(rng, dur, c1, c2, env):
    """band-passed noise (two one-pole lowpasses subtracted) shaped by env(t)"""
    n = int(dur * SR)
    out = _zeros(n)
    lp = lp2 = 0.0
    for i in range(n):
        lp += c1 * ((rng.random() * 2 - 1) - lp)
        lp2 += c2 * (lp - lp2)
        out[i] = (lp - lp2) * env(i / float(SR))
    return out


def synth_piece(name, rng):
    """the built-in kit: every sound is computed (no samples, no model)"""
    j = lambda v, p=0.03: v * (1 + rng.uniform(-p, p))      # noqa: E731  small per-variant detune
    if name == "kick":
        return _modes(rng, 0.32, [(j(56), 1.0, 0.11), (j(92), 0.35, 0.05), (150, 0.12, 0.02)], noise=0.25,
                      noise_tau=0.006, bend=0.9, bend_tau=0.018, lp_coef=0.25)
    if name == "dagga":
        return _modes(rng, 0.30, [(j(105), 1.0, 0.12), (j(168), 0.45, 0.07), (241, 0.2, 0.04)], noise=0.3,
                      noise_tau=0.012, bend=0.35, bend_tau=0.03, lp_coef=0.2)
    if name == "tilli":
        return _modes(rng, 0.14, [(j(410), 0.6, 0.05), (j(655), 0.4, 0.035), (980, 0.25, 0.02)], noise=0.9,
                      noise_tau=0.018, bend=0.08, bend_tau=0.01, lp_coef=0.55)
    if name in ("conga_lo", "conga_hi"):
        f = j(330 if name == "conga_hi" else 215)
        return _modes(rng, 0.22, [(f, 1.0, 0.09), (f * 1.52, 0.35, 0.05), (f * 2.3, 0.15, 0.03)], noise=0.35,
                      noise_tau=0.006, bend=0.12, bend_tau=0.012, lp_coef=0.45)
    if name == "snare":
        return _modes(rng, 0.22, [(j(190), 0.7, 0.05), (j(335), 0.35, 0.03)], noise=1.0, noise_tau=0.055,
                      bend=0.15, bend_tau=0.01, lp_coef=0.75)
    if name == "rim":
        return _modes(rng, 0.07, [(j(820), 0.8, 0.012), (j(1710), 0.5, 0.009), (2450, 0.3, 0.006)], noise=0.5,
                      noise_tau=0.003, lp_coef=0.8)
    if name == "hat":
        return _modes(rng, 0.07, [], noise=1.0, noise_tau=j(0.016, 0.2), lp_coef=0.35, hp=True)
    if name == "clap":
        taps = (0.0, j(0.009, 0.2), j(0.019, 0.2), j(0.027, 0.2))
        return _noise_hit(rng, 0.22, 0.5, 0.12, lambda t: 0.6 * sum(math.exp(-(t - d) / 0.005) for d in taps if t >= d)
                          + math.exp(-t / 0.05))
    if name == "shaker":
        att = rng.uniform(0.008, 0.016)
        n = int(0.09 * SR)
        out = _zeros(n)
        lp = lp2 = 0.0
        for i in range(n):
            t = i / float(SR)
            nz = (rng.random() * 2 - 1) * (1.0 if rng.random() < 0.35 else 0.25)      # grains
            lp += 0.55 * (nz - lp)
            lp2 += 0.18 * (lp - lp2)
            out[i] = (lp - lp2) * min(1.0, t / att) * math.exp(-max(0.0, t - att) / 0.03)
        return out
    raise ValueError("the synth kit has no piece called %s" % name)


def ensure_synth_kit():
    """render the built-in kit into outputs/kits/synth (three variants per piece) the first time it is needed"""
    with SYNTH_LOCK:
        return _ensure_synth_kit()


def _ensure_synth_kit():
    d = os.path.join(KITS, SYNTH)
    k = _read_json(os.path.join(d, "kit.json"))
    if k and k.get("version") == SYNTH_VERSION and all(os.path.exists(os.path.join(d, f)) for p in k["pieces"] for f in p["variants"]):
        return k
    os.makedirs(d, exist_ok=True)
    rng = random.Random(1)
    pieces = []
    for name in DEFAULT_PIECES:
        files, feats = [], None
        for v in range(3):
            y = finish_hit(synth_piece(name, rng))
            fn = name + (".wav" if v == 0 else "-%d.wav" % (v + 1))
            write_pcm24(os.path.join(d, fn), y)
            files.append(fn)
            if v == 0:
                feats = (slice_hits(y) or [{}])[0]
        pieces.append({"name": name, "file": files[0], "variants": files, "dur": feats.get("dur"), "peak_db": -1.0,
                       "centroid_hz": feats.get("centroid_hz"), "attack_ms": feats.get("attack_ms")})
    k = {"slug": SYNTH, "name": "Synth (built in)", "style": "computed drums: no samples, no model", "source": "synth",
         "created": time.time(), "version": SYNTH_VERSION, "pieces": pieces}
    _write_json(os.path.join(d, "kit.json"), k)
    return k


# ------------------------------------------------------------------------------------- kit storage

def slugify(name):
    return re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")[:40]


def load_kit(slug):
    slug = (slug or SYNTH).strip()
    if slug == SYNTH:
        return ensure_synth_kit()
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", slug):
        raise ValueError("unknown kit: %s" % slug)
    k = _read_json(os.path.join(KITS, slug, "kit.json"))
    if not k:
        raise ValueError("unknown kit: %s" % slug)
    return k


def kit_samples(kit):
    """{piece: [mono 48 kHz sample, ...]} (round-robin variants)"""
    d = os.path.join(KITS, kit["slug"])
    out = {}
    for p in kit.get("pieces", []):
        vs = [read_clip(os.path.join(d, f)) for f in (p.get("variants") or [p["file"]]) if os.path.exists(os.path.join(d, f))]
        if vs:
            out[p["name"]] = vs
    return out


def public_kit(k):
    base = "/files/x/kits/%s/" % k["slug"]
    return {"slug": k["slug"], "name": k.get("name") or k["slug"], "style": k.get("style") or "",
            "source": k.get("source") or "generated", "created": k.get("created"), "seed": k.get("seed"),
            "missing": k.get("missing") or [],
            "pieces": [{"name": p["name"], "url": base + p["file"], "dur": p.get("dur"), "peak_db": p.get("peak_db"),
                        "centroid_hz": p.get("centroid_hz"), "attack_ms": p.get("attack_ms"), "score": p.get("score"),
                        "variants": [base + f for f in p.get("variants") or [p["file"]]]} for p in k.get("pieces", [])]}


def get_kits(params=None):
    kits = [public_kit(ensure_synth_kit())]
    for slug in sorted(os.listdir(KITS)) if os.path.isdir(KITS) else []:
        if slug == SYNTH or slug.startswith("."):
            continue
        k = _read_json(os.path.join(KITS, slug, "kit.json"))
        if k and k.get("pieces"):
            kits.append(public_kit(k))
    kits[1:] = sorted(kits[1:], key=lambda k: -(k.get("created") or 0))
    return {"kits": kits}


def post_kit_delete(body):
    slug = (body.get("kit") or "").strip()
    if slug == SYNTH:
        raise ValueError("the built-in synth kit cannot be deleted")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", slug) or not os.path.exists(os.path.join(KITS, slug, "kit.json")):
        raise ValueError("unknown kit: %s" % slug)
    shutil.rmtree(os.path.join(KITS, slug))
    return {"ok": True}


# --------------------------------------------------------------------------------------- templates

GRID_KEYS = ("kick", "snare/clap", "hats/shaker", "bass")
SWING_WORDS = (("shuffle", 0.667), ("triplet", 0.667), ("heavy", 0.64), ("swing", 0.58), ("straight", 0.5))
_JSON_CACHE = {}


def _cached_json(path):
    try:
        mt = os.path.getmtime(path)
    except OSError:
        return None
    c = _JSON_CACHE.get(path)
    if not c or c[0] != mt:
        c = _JSON_CACHE[path] = (mt, _read_json(path))
    return c[1]


def template_from_analysis(a, tid, name=None):
    """a groove template from an analysis.json (tools/analyze_track.py): measured step grids + swing + balance"""
    g = (a or {}).get("groove") or {}
    grids = {k: g[k]["grid"] for k in GRID_KEYS if isinstance(g.get(k), dict) and g[k].get("grid")}
    if not grids.get("kick"):
        return None
    return {"id": tid, "name": name or a.get("title") or tid, "kind": "song", "bpm": g.get("bpm") or a.get("score_tempo"),
            "swing": g.get("offbeat_position") or 0.5, "meter": g.get("meter") or a.get("meter"),
            "steps": len(grids["kick"]), "grids": grids, "stem_levels": a.get("stem_levels") or {},
            "thresholds": {"kick": 0.6, "snare/clap": 0.3, "hats/shaker": 0.3, "bass": 0.45, "perc": 0.3}}


def _swing_of(feel):
    """off-beat position (0.5 straight .. 0.667 triplet) from a genre entry's `feel` (number, text or dict)"""
    if isinstance(feel, (int, float)):
        return float(feel) if 0.45 <= feel <= 0.8 else 0.5
    if isinstance(feel, dict):
        for k, v in feel.items():
            if isinstance(v, (int, float)) and 0.45 <= v <= 0.8 and ("off" in k.lower() or "swing" in k.lower() or "pos" in k.lower()):
                return float(v)
        feel = " ".join(str(v) for v in feel.values())
    text = str(feel or "").lower()
    m = re.search(r"\b0\.(5\d*|6\d*|7\d*)\b", text)
    if m:
        return float("0." + m.group(1))
    for w, v in SWING_WORDS:
        if w in text:
            return v
    return 0.5


def _genre_grid(gr):
    names = {"kick": "kick", "snare": "snare/clap", "clap": "snare/clap", "snare/clap": "snare/clap", "hat": "hats/shaker",
             "hats": "hats/shaker", "hats/shaker": "hats/shaker", "shaker": "hats/shaker", "perc": "perc", "bass": "bass"}
    out = {}
    for k, v in (gr or {}).items():
        if k in names and isinstance(v, list) and 4 <= len(v) <= 32 and all(isinstance(x, (int, float)) for x in v):
            out.setdefault(names[k], [max(0.0, min(1.0, float(x))) for x in v])
    return out if out.get("kick") else None


def genre_templates(path=None):
    """groove templates from the genre atlas: every pattern and variant from lab/genre.py's `kit_templates()` (with
    `steps_per_beat`); falls back to reading lab/data/genres.json directly (tolerant of its shape); [] when absent"""
    if path is None and GENRES == ATLAS_GENRES:
        try:
            from lab import genre as _genre
            loose = {k: 0.15 for k in ("kick", "snare/clap", "hats/shaker", "bass", "perc")}
            return [dict(t, thresholds=dict(loose)) for t in _genre.kit_templates() if (t.get("grids") or {}).get("kick")]
        except Exception:
            pass
    data = _cached_json(path or GENRES)
    if isinstance(data, dict):
        data = data.get("genres", data)
        if isinstance(data, dict):
            data = [dict(v, slug=v.get("slug") or k) for k, v in data.items() if isinstance(v, dict)]
    out = []
    for g in data if isinstance(data, list) else []:
        try:
            slug, gr = g.get("slug"), g.get("grids")
            if not slug or not isinstance(gr, (dict, list)):
                continue
            sets = []
            flat = _genre_grid(gr) if isinstance(gr, dict) else None
            if flat:
                sets.append((None, flat))
            items = gr.items() if isinstance(gr, dict) else [(v.get("name") or str(i + 1), v.get("grids") or v) for i, v in enumerate(gr) if isinstance(v, dict)]
            for vn, vg in items:
                if isinstance(vg, dict) and _genre_grid(vg):
                    sets.append((str(vn), _genre_grid(vg)))
            tempo = g.get("tempo")
            bpm = tempo[2] if isinstance(tempo, list) and len(tempo) > 2 else (sum(tempo[:2]) / 2.0 if isinstance(tempo, list) and len(tempo) == 2 else tempo)
            for i, (vn, grids) in enumerate(sets):
                tid = "genre:%s" % slug + ("" if i == 0 else ":" + slugify(vn))
                out.append({"id": tid, "name": (g.get("name") or slug) + ("" if not vn or i == 0 and len(sets) == 1 else " · " + vn),
                            "kind": "genre", "bpm": bpm if isinstance(bpm, (int, float)) else None, "swing": _swing_of(g.get("feel")),
                            "meter": g.get("meter") if isinstance(g.get("meter"), str) else None, "steps": len(grids["kick"]),
                            "grids": grids, "stem_levels": {},
                            "thresholds": {"kick": 0.15, "snare/clap": 0.15, "hats/shaker": 0.15, "bass": 0.15, "perc": 0.15}})
        except Exception:
            continue
    return out


def _song_title(sid):
    return ((_read_json(os.path.join(SONGS, sid, "meta.json"), {}) or {}).get("title")) or sid


def song_templates():
    out = []
    for sid in sorted(os.listdir(SONGS)) if os.path.isdir(SONGS) else []:
        a = _cached_json(os.path.join(SONGS, sid, "analysis.json"))
        t = template_from_analysis(a, "song:" + sid, _song_title(sid)) if a else None
        if t:
            out.append(t)
    return out


def load_template(tid):
    """template by id: `song:<id>` (or a bare song id), `genre:<slug>[:variant]`, `analysis:<folder>` under
    outputs/analysis, or a path to an analysis.json"""
    tid = str(tid or "").strip()
    if not tid:
        raise ValueError("choose a groove template")
    if tid.startswith("genre:"):
        for t in genre_templates():
            if t["id"] == tid:
                return t
        raise ValueError("unknown genre template: %s" % tid)
    if tid.startswith("analysis:"):
        path, name = os.path.join(OUT, "analysis", os.path.basename(tid[9:]), "analysis.json"), None
    elif tid.endswith(".json") and os.path.exists(tid):
        path, name = tid, None
    else:
        sid = os.path.basename(tid[5:] if tid.startswith("song:") else tid)
        path, name = os.path.join(SONGS, sid, "analysis.json"), _song_title(sid)
        tid = "song:" + sid
    t = template_from_analysis(_cached_json(path), tid, name)
    if not t:
        raise ValueError("no groove analysis for template %s (analyse that song first)" % tid)
    t["analysis"] = path
    return t


def get_templates(params=None):
    keys = ("id", "name", "kind", "bpm", "swing", "meter", "steps", "steps_per_beat", "grids")
    return {"templates": [{k: t.get(k) for k in keys} for t in song_templates() + genre_templates()]}


# ------------------------------------------------------------------------------------ groove score

def _cos(a, b):
    if not a or not b:
        return 0.0
    na = math.sqrt(sum(x * x for x in a)) or 1
    nb = math.sqrt(sum(x * x for x in b)) or 1
    return sum(x * y for x, y in zip(a, b)) / na / nb


def _best_cos(a, b, spb=4):
    """grids may be phase-shifted by whole beats: take the best rotation by one beat (`spb` steps)"""
    return max(_cos(a, b[k:] + b[:k]) for k in range(0, len(b), max(1, int(spb)))) if a and b else 0.0


def tag_score(res, labels):
    vals = []
    for t in res.get("tags", []):
        d = {x["label"]: x["score"] for x in t["tags"]}
        vals.append(sum(d.get(l, 0) for l in labels))
    return sum(vals) / len(vals) if vals else 0.0


GROOVE_TAGS = ["Afrobeat", "Reggae", "Hip hop music", "Music of Africa", "Rhythm and blues", "Dancehall"]
MATCH_W = {"tempo": 1, "swing": 1.5, "kick": 1.5, "bass": 2, "hats/shaker": 1, "snare/clap": 0.5, "tags": 1.5, "tone": 1,
           "balance": 1}


def match_pattern(g, h, fallback_bpm=0, spb=4):
    """rhythm parts of the score: tempo, swing and the four step grids (g = reference groove, h = candidate groove)"""
    out = {}
    rb, cb = g.get("bpm") or 0, h.get("bpm") or fallback_bpm or 0
    ratio = min(abs(math.log(cb / rb)), abs(math.log(cb * 2 / rb)), abs(math.log(cb / 2 / rb))) if cb and rb else 1
    out["tempo"] = max(0.0, 1 - ratio / 0.12)
    out["swing"] = max(0.0, 1 - abs((h.get("offbeat_position") or 0.5) - (g.get("offbeat_position") or 0.5)) / 0.12)
    for k in ("kick", "bass", "hats/shaker", "snare/clap"):
        out[k] = _best_cos((g.get(k) or {}).get("grid"), (h.get(k) or {}).get("grid"), spb)
    return out


def match(ref, cand):
    """How close a song's groove is to a reference (0-100) from two analysis.json dicts (the tools/groove_match.py
    score: tempo, swing, step grids, groove tags, tone balance, drum/bass level against the vocal)."""
    out = match_pattern(ref["groove"], cand["groove"], cand.get("score_tempo"))
    rt, ct = tag_score(ref, GROOVE_TAGS), tag_score(cand, GROOVE_TAGS)
    out["tags"] = min(1.0, ct / rt) if rt else 0.0
    rbnd, cbnd = ref["meters"]["bands"], cand["meters"]["bands"]
    rr = [x - rbnd[3] for x in rbnd]
    cc = [x - cbnd[3] for x in cbnd]
    out["tone"] = max(0.0, 1 - sum(abs(a - b) for a, b in zip(rr, cc)) / len(rr) / 8)

    def rel(r):
        s = r.get("stem_levels", {})
        v = s.get("vocals") or -30
        return [(s.get("drums") or -60) - v, (s.get("bass") or -60) - v]
    out["balance"] = max(0.0, 1 - sum(abs(a - b) for a, b in zip(rel(ref), rel(cand))) / 2 / 10)
    out["score"] = round(100 * sum(out[k] * MATCH_W[k] for k in MATCH_W) / sum(MATCH_W.values()), 1)
    return {k: (round(v, 2) if isinstance(v, float) else v) for k, v in out.items()}


def pattern_score(tpl, measured):
    """score of a rendered beat against its template: the rhythm parts only (no tags, tone or balance)"""
    g = {"bpm": measured.get("bpm"), "offbeat_position": tpl.get("swing")}     # tempo is the song's own: not scored
    for k in GRID_KEYS:
        if tpl["grids"].get(k):
            g[k] = {"grid": tpl["grids"][k]}
    out = match_pattern(g, measured, spb=steps_per_beat(tpl))
    keys = [k for k in ("swing", "kick", "bass", "hats/shaker", "snare/clap") if k == "swing" or tpl["grids"].get(k)]
    out = {k: round(out[k], 2) for k in keys}
    out["score"] = round(100 * sum(out[k] * MATCH_W[k] for k in keys) / sum(MATCH_W[k] for k in keys), 1)
    out["basis"] = "rendered drums and bass before the mix; rhythm only. Analyse the new version for the full score."
    return out


def _flux100(path, af):
    """onset strength at 100 frames/s (rise of the 10 ms RMS), the measure tools/analyze_track.py uses"""
    x = read_f32(path, sr=4000, af=af)
    e = [math.sqrt(sum(map(operator.mul, x[i:i + 40], x[i:i + 40])) / 40.0) for i in range(0, len(x) - 40, 40)]
    return [0.0] + [max(0.0, e[i] - e[i - 1]) for i in range(1, len(e))]


def _peaks(o, w=40):
    out = [0.0] * len(o)
    for i in range(1, len(o) - 1):
        if o[i] > o[i - 1] and o[i] >= o[i + 1]:
            loc = o[max(0, i - w):i + w]
            mu = sum(loc) / len(loc)
            if o[i] > mu + math.sqrt(sum((v - mu) ** 2 for v in loc) / len(loc)):
                out[i] = o[i]
    return out


def measure_pattern(drums, bass, beat, offset, steps=16, spb=None):
    """Step grids and swing of a rendered beat. Same bands and peak picking as the song analysis (kick < 120 Hz,
    snare/clap 1.2-5 kHz, hats > 7 kHz of the drums; bass < 300 Hz), but folded on the known beat grid
    (beats at k * beat - offset) instead of an estimated tempo, so short clips measure correctly too."""
    spb = int(spb or (3 if steps in (6, 12) else 4))
    sub = beat * 100.0 / spb                                       # frames per step
    out = {"bpm": round(60.0 / beat, 2), "grid_steps": steps}
    bands = [("kick", drums, "lowpass=f=120,lowpass=f=120"), ("snare/clap", drums, "highpass=f=1200,lowpass=f=5000"),
             ("hats/shaker", drums, "highpass=f=7000")] + ([("bass", bass, "lowpass=f=300")] if bass else [])
    for name, path, af in bands:
        o = _flux100(path, af)
        g = [0.0] * steps
        for i, v in enumerate(_peaks(o)):
            if v:
                g[int(round((i + offset * 100.0) / sub)) % steps] += v
        m = max(g) or 1.0
        g = [round(v / m, 2) for v in g]
        out[name] = {"grid": g, "pattern": " ".join("X" if v > 0.6 else ("x" if v > 0.3 else ".") for v in g)}
        if name == "hats/shaker" and o:
            mean = sum(o) / len(o)
            pos = sorted(ph for ph in ((((i + offset * 100.0) / (beat * 100.0)) % 1.0) for i in range(1, len(o) - 1)
                                       if o[i] > o[i - 1] and o[i] >= o[i + 1] and o[i] > 2.5 * mean) if 0.35 < ph < 0.8)
            if pos:
                out["offbeat_position"] = round(pos[len(pos) // 2], 3)
    return out


# ------------------------------------------------------------------------------------ song timing

NOTE = {"C": 0, "C#": 1, "Db": 1, "D": 2, "D#": 3, "Eb": 3, "E": 4, "F": 5, "F#": 6, "Gb": 6, "G": 7, "G#": 8,
        "Ab": 8, "A": 9, "A#": 10, "Bb": 10, "B": 11}
VOCAL_SECS = ("verse", "chorus", "pre-chorus", "prechorus", "bridge", "hook", "tappa", "part", "refrain", "rap", "drop")
LIFT_SECS = ("chorus", "hook", "refrain", "drop")


def root_hz(chord, octave=1):
    m = re.match(r"([A-G][#b]?)", chord or "")
    if not m:
        return None
    return 440.0 * 2 ** ((NOTE[m.group(1)] + 12 * (octave + 1) - 69) / 12.0)          # MIDI: C1 = 24


def song_timing(d, meta):
    """beat length, meter, chords [(t0, t1, name)] in score time and the nominal score-to-audio offset of a song"""
    abc = None
    for p in (os.path.join(d, "score.abc"), os.path.join(d, "analysis", "score.abc")):
        if os.path.exists(p):
            with open(p, encoding="utf-8") as f:
                abc = f.read()
            own = p == os.path.join(d, "score.abc")
            break
    if not abc:
        raise ValueError("this song has no score: analyse it first, so its tempo and chords are known")
    chords, _, qpm = emotion.chords_from_abc(abc)
    mm = re.search(r"^M:\s*(\d+)/(\d+)", abc, re.M)
    num, den = (int(mm.group(1)), int(mm.group(2))) if mm else (4, 4)
    sung = own and (meta.get("engine") or "yue2") in ("yue2", "ace_music")      # sung from this score: runs ahead of it
    return {"qpm": qpm, "beat": 60.0 / qpm, "meter": "%d/%d" % (num, den), "beats_per_bar": 2 if (num, den) == (6, 8) else num,
            "chords": chords, "offset": S.song_lead(meta, abc) if sung else 0.0}


def beat_phase(path, beat, offset, af="lowpass=f=150"):
    """Where the beats really fall in a track. Returns (shift, confidence, onsets): add `shift` seconds to the
    nominal beat times (k * beat - offset). Kick onsets are folded into one beat; the busiest phase is the beat."""
    x = read_f32(path, sr=8000, af=af)
    e = envelope(x, 16)                                           # 2 ms frames
    ons, _ = find_onsets(e, floor_db=-12.0, rise_db=8.0, gap=40, win=15, look=20)
    if len(ons) < 12:
        return 0.0, 0.0, len(ons)
    ph = [((i * 0.002 + offset) % beat) for i in ons]
    nb = max(8, int(beat / 0.004))
    hist = [0.0] * nb
    for p in ph:
        hist[int(p / beat * nb) % nb] += 1
    sm = [hist[i - 1] + hist[i] + hist[(i + 1) % nb] for i in range(nb)]
    c = (max(range(nb), key=sm.__getitem__) + 0.5) * beat / nb
    near = [((p - c + beat / 2) % beat) - beat / 2 for p in ph]
    near = [v for v in near if abs(v) <= 0.02]
    if not near:
        return 0.0, 0.0, len(ons)
    c += sum(near) / len(near)
    shift = ((c + beat / 2) % beat) - beat / 2
    return round(shift, 4), round(len(near) / float(len(ph)), 2), len(ons)


def align_song(d, timing):
    """Refine the score-to-audio offset from the song's own stems (kick, then all drums, then bass) so the new beat
    lands where the singer's band played. Returns {offset, shift_ms, confidence, source}."""
    st = os.path.join(d, "stems")
    for name, af in (("drums", "lowpass=f=150"), ("drums", "highpass=f=2000"), ("bass", "lowpass=f=300")):
        f = os.path.join(st, name + ".wav")
        if not os.path.exists(f):
            continue
        shift, conf, n = beat_phase(f, timing["beat"], timing["offset"], af)
        if conf >= 0.5 and n >= 16:
            return {"offset": timing["offset"] - shift, "shift_ms": round(shift * 1000, 1), "confidence": conf,
                    "source": name + (" (kick)" if "150" in af else ""), "onsets": n}
    return {"offset": timing["offset"], "shift_ms": 0.0, "confidence": 0.0, "source": "nominal"}


# ---------------------------------------------------------------------------------- groove planner

def playable(kit):
    """piece names a kit can play; a role nobody in the kit covers falls back to the built-in synth piece"""
    have = [p["name"] for p in kit.get("pieces", [])]
    for role in (("kick",), ("shaker", "hat"), ("clap", "snare", "rim")):
        if not any(r in have for r in role):
            have.append(role[0])
    return have


def steps_per_beat(tpl):
    """steps that make one counted beat: the template's own `steps_per_beat` (genre atlas: 4 sixteenths, 3 compound
    eighths, 2 halves, 1 matra per step), else 3 for 6/12-step compound grids and 4 for the rest"""
    v = tpl.get("steps_per_beat")
    if isinstance(v, (int, float)) and 1 <= v <= 8:
        return int(v)
    steps = int(tpl.get("steps") or len((tpl.get("grids") or {}).get("kick") or []) or 16)
    return 3 if steps in (6, 12) else 4


def step_pos(k, off, spb=4):
    """position of subdivision k inside its beat (0..1); 16ths (and 8ths) are swung so the off-beat lands at `off`;
    compound (3) and one-step-per-beat grids stay even"""
    if spb == 2:
        return (0.0, off)[k]
    if spb != 4:
        return k / float(spb)
    sw = off - 0.5
    return (0.0, 0.25 + sw * 0.5, 0.5 + sw, 0.75 + sw * 0.5)[k]


def _pick(have, *names):
    for n in names:
        if n in have:
            return n
    return None


def plan_groove(tpl, beat, chords, sections, dur, offset, pieces, swing=None, humanize=5.0, fills=True, bass=True,
                seed=1, beats_per_bar=4):
    """Turn a template into timed hits. Pure function (no audio):
    returns {"hits": [(t, piece, velocity)], "bass": [(t, hz, length, velocity)], "info": {...}} in audio time.
    `sections` is [(name, t)] in audio time; `pieces` is the set of piece names the kit can play."""
    rng = random.Random(seed)
    grids, th = tpl["grids"], tpl.get("thresholds") or {}
    steps = int(tpl.get("steps") or len(grids["kick"]))
    spb = steps_per_beat(tpl)
    four = spb == 4 and steps == 16                               # the backbeat and default conga figure assume 4/4 sixteenths
    off = float(swing) if swing not in (None, "") else float(tpl.get("swing") or 0.5)
    off = max(0.5, min(0.75, off))
    have = set(pieces)
    grid = lambda k: grids.get(k) or [0.0] * steps                # noqa: E731
    K, SN, HT, BS, PC = grid("kick"), grid("snare/clap"), grid("hats/shaker"), grid("bass"), grids.get("perc")
    hand = "dagga" in have and "tilli" in have                    # a dhol kit plays the mid band as hand strokes
    back = _pick(have, "clap", "snare", "rim")
    hatp = _pick(have, "shaker", "hat")
    lo_c, hi_c = _pick(have, "conga_lo", "conga_hi", "rim"), _pick(have, "conga_hi", "conga_lo", "rim")
    secs = sorted(((n, float(t)) for n, t in sections), key=lambda x: x[1]) or [("verse", 0.0)]
    kind = lambda n: (n.split() or [""])[0].lower()               # noqa: E731

    def section_at(t):
        name = secs[0][0]
        for n, t0 in secs:
            if t >= t0 - 0.02:
                name = n
        return kind(name)
    vocal = [t0 for n, t0 in secs if kind(n) in VOCAL_SECS]
    start = min(vocal) if vocal else 0.0
    end_sec = next((t0 for n, t0 in secs if t0 > (max(vocal) if vocal else 0.0)), dur) if vocal else dur
    fill_beats = set()
    if fills:
        for n, t0 in secs:
            if start < t0 <= end_sec + 0.02:
                fill_beats.add(int(round((t0 + offset) / beat)) - 1)

    def chord_at(t):                                              # t in score time
        for a, b, c in chords:
            if a <= t < b:
                return c
        return chords[-1][2] if chords else None
    hum = max(0.0, float(humanize)) / 1000.0
    hits, notes = [], []

    def hit(piece, t, vel):
        if not piece or vel <= 0.02:
            return
        sp = piece_spec(piece)
        j = max(-2.0, min(2.0, rng.gauss(0, 1))) * hum * sp.get("loose", 1.0)
        late = sp.get("late", 0.0) * min(1.0, hum / 0.005)        # laid-back claps and snares, unless humanize is 0
        hits.append((round(t + j + late + drift, 5), piece, round(min(1.0, vel), 3)))
    nbeats = int((dur + offset) / beat) + 2
    wander = rng.uniform(0, 6.28)
    for bi in range(-2, nbeats):
        drift = 0.3 * hum * math.sin(bi * 0.29 + wander)          # the whole kit breathes a little together
        in_fill = bi in fill_beats
        for k in range(spb):
            step = (bi * spb + k) % steps
            ts = (bi + step_pos(k, off, spb)) * beat              # score time
            ta = ts - offset                                      # audio time
            if ta < 0 or ta >= dur - 0.05:
                continue
            sec = section_at(ta)
            full = start - 0.05 <= ta < end_sec
            lift = 1.0 if sec in LIFT_SECS else (0.9 if sec in VOCAL_SECS else 0.82)
            if full:
                v = K[step]
                if v > th.get("kick", 0.6) and "kick" in have:
                    hit("kick", ta, (0.86 + 0.14 * v) * (1.0 if step == 0 else 0.95) * rng.uniform(0.94, 1.0))
                if in_fill:                                       # one-beat pickup into the next section
                    roll = ("tilli", "tilli", "dagga", "tilli") if hand else (back, back, back, back)
                    hit(roll[k % 4], ta, (0.5 + 0.5 * (k + 1) / spb) * rng.uniform(0.92, 1.0))
                    continue
                v = SN[step]
                if v > th.get("snare/clap", 0.3):
                    backbeat = four and k == 0 and step % 8 == 4
                    if backbeat:
                        hit(back, ta, 0.9 * v * lift)
                    if hand:
                        hit("dagga" if k in (0, 3) else "tilli", ta, v * lift * rng.uniform(0.9, 1.05))
                    elif not backbeat:
                        hit(_pick(have, "snare", "rim", "clap") if v > 0.6 else _pick(have, "rim", "snare", "clap"), ta,
                            v * lift * rng.uniform(0.85, 1.0))
                v = HT[step]
                if v > th.get("hats/shaker", 0.3):
                    hit(hatp, ta, (0.57 + 0.43 * (k % 2)) * v * lift * rng.uniform(0.85, 1.1))
                if PC:
                    if PC[step] > th.get("perc", 0.3):
                        hit(hi_c if k == 2 else lo_c, ta, PC[step] * lift * rng.uniform(0.85, 1.05))
                elif four and step in (3, 6, 10, 11, 14) and rng.random() < 0.92:
                    hit(hi_c if step in (6, 14) else lo_c, ta, 0.95 * lift * rng.uniform(0.8, 1.05))
            bv = BS[step]
            if bass and bv > th.get("bass", 0.45):
                ch = chord_at(ts)
                if ch:
                    notes.append((round(ta + 0.25 * drift, 5), ch, bv * (1.0 if full else 0.45)))
    bassline = []
    for i, (ta, ch, v) in enumerate(notes):
        nxt = notes[i + 1][0] if i + 1 < len(notes) else ta + beat
        hz = root_hz(ch, 1)
        if not hz:
            continue
        if hz < 52:
            hz *= 2
        bassline.append((ta, round(hz, 2), round(max(0.08, min(nxt - ta - 0.01, beat * 0.9)), 3), round(0.8 * v, 3)))
    hits.sort()
    return {"hits": hits, "bass": bassline,
            "info": {"bpm": round(60.0 / beat, 2), "swing": round(off, 3), "steps": steps, "steps_per_beat": spb, "groove_from": round(start, 1),
                     "groove_to": round(end_sec, 1), "hits": len(hits), "bass_notes": len(bassline),
                     "fills": len(fill_beats), "humanize_ms": round(hum * 1000, 1), "seed": seed}}


# --------------------------------------------------------------------------------- groove renderer

def bass_note(hz, length, vel):
    """finger/plucked electric bass: sine + soft 2nd/3rd, pluck transient, gentle lowpass"""
    n = int(length * SR)
    out = _zeros(n)
    ph, lp = 0.0, 0.0
    w = 2 * math.pi * hz / SR
    for i in range(n):
        t = i / float(SR)
        ph += w
        bright = math.exp(-t / 0.05)
        s = math.sin(ph) + (0.28 + 0.3 * bright) * math.sin(2 * ph) + 0.12 * bright * math.sin(3 * ph)
        lp += 0.25 * (s - lp)
        a = min(1.0, t / 0.004) * (0.7 + 0.3 * math.exp(-t / 0.15)) * min(1.0, max(0.0, length - t) / 0.025)
        out[i] = vel * math.tanh(1.1 * lp) * a * 0.6
    return out


def _add(bus, src, at):
    """bus[at:at+len(src)] += src (mono), at C speed"""
    n, m = len(bus), len(src)
    if at < 0:
        src, at, m = src[-at:], 0, m + at
    if m <= 0 or at >= n:
        return
    if at + m > n:
        src, m = src[:n - at], n - at
    bus[at:at + m] = array.array("f", map(operator.add, bus[at:at + m], src))


def _soften(x, vel):
    """quiet hits are duller as well as softer: one-pole lowpass that opens with velocity"""
    fc = 1500.0 + 14000.0 * vel
    k = 1 - math.exp(-2 * math.pi * fc / SR)
    out, lp = _zeros(len(x)), 0.0
    for i, v in enumerate(x):
        lp += k * (v - lp)
        out[i] = lp
    return out


def room_ir(path, seed=7, tau=0.055, seconds=0.32):
    """a small room: a few early reflections and a short decorrelated noise tail (stereo impulse response)"""
    rng = random.Random(seed)
    n = int(seconds * SR)
    buf = _zeros(2 * n)
    for c in range(2):
        lp, en = 0.0, 0.0
        ch = [0.0] * n
        for i in range(int(0.004 * SR), n):
            t = i / float(SR)
            lp += 0.45 * ((rng.random() * 2 - 1) - lp)
            ch[i] = lp * math.exp(-t / tau) * min(1.0, (t - 0.004) / 0.003)
        for dly, g in ((0.0065, 0.5), (0.0118, 0.38), (0.0193, 0.27), (0.0271, 0.2)):
            ch[int((dly + rng.uniform(0, 0.0015)) * SR)] += g * rng.choice((-1.0, 1.0)) * 0.25
        en = math.sqrt(sum(v * v for v in ch)) or 1.0
        buf[c::2] = array.array("f", [v / en for v in ch])
    return write_wav(path, buf, ch=2, codec="pcm_f32le")


def render_beat(plan, kit, dur, work, seed=1, room=1.0, log=None):
    """Play a plan with a kit: one mono bus per piece (velocity layers, round-robin variants), then ffmpeg pans the
    buses, adds a shared small-room send and glue compression. Returns {"drums": wav, "bass": wav or None, ...}."""
    rng = random.Random(seed * 7919 + 1)
    os.makedirs(work, exist_ok=True)
    samples = kit_samples(kit)
    fallback = []
    need = sorted({p for _, p, _ in plan["hits"]})
    if plan["bass"] and "bass" not in samples:
        samples.pop("bass", None)
    synth = None
    for p in need:
        if p not in samples:
            synth = synth or kit_samples(ensure_synth_kit())
            if p in synth:
                samples[p] = synth[p]
                fallback.append(p)
    ref = loudness60(samples["kick"][0]) if "kick" in samples else -10.0
    n = int(dur * SR)
    buses = []
    for p in need:
        if p not in samples:
            continue
        sp = piece_spec(p)
        gains = [10 ** ((ref + sp["level"] - loudness60(v)) / 20.0) if p != "kick" else 1.0 for v in samples[p]]
        cache, last = {}, -1
        bus = _zeros(n)
        for t, piece, vel in plan["hits"]:
            if piece != p:
                continue
            vi = rng.randrange(len(samples[p]))
            if len(samples[p]) > 1 and vi == last:                 # never the same variant twice in a row
                vi = (vi + 1 + rng.randrange(len(samples[p]) - 1)) % len(samples[p])
            last = vi
            vb = max(2, min(10, int(round(vel * 10))))
            key = (vi, vb)
            if key not in cache:
                src = samples[p][vi]
                if p != "kick" and vb < 6:
                    src = _soften(src, vb / 10.0)
                cache[key] = array.array("f", map(operator.mul, src, repeat(min(1.6, gains[vi]) * vb / 10.0)))
            _add(bus, cache[key], int(t * SR))
        path = os.path.join(work, "bus-%s.f32" % p)
        with open(path, "wb") as f:
            bus.tofile(f)
        buses.append((p, path, sp))
    if not buses:
        raise RuntimeError("the plan has no drum hits (empty template?)")
    ir = room_ir(os.path.join(work, "room.wav"))
    inputs, parts, dry, wet = [], [], [], []
    for i, (p, path, sp) in enumerate(buses):
        inputs += ["-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", path]
        gl, gr = math.cos((sp["pan"] + 1) * math.pi / 4), math.sin((sp["pan"] + 1) * math.pi / 4)
        parts.append("[%d:a]pan=stereo|c0=%.4f*c0|c1=%.4f*c0,asplit=2[d%d][s%d];[s%d]volume=%.4f[w%d]"
                     % (i, gl, gr, i, i, i, sp["send"] * room, i))
        dry.append("[d%d]" % i)
        wet.append("[w%d]" % i)
    nb = len(buses)
    inputs += ["-i", ir]
    parts.append("%samix=inputs=%d:normalize=0,highpass=f=250[send]" % ("".join(wet), nb))
    parts.append("[send][%d:a]afir=dry=1:wet=1:irnorm=-1[room]" % nb)         # dry = input gain; unit-energy IR, no latency
    parts.append("%s[room]amix=inputs=%d:normalize=0,acompressor=threshold=-9dB:ratio=2:attack=15:release=160:knee=6dB[out]"
                 % ("".join(dry), nb + 1))
    drums = os.path.join(work, "drums.wav")
    _ff(inputs + ["-filter_complex", ";".join(parts), "-map", "[out]", "-t", "%.3f" % dur, "-c:a", "pcm_f32le", drums],
        "drum mixdown")
    bass_wav, bass_kind = None, None
    if plan["bass"]:
        bus, cache = _zeros(n), {}
        bp = next((p for p in kit.get("pieces", []) if p["name"] == "bass" and p.get("f0") and "bass" in samples), None)
        bass_kind = "sampled" if bp else "computed"
        pitched, last = {}, -1
        for t, hz, length, vel in plan["bass"]:
            key = (hz, int(round(length / 0.01)), int(round(vel * 20)))
            if bp:                                                 # the take nearest in pitch, never the same twice in a row
                order = sorted(range(len(bp["f0"])), key=lambda i: abs(math.log(hz / bp["f0"][i])))
                vi = order[1] if len(order) > 1 and order[0] == last and abs(math.log(hz / bp["f0"][order[1]])) < 0.5 else order[0]
                last = vi
                key = key + (vi,)
                if key not in cache:
                    if (vi, hz) not in pitched:
                        pitched[(vi, hz)] = repitch(samples["bass"][vi], hz / bp["f0"][vi])
                    src = pitched[(vi, hz)]
                    m = min(len(src), int(key[1] * 0.01 * SR))
                    note = array.array("f", map(operator.mul, src[:m], repeat(0.75 * key[2] / 20.0)))
                    fo = min(m, int(0.025 * SR))
                    for i in range(fo):
                        note[m - 1 - i] *= i / float(fo)
                    cache[key] = note
            elif key not in cache:
                cache[key] = bass_note(hz, key[1] * 0.01, key[2] / 20.0)
            _add(bus, cache[key], int(t * SR))
        raw = os.path.join(work, "bus-bass.f32")
        with open(raw, "wb") as f:
            bus.tofile(f)
        bass_wav = os.path.join(work, "bass.wav")
        src = ["-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", raw]
        kick = next((path for p, path, _ in buses if p == "kick"), None)
        if kick:                                                   # the kick pushes the bass down a little
            # apad + -t: without them the sidechain filter drops up to 130 ms at the end, a different amount each run
            _ff(src + ["-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", kick, "-filter_complex",
                       "[0:a]apad[a];[1:a]apad[k];"
                       "[a][k]sidechaincompress=threshold=0.3:ratio=2:attack=4:release=130[b];"         # about 4 dB under each kick
                       "[b]lowpass=f=5000,pan=stereo|c0=c0|c1=c0[out]", "-map", "[out]", "-t", "%.3f" % dur,
                       "-c:a", "pcm_f32le", bass_wav], "bass mixdown")
        else:
            _ff(src + ["-af", "lowpass=f=5000,pan=stereo|c0=c0|c1=c0", "-t", "%.3f" % dur, "-c:a", "pcm_f32le", bass_wav],
                "bass mixdown")
        os.remove(raw)
    for p, path, _ in buses:
        os.remove(path)
    return {"drums": drums, "bass": bass_wav, "bass_kind": bass_kind, "pieces": [p for p, _, _ in buses], "fallback": fallback}


def mix_groove(d, tpl, beat, out, keep=("vocals", "guitar", "piano", "other"), own_bass=False, level_db=0.0, master=True,
               log=None):
    """The song's kept stems + the new drums and bass, balanced like the template (drum and bass level against the
    vocal), pulled down 14 dB so the sum cannot clip, then mastered warm at -11.5 LUFS with a mono low end."""
    st = os.path.join(d, "stems")
    lv = tpl.get("stem_levels") or {}
    own = {i["name"]: i.get("rms") for i in (_read_json(os.path.join(st, "stems.json"), []) or [])}
    keep = [k for k in keep if os.path.exists(os.path.join(st, k + ".wav"))]
    if own_bass and "bass" not in keep and os.path.exists(os.path.join(st, "bass.wav")):
        keep.append("bass")
    anchor = None
    if "vocals" in keep:
        anchor = audiolab.stats(os.path.join(st, "vocals.wav"))["rms"]
    if anchor is None:
        anchor = max([own[k] for k in keep if own.get(k) is not None] or [-25.0])
    parts = [(k, os.path.join(st, k + ".wav"), 0.0 if k == "vocals" else -2.0) for k in keep]

    def target(name, default):
        if lv.get(name) is not None and lv.get("vocals") is not None:
            return anchor + max(-6.0, min(12.0, lv[name] - lv["vocals"])) + 0.5
        return own[name] if own.get(name) is not None else anchor + default
    parts.append(("drums+", beat["drums"], target("drums", 3.0) + level_db - (audiolab.stats(beat["drums"])["rms"] or -20)))
    if beat.get("bass"):
        parts.append(("bass+", beat["bass"], target("bass", -2.0) + level_db - (audiolab.stats(beat["bass"])["rms"] or -20)))
    pre = out[:-4] + "-premix.wav"
    head = -14.0
    audiolab.remix([(n, f) for n, f, _ in parts], {n: g + head for n, f, g in parts}, pre)
    res = {"gains_db": {n: round(g, 1) for n, f, g in parts}}
    if master:
        m = audiolab.master(pre, out, preset="warm", target=-11.5, monobass=True, log=log)
        res["master"] = {k: m["meters"].get(k) for k in ("lufs", "true_peak", "lra", "plr")}
    else:
        pk = audiolab.stats(pre)["peak"] or -20.0
        _ff(["-i", pre, "-af", "volume=%.2fdB" % (-1.5 - pk), "-c:a", "pcm_s24le", out], "level")
        res["master"] = None
    os.remove(pre)
    return res


def build_groove(d, meta, tpl, kit, out, work, keep=None, bass=True, swing=None, humanize=5.0, level_db=0.0, master=True,
                 fills=True, seed=1, offset=None, log=None, tick=None):
    """Whole groove transplant for one song folder -> out (wav). Used by the `groove` job and tools/groove_beat.py."""
    tick = tick or (lambda m: None)
    tm = song_timing(d, meta)
    if tm["beats_per_bar"] not in (2, 4) and (tpl.get("steps") or 16) == 16 and steps_per_beat(tpl) == 4:
        raise ValueError("the song is in %s but this template is a 4/4 groove" % tm["meter"])
    al = align_song(d, tm) if offset is None else {"offset": float(offset), "shift_ms": 0.0, "confidence": 1.0, "source": "given"}
    dur = audiolab.duration(os.path.join(d, "song.wav"))
    shift = tm["offset"] - al["offset"]
    sections = [(x["name"], float(x["t"]) + (shift if float(x["t"]) > 0 else 0.0)) for x in meta.get("sections") or []]
    plan = plan_groove(tpl, tm["beat"], tm["chords"], sections, dur, al["offset"], playable(kit), swing=swing,
                       humanize=humanize, fills=fills, bass=bass, seed=seed, beats_per_bar=tm["beats_per_bar"])
    tick("beat")
    beat = render_beat(plan, kit, dur, work, seed=seed, log=log)
    tick("mix")
    mix = mix_groove(d, tpl, beat, out, keep=keep or ("vocals", "guitar", "piano", "other"), own_bass=not bass,
                     level_db=level_db, master=master, log=log)
    tick("score")
    measured = measure_pattern(beat["drums"], beat["bass"], tm["beat"], al["offset"], int(tpl.get("steps") or 16),
                               steps_per_beat(tpl))
    score = pattern_score(tpl, measured)
    info = dict(plan["info"], align=al, pieces=beat["pieces"], fallback=beat["fallback"], bass=beat["bass_kind"], mix=mix,
                measured={k: (v["pattern"] if isinstance(v, dict) else v) for k, v in measured.items()})
    return {"groove_score": score, "info": info}


# -------------------------------------------------------------------------------------- model runs

def installed(engine):
    return os.path.exists(ENGINES[engine]["path"])


def need_engine(engine):
    e = ENGINES.get(engine)
    if not e:
        raise ValueError("unknown engine: %s (use %s)" % (engine, ", ".join(sorted(ENGINES))))
    if not os.path.exists(e["path"]):
        raise RuntimeError("%s is not installed. In the studio folder run: audiocpp_model_manager install %s"
                           % (e["name"], e["package"]))
    return e


def generate(job, engine, prompt, seconds, out, seed, log_path, label, options=None, audio=None):
    """one model run (the job already holds the engine lock) -> out (wav)"""
    e = need_engine(engine)
    args = S.tool_args(e["family"], e["path"], "gen") + ["--text", prompt, "--out", out]
    if e["family"] == "stable_audio":
        args += ["--duration-seconds", "%g" % seconds, "--seed", str(int(seed) % 2147483647)]
    else:
        args += ["--request-option", "duration_sec=%g" % seconds, "--request-option", "seed=%d" % (int(seed) % 4294967295)]
    if audio:
        args += ["--audio", audio]
    for k, v in (options or {}).items():
        args += ["--request-option", "%s=%s" % (k, v)]
    for attempt in range(3):
        try:
            took = S.run_cli(job, args, label, log_path)
            break
        except RuntimeError as err:
            # a negative exit code = killed by a signal from outside (./stop.sh ends every engine process of this
            # folder with TERM, then KILL a second later): wait that out and run the take again
            if "(exit -" not in str(err) or attempt == 2:
                raise
            S.log("kits: engine run was killed from outside, retrying:", label)
            time.sleep(3.0)
    if not os.path.exists(out):
        raise RuntimeError("%s wrote no audio" % label)
    return took


def _mark(job, marker):
    if job.tracker:
        job.tracker.line("__kits__ " + marker)
    if job.cancel:
        raise S.Cancelled()


# ----------------------------------------------------------------------------------------- job: kit

def choose_hits(cands, variants=3, alike=True):
    """best candidate + up to variants-1 round-robin partners that sound like the same drum (centroid within 35 %,
    length within 60 %); pitched pieces (alike=False) just keep the best few, since each is re-pitched anyway"""
    ok = sorted([c for c in cands if not c["reject"]], key=lambda c: -(c["score"] + 0.0005 * c["sep_db"] + 0.0002 * c["peak_db"]))
    if not ok:
        return []
    best, out = ok[0], [ok[0]]
    for c in ok[1:]:
        if len(out) >= variants:
            break
        rc = max(c["centroid_hz"], best["centroid_hz"]) / max(1.0, min(c["centroid_hz"], best["centroid_hz"]))
        rd = max(c["dur"], best["dur"]) / max(0.01, min(c["dur"], best["dur"]))
        if (not alike or (rc <= 1.35 and rd <= 1.6)) and c["score"] >= best["score"] - 0.2:
            out.append(c)
    return out


def job_kit(job):
    """Generate a drum kit: several takes per piece from the sound model, every clean single hit cut out and
    rated, the best kept (plus round-robin partners). outputs/kits/<slug>/<piece>.wav + kit.json."""
    p = job.params
    name = (p.get("name") or "").strip()
    if not name:
        raise ValueError("give the kit a name")
    style = (p.get("style") or "").strip()
    pieces = p.get("pieces") or DEFAULT_PIECES
    if isinstance(pieces, str):
        pieces = [x.strip() for x in pieces.split(",") if x.strip()]
    for x in pieces:
        if not re.fullmatch(r"[a-z0-9_]{1,24}", x):
            raise ValueError("bad piece name: %s (lower-case letters, digits, underscore)" % x)
    takes = max(1, min(8, int(p.get("takes") or 4)))
    variants = max(1, min(4, int(p.get("variants") or 3)))
    seed = int(p["seed"]) if p.get("seed") not in (None, "") else random.randrange(1, 2 ** 31 - 1)
    need_engine("sfx")
    base = slugify(name) or "kit"
    if base == SYNTH:
        base = "synth-kit"
    slug, i = base, 2
    while os.path.exists(os.path.join(KITS, slug)):
        slug, i = "%s-%d" % (base, i), i + 1
    work = os.path.join(KITS, ".work-" + slug)
    os.makedirs(work, exist_ok=True)
    log_path = os.path.join(work, "kit.log")
    job.tracker = S.Tracker(job, [["Sampling %s" % x.replace("_", " "), 2.0 * takes + 1, "__kits__ " + x] for x in pieces]
                            + [["Saving the kit", 2, None]])
    t0 = time.time()
    done, missing, stats = [], [], {"takes": 0, "hits_found": 0, "multi_onset_takes": 0, "rejected": {}}
    try:
        for pi, piece in enumerate(pieces):
            spec = piece_spec(piece)
            prompt = ", ".join(x for x in (spec["prompt"], "" if spec.get("plain") else style, PROMPT_TAIL) if x)
            cands = []
            for t in range(takes + 2):                                # up to two extra takes when nothing was usable
                if t >= takes and any(not c["reject"] for c in cands):
                    break
                raw = os.path.join(work, "%s-take%d.wav" % (piece, t + 1))
                generate(job, "sfx", prompt, spec.get("seconds", TAKE_SECONDS), raw, seed + 1009 * pi + t, log_path,
                         "Sampling %s %d/%d" % (piece.replace("_", " "), t + 1, takes))
                stats["takes"] += 1
                hits = slice_hits(read_f32(raw))
                os.remove(raw)
                if hits and hits[0]["onsets_in_take"] > 1:
                    stats["multi_onset_takes"] += 1
                if not hits:
                    stats["rejected"]["silent"] = stats["rejected"].get("silent", 0) + 1
                for h in hits:
                    h["score"], h["reject"], h["parts"] = rate_hit(h, spec)
                    h["take"] = t + 1
                    if spec.get("pitched") and not h["reject"]:
                        h["f0"], h["clarity"], steady = pitch_of(h["samples"])
                        if not steady or h["clarity"] < 0.6:
                            h["reject"] = "no steady pitch"
                    stats["hits_found"] += 1
                    if h["reject"]:
                        key = h["reject"].split(" (")[0]
                        stats["rejected"][key] = stats["rejected"].get(key, 0) + 1
                    cands.append(h)
            chosen = choose_hits(cands, variants, alike=not spec.get("pitched"))
            if not chosen:
                missing.append({"name": piece, "why": "; ".join(sorted({c["reject"] for c in cands if c["reject"]})) or "no sound"})
                _mark(job, piece)
                continue
            files = []
            for v, c in enumerate(chosen):
                fn = piece + (".wav" if v == 0 else "-%d.wav" % (v + 1))
                write_pcm24(os.path.join(work, fn), finish_hit(c["samples"], max_len=spec["len"][1] * 1.3))
                files.append(fn)
            b = chosen[0]
            done.append({"name": piece, "file": files[0], "variants": files, "dur": min(b["dur"], round(spec["len"][1] * 1.3, 3)),
                         "peak_db": -1.0, "raw_peak_db": b["peak_db"], "centroid_hz": b["centroid_hz"], "attack_ms": b["attack_ms"],
                         "sep_db": b["sep_db"], "score": b["score"], "parts": b["parts"], "take": b["take"],
                         "candidates": len(cands), "usable": len([c for c in cands if not c["reject"]]), "prompt": prompt})
            if spec.get("pitched"):
                done[-1]["f0"] = [c["f0"] for c in chosen]
            _mark(job, piece)
        if not done:
            raise RuntimeError("no usable one-shot came out for any piece: " + "; ".join("%s: %s" % (m["name"], m["why"]) for m in missing))
        kit = {"slug": slug, "name": name, "style": style, "source": "generated", "created": time.time(), "seed": seed,
               "takes": takes, "engine": "stable_audio", "tool": ENGINES["sfx"]["package"], "license": "Stability AI Community License",
               "pieces": done, "missing": missing, "stats": dict(stats, seconds=round(time.time() - t0, 1))}
        _write_json(os.path.join(work, "kit.json"), kit)
        if os.path.exists(log_path):
            os.remove(log_path)
        os.rename(work, os.path.join(KITS, slug))
    except BaseException:
        shutil.rmtree(work, ignore_errors=True)
        raise
    job.result = {"kit": slug, "pieces": [x["name"] for x in done], "missing": [m["name"] for m in missing],
                  "seconds": kit["stats"]["seconds"]}


# -------------------------------------------------------------------------------------- job: groove

def _tools_used(meta, *keys):
    return sorted(set((meta.get("tools_used") or []) + [k for k in keys if k]))


def _derive(job, sid, pm, wav, what, kind, note, extra):
    """add a rendered version to the library: '<parent title> · <what>', with a clean slate for per-version data"""
    ex = {"has_stems": False, "stems": [], "edits": [{"t": time.time(), "what": note}]}
    if job.params.get("project"):
        ex["project"] = str(job.params["project"])
    ex.update(extra or {})
    return S.derive_song(job, sid, wav, "%s · %s" % (pm.get("title") or "song", what), kind=kind, note=note, extra=ex)


def job_groove(job):
    """Rebuild a song's drums and bass on a template's groove with a kit; keeps the vocal and melodic stems."""
    p = job.params
    sid = p.get("song")
    if not sid:
        raise ValueError("song is required")
    d, pm, _, _ = S.load_song(sid)
    if str(p.get("template") or "").endswith(".json"):
        raise ValueError("template must be an id from the template list")
    tpl = load_template(p.get("template"))
    kit = load_kit(p.get("kit"))
    keep = p.get("keep") or ["vocals", "guitar", "piano", "other"]
    if isinstance(keep, str):
        keep = [x.strip() for x in keep.split(",") if x.strip()]
    bad = [k for k in keep if k not in STEMS]
    if bad:
        raise ValueError("unknown stem: %s (use %s)" % (bad[0], ", ".join(STEMS)))
    flag = lambda k, dv: dv if p.get(k) in (None, "") else str(p.get(k)).lower() not in ("0", "false", "no", "off")   # noqa: E731
    num = lambda k, dv: dv if p.get(k) in (None, "") else float(p.get(k))                                             # noqa: E731
    seed = int(num("seed", 1))
    need = not os.path.exists(os.path.join(d, "stems", "vocals.wav")) or not os.path.exists(os.path.join(d, "stems", "drums.wav"))
    stages = [["Building the beat", 12, "__kits__ beat"], ["Mixing", 8, "__kits__ mix"], ["Mastering", 14, "__kits__ score"],
              ["Scoring", 6, None]]
    if need:
        S.job_stems(job)
        if job.cancel:
            raise S.Cancelled()
    job.tracker = S.Tracker(job, stages)
    work = os.path.join(S.SONGS, ".work-" + job.id)          # swept at start-up if the studio is killed mid-job
    try:
        out = os.path.join(work, "groove.wav")
        os.makedirs(work, exist_ok=True)
        res = build_groove(d, pm, tpl, kit, out, work, keep=keep, bass=flag("bass", True), swing=p.get("swing"),
                           humanize=num("humanize", 5.0), level_db=num("level_db", 0.0), master=flag("master", True),
                           fills=flag("fills", True), seed=seed, log=S.log, tick=lambda m: _mark(job, m))
        gen = kit.get("source") != "synth"
        note = ("Drums and bass rebuilt on the groove of “%s” with the %s kit (%s; bass computed from the song's chords). "
                "Kept stems: %s." % (tpl["name"], kit.get("name") or kit["slug"],
                                     "one-shots generated with Stable Audio 3 Small SFX" if gen else "computed drums, no model",
                                     ", ".join(keep)))
        new = _derive(job, sid, pm, out, "groove", "groove", note, {
            "kit": kit["slug"], "tools_used": _tools_used(pm, "mel_band_roformer", "htdemucs", "stable_audio" if gen else None),
            "groove": {"template": tpl["id"], "template_name": tpl["name"], "kit": kit["slug"], "score": res["groove_score"],
                       "info": res["info"]},
            "meters": res["info"]["mix"]["master"] or {}})
        _write_json(os.path.join(S.song_dir(new), "groove.json"), {"template": tpl["id"], "kit": kit["slug"], "params": p,
                                                                   "groove_score": res["groove_score"], "info": res["info"]})
    finally:
        shutil.rmtree(work, ignore_errors=True)
    job.result = {"song": new, "groove_score": res["groove_score"], "align": res["info"]["align"],
                  "fallback": res["info"]["fallback"]}


# --------------------------------------------------------------------------------------- job: candy

CANDY = {
    # prompt for the sound model, seconds to generate, level against the song (dB on the loudest 400 ms), high-pass
    "riser": {"prompt": "riser sound effect, white noise whoosh sweeping upward and building tension, uplifter",
              "seconds": 5.0, "level": -3.0, "hp": 180},
    "impact": {"prompt": "deep cinematic impact hit, single low boom with a long reverb tail", "seconds": 4.0, "level": 0.0, "hp": 30},
    "downlifter": {"prompt": "downlifter sound effect, noise whoosh sweeping downward and fading away", "seconds": 6.0,
                   "level": -5.0, "hp": 150},
    "reverse": {"prompt": "single crash cymbal hit with a long shimmering decay", "seconds": 4.0, "level": -5.0, "hp": 300},
    "ambience": {"prompt": "soft warm room tone with gentle vinyl crackle, quiet steady ambience", "seconds": 10.0,
                 "level": -16.0, "hp": 200},
}
CANDY_DEFAULT = ["riser", "impact", "downlifter", "reverse"]


def plan_candy(sections, dur, bar, kinds=None, density=2, shift=0.0):
    """Where the effects go. `sections` is [(name, t)]; `bar` is one bar in seconds.
    density 1: a riser into every chorus and an impact on its downbeat; 2: + a downlifter where a chorus ends and a
    reverse swell into the other sung sections; 3: + a reverse swell into every remaining section, and ambience
    (also at any density when `kinds` names it) under the unsung sections. A riser ends on the downbeat; an impact,
    downlifter or ambience starts on it."""
    density = max(1, min(3, int(density or 2)))
    kinds = [k for k in (kinds or (list(CANDY) if density >= 3 else CANDY_DEFAULT)) if k in CANDY]
    kindof = lambda n: (n.split() or [""])[0].lower()                 # noqa: E731
    secs = sorted(((kindof(n), float(t) + (shift if float(t) > 0 else 0.0)) for n, t in sections), key=lambda x: x[1])
    secs = [(n, t) for n, t in secs if t < dur - 1.0]
    lifts = [i for i, (n, _) in enumerate(secs) if n in LIFT_SECS and i > 0]
    if not lifts:                                                    # no chorus: treat every later sung section as one
        lifts = [i for i, (n, _) in enumerate(secs) if i > 0 and n in VOCAL_SECS] or list(range(1, len(secs)))
    placed = []

    def put(kind, t, length):
        if kind in kinds and length >= 0.3:
            placed.append({"kind": kind, "t": round(t, 3), "dur": round(length, 3)})
    for i in lifts:
        t, prev = secs[i][1], secs[i][1] - secs[i - 1][1]
        nxt = (secs[i + 1][1] if i + 1 < len(secs) else dur) - t
        put("riser", t, min(2 * bar, 0.5 * prev, t))
        put("impact", t, min(3.0, nxt))
    if density >= 2:
        for i in lifts:
            if i + 1 < len(secs) and (i + 1) not in lifts:
                t = secs[i + 1][1]
                put("downlifter", t, min(2 * bar, (secs[i + 2][1] if i + 2 < len(secs) else dur) - t))
        for i, (n, t) in enumerate(secs):
            if i > 0 and i not in lifts and n in VOCAL_SECS:
                put("reverse", t, min(bar, 0.5 * (t - secs[i - 1][1])))
    if density >= 3:
        for i, (n, t) in enumerate(secs):
            if i > 0 and i not in lifts and n not in VOCAL_SECS and not any(x["kind"] == "downlifter" and abs(x["t"] - t) < 0.01 for x in placed):
                put("reverse", t, min(bar, 0.5 * (t - secs[i - 1][1])))
    for i, (n, t) in enumerate(secs):                                # ambience (when asked for) sits under the unsung sections
        if n not in VOCAL_SECS:
            put("ambience", t, (secs[i + 1][1] if i + 1 < len(secs) else dur) - t)
    placed.sort(key=lambda x: (x["t"], x["kind"]))
    return placed


def synth_fx(kind, seconds, rng):
    """computed stand-ins for the effects (used when the sound model is missing or `source: "synth"`)"""
    n = int(seconds * SR)
    out = _zeros(n)
    lp = lp2 = ph = 0.0
    for i in range(n):
        t = i / float(SR)
        u = t / seconds
        nz = rng.random() * 2 - 1
        if kind in ("riser", "downlifter"):
            w = u if kind == "riser" else 1 - u
            lp += (0.01 + 0.6 * w * w) * (nz - lp)
            out[i] = lp * (0.05 + w * w)
        elif kind == "impact":
            ph += 2 * math.pi * (42 + 60 * math.exp(-t / 0.05)) / SR
            lp += 0.08 * (nz - lp)
            out[i] = (math.sin(ph) * math.exp(-t / 0.6) + 1.5 * lp * math.exp(-t / 0.35)) * min(1.0, t / 0.002)
        elif kind == "reverse":
            lp += 0.5 * (nz - lp)
            lp2 += 0.1 * (lp - lp2)
            out[i] = (lp - lp2) * math.exp(-t / 0.7) * min(1.0, t / 0.002)
        else:
            lp += 0.03 * (nz - lp)
            out[i] = lp
    return out


def loud_window(x, sr, win=0.4):
    """(rms dB, start time) of the loudest `win` seconds of a mono signal"""
    w = max(1, min(len(x), int(win * sr)))
    c = [0.0] + list(accumulate(map(operator.mul, x, x)))
    best, at = 0.0, 0
    for i in range(0, len(x) - w + 1, max(1, w // 8)):
        v = c[i + w] - c[i]
        if v > best:
            best, at = v, i
    return _db(math.sqrt(best / w)), at / float(sr)


def fx_points(path):
    """landmarks of an effect sample from its 2 ms envelope: first onset, loudest moment, loudness, length"""
    x = read_f32(path, sr=8000)
    e = envelope(x, 16)
    if not e or max(e) <= 0:
        return None
    ons, s = find_onsets(e, floor_db=-20.0, rise_db=8.0, gap=100, win=15, look=40)
    sm = running_max(s, 50)
    pk = max(range(len(sm)), key=sm.__getitem__)
    loud_db, loud_at = loud_window(x, 8000)
    return {"onset": (ons[0] if ons else 0) * 0.002, "peak": pk * 0.002, "loud_db": loud_db, "loud_at": loud_at,
            "dur": len(x) / 8000.0}


def seamless_loop(path, out, xf=1.0):
    """fold the tail of a sample into its head so it can repeat without a seam"""
    x = read_f32(path, ch=2)
    n, k = len(x) // 2, int(xf * SR)
    if n < 3 * k:
        k = n // 3
    body = array.array("f", x[:2 * (n - k)])
    for c in range(2):
        head, tail = x[c:2 * k:2], x[2 * (n - k) + c::2]
        up = [i / float(k) for i in range(k)]
        mixed = [h * math.sqrt(u) + t * math.sqrt(1 - u) for h, t, u in zip(head, tail, up)]
        body[c:2 * k:2] = array.array("f", mixed)
    return write_wav(out, body, ch=2, codec="pcm_f32le")


def render_fx_bus(placed, samples, dur, out, song_rms, level_db=-6.0, sr=SR, ch=2):
    """One stereo track with every effect in place. `samples` is {kind: wav}. A riser is cut to end at its loudest
    moment and forced to rise; an impact starts at its onset; a downlifter is forced to fall; `reverse` plays a
    decaying sound backwards into the boundary; ambience loops under its section. Returns the placements used."""
    inputs, parts, used = [], [], []
    pts = {k: fx_points(f) for k, f in samples.items()}
    for pl in placed:
        kind, T, L = pl["kind"], pl["t"], pl["dur"]
        pt, cfg = pts.get(kind), CANDY[kind]
        if not pt:
            continue
        gain = song_rms + level_db + cfg["level"] - pt["loud_db"]
        i = len(used)
        if kind == "riser":
            end = pt["peak"] if pt["peak"] > 0.6 else pt["dur"]
            L = min(L, end)
            a, start = end - L, T - L
            chain = ("atrim=start=%.3f:end=%.3f,asetpts=PTS-STARTPTS,afade=t=in:d=%.3f:curve=cub,afade=t=out:st=%.3f:d=0.03"
                     % (a, end, L, max(0.0, L - 0.03)))
        elif kind == "reverse":
            L = min(L, pt["dur"] - pt["onset"])
            a, start = pt["onset"], T - L
            chain = ("atrim=start=%.3f:end=%.3f,asetpts=PTS-STARTPTS,afade=t=out:st=%.3f:d=%.3f,areverse,"
                     "afade=t=out:st=%.3f:d=0.02" % (a, a + L, 0.15 * L, 0.85 * L, max(0.0, L - 0.02)))
        elif kind == "ambience":
            start = T
            chain = "atrim=end=%.3f,asetpts=PTS-STARTPTS,afade=t=in:d=%.2f,afade=t=out:st=%.3f:d=%.2f,lowpass=f=7000" % (
                L, min(1.5, L / 3), L - min(1.5, L / 3), min(1.5, L / 3))
        else:
            # a downlifter starts at its loudest moment (a generated whoosh often swells in first), then falls
            a = pt["onset"] if kind == "impact" else pt.get("loud_at", 0.0)
            L = min(L, pt["dur"] - a)
            start = T
            fade = (0.4 * L, 0.6 * L) if kind == "impact" else (0.0, L)
            chain = "atrim=start=%.3f:end=%.3f,asetpts=PTS-STARTPTS,afade=t=out:st=%.3f:d=%.3f:curve=%s" % (
                a, a + L, fade[0], fade[1], "tri" if kind == "impact" else "qsin")
        if L < 0.25 or start < 0:
            continue
        inputs += (["-stream_loop", "-1"] if kind == "ambience" else []) + ["-i", samples[kind]]
        parts.append("[%d:a]aformat=sample_fmts=fltp:sample_rates=%d:channel_layouts=stereo,%s,highpass=f=%d,volume=%.2fdB,"
                     "adelay=%d:all=1[f%d]" % (i, SR, chain, cfg["hp"], gain, int(round(start * 1000)), i))
        used.append({"kind": kind, "t": round(T, 3), "dur": round(L, 3), "start": round(start, 3), "gain_db": round(gain, 1)})
    if not used:
        raise RuntimeError("nothing to place: the song has no section boundary these effects fit")
    fc = ";".join(parts) + ";" + "".join("[f%d]" % i for i in range(len(used))) + (
        "amix=inputs=%d:normalize=0:duration=longest,apad=whole_dur=%.3f[out]" % (len(used), dur))
    _ff(inputs + ["-filter_complex", fc, "-map", "[out]", "-t", "%.3f" % dur, "-ar", str(sr), "-ac", str(ch),
                  "-c:a", "pcm_f32le", out], "effects track")
    return used


def check_fx(placed, samples, dur, work, song_rms, level_db=-6.0):
    """Measure the placement: each kind is rendered alone (8 kHz mono) and its envelope read back. A riser or
    reverse swell must peak just before its boundary; an impact or downlifter must start on it."""
    out = []
    for kind in sorted({x["kind"] for x in placed}):
        f = os.path.join(work, "check-%s.wav" % kind)
        try:
            used = render_fx_bus([x for x in placed if x["kind"] == kind], samples, dur, f, song_rms, level_db, sr=8000, ch=1)
        except RuntimeError:
            continue
        e = envelope(read_f32(f, sr=8000), 16)                       # 2 ms frames
        os.remove(f)
        for u in used:
            a, b = int(u["start"] / 0.002), int((u["start"] + u["dur"]) / 0.002)
            seg = e[max(0, a - 50):b + 50]
            base = max(0, a - 50)
            if not seg or max(seg) <= 0:
                out.append({"kind": kind, "t": u["t"], "heard": False})
            elif kind in ("riser", "reverse"):
                pk = max(range(len(seg)), key=seg.__getitem__)
                out.append({"kind": kind, "t": u["t"], "peak_ms_before_boundary": int(round((u["t"] - (base + pk) * 0.002) * 1000))})
            elif kind in ("impact", "downlifter"):
                thr = 0.2 * max(seg)
                on = next(i for i, v in enumerate(seg) if v >= thr)
                out.append({"kind": kind, "t": u["t"], "onset_ms_after_boundary": int(round(((base + on) * 0.002 - u["t"]) * 1000))})
            else:
                out.append({"kind": kind, "t": u["t"], "heard": True})
    return sorted(out, key=lambda x: (x["t"], x["kind"]))


def _bar_seconds(d, meta):
    try:
        tm = song_timing(d, meta)
        return tm, tm["beat"] * tm["beats_per_bar"]
    except ValueError:
        bpm = float(meta.get("bpm") or 100)
        return None, 4 * 60.0 / bpm


def _song_shift(d, tm):
    """seconds to add to nominal section times so they sit on the real downbeats (0 when it cannot be measured)"""
    if not tm:
        return 0.0, {"source": "nominal", "shift_ms": 0.0, "confidence": 0.0}
    al = align_song(d, tm)
    if al["source"] == "nominal":                                    # no stems: the full mix's low end still shows the beat
        shift, conf, n = beat_phase(os.path.join(d, "song.wav"), tm["beat"], tm["offset"], "lowpass=f=150")
        if conf >= 0.5 and n >= 16:
            al = {"offset": tm["offset"] - shift, "shift_ms": round(shift * 1000, 1), "confidence": conf, "source": "mix low end"}
    return tm["offset"] - al["offset"], al


def _over_song(d, bus, out, parent_lufs, song_gain=-3.0, log=None):
    """song + an extra track, then a transparent re-limit back to the song's own loudness"""
    pre = out[:-4] + "-premix.wav"
    audiolab.remix([("song", os.path.join(d, "song.wav")), ("extra", bus)], {"song": song_gain, "extra": song_gain}, pre)
    m = audiolab.master(pre, out, preset="transparent", target=parent_lufs if parent_lufs is not None else -14.0, log=log)
    os.remove(pre)
    return {k: m["meters"].get(k) for k in ("lufs", "true_peak", "lra", "plr")}


def job_candy(job):
    """Transition effects at the section boundaries: risers into choruses, impacts on their downbeats, and more
    with higher density."""
    p = job.params
    sid = p.get("song")
    if not sid:
        raise ValueError("song is required")
    d, pm, _, _ = S.load_song(sid)
    kinds = p.get("kinds") or CANDY_DEFAULT
    if isinstance(kinds, str):
        kinds = [x.strip() for x in kinds.split(",") if x.strip()]
    bad = [k for k in kinds if k not in CANDY]
    if bad:
        raise ValueError("unknown effect: %s (use %s)" % (", ".join(bad), ", ".join(CANDY)))
    density = max(1, min(3, int(p.get("density") or 2)))
    level = float(p["level_db"]) if p.get("level_db") not in (None, "") else -6.0
    seed = int(p["seed"]) if p.get("seed") not in (None, "") else random.randrange(1, 2 ** 31 - 1)
    synth = str(p.get("source") or "").lower() == "synth"
    if not synth:
        need_engine("sfx")
    secs = [(x["name"], x["t"]) for x in pm.get("sections") or []]
    if len(secs) < 2:
        raise ValueError("this song has no sections to decorate")
    wav = os.path.join(d, "song.wav")
    dur = audiolab.duration(wav)
    tm, bar = _bar_seconds(d, pm)
    shift, al = _song_shift(d, tm)
    placed = plan_candy(secs, dur, bar, kinds, density, shift)
    if not placed:
        raise ValueError("no boundary in this song fits those effects")
    used_kinds = [k for k in CANDY if any(x["kind"] == k for x in placed)]
    job.tracker = S.Tracker(job, [["Making the %s" % k, 4, "__kits__ " + k] for k in used_kinds]
                            + [["Placing effects", 5, "__kits__ placed"], ["Mastering", 12, None]])
    work = os.path.join(S.SONGS, ".work-" + job.id)
    os.makedirs(work, exist_ok=True)
    try:
        samples, rng = {}, random.Random(seed)
        for i, k in enumerate(used_kinds):
            f = os.path.join(work, k + ".wav")
            if synth:
                write_wav(f, synth_fx(k, CANDY[k]["seconds"], rng), codec="pcm_f32le")
            else:
                generate(job, "sfx", CANDY[k]["prompt"], CANDY[k]["seconds"], f, seed + i, os.path.join(work, "candy.log"),
                         "Making the %s" % k)
            if k == "ambience":
                f = seamless_loop(f, os.path.join(work, "ambience-loop.wav"))
            samples[k] = f
            _mark(job, k)
        st = audiolab.stats(wav)
        bus = os.path.join(work, "fx.wav")
        used = render_fx_bus(placed, samples, dur, bus, st["rms"] or -18.0, level)
        check = check_fx(placed, samples, dur, work, st["rms"] or -18.0, level)
        _mark(job, "placed")
        out = os.path.join(work, "candy.wav")
        meters = _over_song(d, bus, out, audiolab.loudness(wav)["i"], log=S.log)
        note = "Transition effects (%s) at %d section boundaries, %s." % (
            ", ".join(used_kinds), len({x["t"] for x in used}),
            "computed, no model" if synth else "generated with Stable Audio 3 Small SFX")
        public = [{"kind": u["kind"], "t": u["t"], "dur": u["dur"]} for u in used]
        new = _derive(job, sid, pm, out, "ear candy", "candy", note, {
            "tools_used": _tools_used(pm, None if synth else "stable_audio"), "meters": meters,
            "candy": {"placed": public, "density": density, "level_db": level, "seed": seed, "check": check, "align": al}})
    finally:
        shutil.rmtree(work, ignore_errors=True)
    job.result = {"song": new, "placed": public, "check": check}


# --------------------------------------------------------------------------------------- job: layer

KEY_NAMES = ["C", "C sharp", "D", "E flat", "E", "F", "F sharp", "G", "A flat", "A", "B flat", "B"]
AMBIENT_WORDS = ("rain", "vinyl", "crackle", "room tone", "noise", "wind", "ocean", "waves", "crowd", "birds", "forest",
                 "street", "fire", "tape hiss", "field recording", "night", "river", "thunder", "cafe")


def chroma(x, sr=4000, n=8192, frames=10):
    """12-bin pitch-class energy (C first) of a mono signal, from up to `frames` Hann windows spread over it"""
    if len(x) < n:
        return [0.0] * 12
    hann = [0.5 - 0.5 * math.cos(2 * math.pi * i / (n - 1)) for i in range(n)]
    pcs = [0.0] * 12
    hopn = max(n, (len(x) - n) // max(1, frames - 1)) if len(x) > n else n
    df = sr / float(n)
    # A2..A6: above the kick and the bass fundamentals, where voices, pads and guitars carry the harmony
    bins = [(k, int(round(12 * math.log(k * df / 440.0, 2) + 69)) % 12) for k in range(int(107 / df), int(1810 / df))]
    for a in range(0, len(x) - n + 1, hopn):
        p = power_spectrum(array.array("f", map(operator.mul, x[a:a + n], hann)), n)
        for k, pc in bins:
            pcs[pc] += math.sqrt(p[k])
    tot = sum(pcs)
    return [v / tot for v in pcs] if tot > 0 else pcs


def chroma_of(path, ss=None, t=None, frames=10):
    return chroma(read_f32(path, sr=4000, ss=ss, t=t, af="highpass=f=100"), frames=frames)


def _corr(a, b):
    ma, mb = sum(a) / len(a), sum(b) / len(b)
    da, db = [v - ma for v in a], [v - mb for v in b]
    den = math.sqrt(sum(v * v for v in da) * sum(v * v for v in db))
    return sum(x * y for x, y in zip(da, db)) / den if den > 0 else 0.0


def best_shift(song_pc, layer_pc):
    """semitones (-6..+5) to transpose the layer so its pitch classes line up with the song's; (shift, fit, fit at 0)"""
    fits = {}
    for s in range(-6, 6):
        fits[s] = _corr(song_pc, [layer_pc[(i - s) % 12] for i in range(12)])
    s = max(fits, key=lambda k: (round(fits[k], 3), -abs(k)))
    return s, round(fits[s], 3), round(fits[0], 3)


def tonalness(pc):
    """how peaked a chroma is: ~0 for noise, towards 1 for a single held note"""
    return round(max(pc) - sum(pc) / 12.0, 3) if sum(pc) > 0 else 0.0


def song_key_text(d, meta):
    abc = None
    p = os.path.join(d, "score.abc")
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            abc = f.read()
    m = re.search(r"^K:\s*([A-G])([#b]?)(m?)", abc or "", re.M)
    if not m:
        return meta.get("key") or ""
    pc = NOTE[m.group(1) + m.group(2)]
    return "%s %s" % (KEY_NAMES[pc], "minor" if m.group(3) else "major")


def chord_pitches(name):
    """MIDI notes of a chord's triad around middle C (for the chord-following layer)"""
    m = re.match(r"([A-G][#b]?)(.*)$", name or "")
    if not m:
        return []
    root, q = NOTE[m.group(1)], m.group(2)
    third = 3 if (q.startswith("m") and not q.startswith("maj")) or "dim" in q else (5 if q.startswith("sus4") else 4)
    fifth = 6 if "dim" in q else 7
    base = 48 + root if root <= 7 else 36 + root
    return [base, base + third, base + fifth]


def pianoroll(chords, start, end, offset, path):
    """25 Hz note states for Magenta RealTime 2 (2 = onset, 1 = sustain, 0 = off) holding each chord of the region"""
    frames, last = [], None
    for i in range(int((end - start) * 25)):
        ts = start + i / 25.0 + offset
        ch = next((c for a, b, c in chords if a <= ts < b), None)
        row = [0] * 128
        for nmid in chord_pitches(ch):
            row[nmid] = 2 if ch != last else 1
        last = ch
        frames.append(row)
    with open(path, "w") as f:
        json.dump(frames, f)
    return path


def pick_layer_engine(prompt, engine=None):
    engine = (engine or "auto").lower()
    if engine in ENGINES:
        return engine
    if engine not in ("auto", ""):
        raise ValueError("unknown engine: %s (use auto, %s)" % (engine, ", ".join(sorted(ENGINES))))
    text = (prompt or "").lower()
    if any(w in text for w in AMBIENT_WORDS):
        return "sfx"
    return "music" if installed("music") or not installed("sfx") else "sfx"


def job_layer(job):
    """A generated texture under a region of the song (experimental): a pad or drone is tuned to the song's own
    pitch classes before it is mixed in quietly; an ambience is used as it is."""
    p = job.params
    sid = p.get("song")
    if not sid:
        raise ValueError("song is required")
    prompt = (p.get("prompt") or "").strip()
    if not prompt:
        raise ValueError("describe the texture (for example: warm analog pad, slow and soft)")
    d, pm, _, _ = S.load_song(sid)
    wav = os.path.join(d, "song.wav")
    dur = audiolab.duration(wav)
    start = max(0.0, float(p["start"])) if p.get("start") not in (None, "") else 0.0
    end = min(dur, float(p["end"])) if p.get("end") not in (None, "") else dur
    if end - start < 2.0:
        raise ValueError("the region must be at least 2 seconds long")
    level = float(p["level_db"]) if p.get("level_db") not in (None, "") else -14.0
    seed = int(p["seed"]) if p.get("seed") not in (None, "") else random.randrange(1, 2 ** 31 - 1)
    engine = pick_layer_engine(prompt, p.get("engine"))
    need_engine(engine)
    L = end - start
    gen_len = min(L + 1.0, 47.0)
    job.tracker = S.Tracker(job, [["Generating the texture", 4 + gen_len * 0.25, "__kits__ gen"],
                                  ["Tuning to the song", 6, "__kits__ tuned"], ["Mastering", 12, None]])
    work = os.path.join(S.SONGS, ".work-" + job.id)
    os.makedirs(work, exist_ok=True)
    try:
        raw = os.path.join(work, "layer.wav")
        key = song_key_text(d, pm)
        tm = None
        opts, text = {}, prompt
        if engine == "magenta":
            opts = {"drums": 0}
            try:
                tm = song_timing(d, pm)
                al = align_song(d, tm)
                opts["pianoroll_file"] = pianoroll(tm["chords"], start, start + gen_len, al["offset"], os.path.join(work, "roll.json"))
            except ValueError:
                pass
        elif engine == "music":
            text = "%s, sustained texture, no drums, no percussion, no vocals%s" % (prompt, (", in %s" % key) if key else "")
        generate(job, engine, text, gen_len, raw, seed, os.path.join(work, "layer.log"), "Generating the texture", opts)
        _mark(job, "gen")
        song_pc = chroma_of(wav, ss=start, t=L)
        lay_pc = chroma_of(raw)
        tonal = tonalness(lay_pc)
        shift, fit, fit0 = best_shift(song_pc, lay_pc)
        tuned = {"tonalness": tonal, "fit_before": fit0, "shift": 0, "fit_after": fit0}
        src = raw
        if tonal >= 0.08 and shift != 0 and fit - fit0 >= 0.1 and engine != "magenta":
            src = os.path.join(work, "layer-tuned.wav")
            _ff(["-i", raw, "-af", "aresample=%d,asetrate=%d,aresample=%d" % (SR, int(round(SR * 2 ** (shift / 12.0))), SR), "-ar", str(SR),
                 "-c:a", "pcm_f32le", src], "transpose")
            tuned.update(shift=shift, fit_after=round(_corr(song_pc, chroma_of(src)), 3))
        loop = seamless_loop(src, os.path.join(work, "layer-loop.wav"), xf=min(3.0, gen_len / 4))
        st = read_f32(wav, sr=8000, ss=start, t=L)
        song_rms = _db(math.sqrt(sum(map(operator.mul, st, st)) / max(1, len(st))))
        lay = read_f32(loop, sr=8000)
        lay_rms = _db(math.sqrt(sum(map(operator.mul, lay, lay)) / max(1, len(lay))))
        fade = min(2.0, L / 4)
        bus = os.path.join(work, "bus.wav")
        _ff(["-stream_loop", "-1", "-i", loop, "-af",
             "atrim=end=%.3f,asetpts=PTS-STARTPTS,highpass=f=180,lowpass=f=9000,afade=t=in:d=%.2f,afade=t=out:st=%.3f:d=%.2f,"
             "volume=%.2fdB,adelay=%d:all=1,apad=whole_dur=%.3f" % (L, fade, L - fade, fade, song_rms + level - lay_rms,
                                                                   int(round(start * 1000)), dur),
             "-t", "%.3f" % dur, "-ar", str(SR), "-ac", "2", "-c:a", "pcm_f32le", bus], "layer track")
        _mark(job, "tuned")
        out = os.path.join(work, "layered.wav")
        meters = _over_song(d, bus, out, audiolab.loudness(wav)["i"], log=S.log)
        note = "Texture layer “%s” under %d:%02d-%d:%02d at %+.0f dB against the song (%s%s)." % (
            prompt, start // 60, start % 60, end // 60, end % 60, level, ENGINES[engine]["name"],
            ", transposed %+d semitones to fit the song" % tuned["shift"] if tuned["shift"] else "")
        info = {"prompt": prompt, "engine": engine, "start": round(start, 2), "end": round(end, 2), "level_db": level,
                "seed": seed, "key": key, "tuning": tuned, "generated_seconds": round(gen_len, 1),
                "follows_chords": bool(opts.get("pianoroll_file"))}
        new = _derive(job, sid, pm, out, "layer", "layer", note, {
            "tools_used": _tools_used(pm, ENGINES[engine]["key"]), "meters": meters, "layer": info})
    finally:
        shutil.rmtree(work, ignore_errors=True)
    job.result = {"song": new, "layer": info}


# -------------------------------------------------------------------------------------- lab hooks

JOBS = {"kit": job_kit, "groove": job_groove, "candy": job_candy, "layer": job_layer}
GET = {"kits": get_kits, "templates": get_templates}
POST = {"kit-delete": post_kit_delete}
FILES = {"kits": KITS}


def CAPS():
    models = {k: {"name": e["name"], "installed": os.path.exists(e["path"]), "package": e["package"], "used_for": e["used_for"]}
              for k, e in ENGINES.items()}
    return {"installed": models["sfx"]["installed"], "models": models, "license": LICENSE,
            "pieces": DEFAULT_PIECES, "candy_kinds": list(CANDY), "layer_engines": ["auto"] + sorted(ENGINES),
            "works_without_models": ["groove with the synth kit", "candy with source=synth"],
            "defaults": {"takes": 4, "variants": 3, "humanize": 5.0, "density": 2, "candy_level_db": -6.0, "layer_level_db": -14.0,
                         "keep": ["vocals", "guitar", "piano", "other"]}}
