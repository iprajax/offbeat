"""Numeric helpers for the Edit lab (numpy; run through uv, never imported by the server).

  uv run --python 3.12 --with numpy python tools/edit_dsp.py <command> ...

analyze  in.f32 out.json --sr 22050 [--bpm-hint 100] [--beats-per-bar 4] [--sections 0,22.6,...] [--low low.f32]
         Mono raw float32. Onset envelope (log spectral flux), tempo (autocorrelation with a soft prior around the
         hint), beats (dynamic-programming tracker), downbeats (bar phase from low-band onsets, chord changes and the
         given section starts), chroma + key (Krumhansl-Kessler), and the onset envelope itself (for alignment).
splice   in.f32 out.f32 --sr 48000 --ch 2 --plan plan.json
         plan {"segments": [[t0, t1], ...], "xfade": s, "fade_out": s}: concatenate source spans; each seam is an
         equal-power crossfade over the `xfade` seconds *before* the incoming span's start (so the new section's
         downbeat lands at full level); optional fade-out over the last `fade_out` seconds.
levels   in.f32 out.json --sr 48000 --ch 2 --times 12.3,40.1 [--win 0.4]
         RMS (dB) in the window just before and just after each time, plus the median bar-to-bar step for scale.
select   out.f32 --sr 48000 --ch 1 --plan plan.json
         plan {"hop": 0.02, "copies": ["a.f32", ...], "index": [i or -1 per frame], "ramp": 0.03}: per frame take
         copy i (or silence), with raised-cosine ramps at every switch. Writes mono float32.
place    out.f32 --sr 48000 --plan plan.json
         plan {"length": s, "items": [{"file", "ch", "at", "gain_db", "pan" (-1..1), "delay_ms"}]}: sums mono or
         stereo raw files into one stereo float32 bus at the given offsets (constant-power pan for mono items).
chroma   in.f32 out.json --sr 22050   (chroma + key only, for quick checks)
seamcheck in.f32 out.json --sr 22050 --bpm 100 (--times 12.3,40.1 | --spans 0:5.6,17.6:53.6)
         Beat phase of each span between the given times (or of each given span), kick-band onsets, period from
         --bpm, relative to the longest span. Run it on the cut output (seams) and on the source (the kept source
         spans): the per-span difference is the phase slip the cut introduced (0 = the cut kept the beat).
         --absolute 1 adds phase_ms per span (beat phase measured from t = 0), to compare two files on one clock.
"""
import json, math, sys

import numpy as np

KK_MAJOR = np.array((6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88))
KK_MINOR = np.array((6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17))
NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]


def read_raw(path, ch=1):
    x = np.fromfile(path, dtype="<f4")
    if ch > 1:
        x = x[: len(x) // ch * ch].reshape(-1, ch)
    return x


def stft_mag(x, n, hop):
    if len(x) < n:
        x = np.concatenate([x, np.zeros(n - len(x), np.float32)])
    frames = 1 + (len(x) - n) // hop
    win = np.hanning(n).astype(np.float32)
    out = np.empty((frames, n // 2 + 1), np.float32)
    blk = 512
    for s in range(0, frames, blk):
        idx = (np.arange(s, min(frames, s + blk))[:, None] * hop) + np.arange(n)[None, :]
        out[s:s + blk] = np.abs(np.fft.rfft(x[idx] * win, axis=1))
    return out


# ----------------------------------------------------------------------------------------------- onsets and beats

def onset_env(x, sr, hop=256, n=2048, fmax=None):
    """Log-magnitude spectral flux, 40 log-spaced bands, mean-removed and normalised. Returns (env, fps)."""
    m = stft_mag(x, n, hop)
    freqs = np.fft.rfftfreq(n, 1.0 / sr)
    hi = min(sr / 2.0, fmax or 8000.0)
    edges = np.geomspace(30.0, hi, 41)
    bands = np.zeros((m.shape[0], 40), np.float32)
    for b in range(40):
        sel = (freqs >= edges[b]) & (freqs < edges[b + 1])
        if sel.any():
            bands[:, b] = m[:, sel].mean(axis=1)
    lb = np.log1p(1000.0 * bands)
    flux = np.maximum(0.0, np.diff(lb, axis=0)).sum(axis=1)
    flux = np.concatenate([[0.0], flux])
    # remove the slow trend (local mean over ~1 s) so crescendos do not read as onsets
    k = max(3, int(sr / hop))
    trend = np.convolve(flux, np.ones(k) / k, mode="same")
    env = np.maximum(0.0, flux - trend)
    sd = env.std() or 1.0
    # frame i covers samples [i*hop, i*hop+n). The flux peak trails a transient: calibrated on noise-burst clicks
    # (n=2048, hop=256, 22.05 kHz) the onset sits at i*hop/sr + n/2/sr + 33 ms (residual error < 2 ms)
    return (env / sd).astype(np.float64), sr / float(hop), n / 2.0 / sr + 0.033 * (n / 2048.0)


def tempo(env, fps, hint=None, lo=60.0, hi=200.0):
    """Autocorrelation tempo with a log-normal prior (centre = hint or 110 BPM, sd 0.5 octave without a hint)."""
    e = env - env.mean()
    ac = np.correlate(e, e, mode="full")[len(e) - 1:]
    ac /= ac[0] or 1.0
    bpms = np.arange(lo, hi + 0.001, 0.05)
    lags = 60.0 * fps / bpms
    score = np.interp(lags, np.arange(len(ac)), ac)
    # add the 2x and 0.5x lags (metrical support)
    score2 = score + 0.5 * np.interp(lags * 2, np.arange(len(ac)), ac) + 0.25 * np.interp(lags / 2, np.arange(len(ac)), ac)
    centre, sd = (hint, 0.18) if hint else (110.0, 0.5)
    prior = np.exp(-0.5 * (np.log2(bpms / centre) / sd) ** 2)
    total = score2 * prior
    i = int(np.argmax(total))
    cands = []
    order = np.argsort(-score2)
    for j in order:
        b = float(bpms[j])
        if all(abs(b - c) > 1.5 for c in cands):
            cands.append(round(b, 2))
        if len(cands) >= 5:
            break
    return float(bpms[i]), cands


def track_beats(env, fps, bpm, tightness=120.0):
    """Ellis (2007) dynamic-programming beat tracker on the onset envelope. Returns beat frame indices (float)."""
    period = 60.0 * fps / bpm
    n = len(env)
    # smooth the envelope with a Gaussian of ~1/32 beat
    g = np.exp(-0.5 * (np.arange(-int(period), int(period) + 1) / (period / 32.0)) ** 2)
    local = np.convolve(env, g, mode="same")
    score = local.copy()
    back = -np.ones(n, np.int64)
    lo_w, hi_w = int(round(-2 * period)), int(round(-period / 2))
    offs = np.arange(lo_w, hi_w + 1)
    pen = -tightness * (np.log(-offs / period) ** 2)
    for i in range(n):
        cand = i + offs
        ok = cand >= 0
        if not ok.any():
            continue
        c = cand[ok]
        v = score[c] + pen[ok]
        j = int(np.argmax(v))
        if v[j] > 0:
            score[i] = local[i] + v[j]
            back[i] = c[j]
    # start from the best score in the last beat period
    tail = np.arange(max(0, n - int(period) - 1), n)
    i = int(tail[np.argmax(score[tail])])
    beats = []
    while i >= 0:
        beats.append(i)
        i = int(back[i])
    beats = np.array(beats[::-1], np.float64)
    # refine each beat to the local onset peak within +-1/8 beat (parabolic interpolation)
    out = []
    w = max(1, int(period / 8))
    for b in beats.astype(int):
        a, z = max(1, b - w), min(n - 2, b + w)
        if z <= a:
            out.append(float(b))
            continue
        k = a + int(np.argmax(local[a:z + 1]))
        y0, y1, y2 = local[k - 1], local[k], local[k + 1]
        den = y0 - 2 * y1 + y2
        out.append(float(k + (0.5 * (y0 - y2) / den if den else 0.0)))
    return np.array(out)


def chroma(x, sr, n=8192, hop=2048):
    """12-bin chroma over time (rows = frames) from 55 Hz-2 kHz spectral peaks, log-compressed."""
    m = stft_mag(x, n, hop)
    freqs = np.fft.rfftfreq(n, 1.0 / sr)
    sel = (freqs >= 55.0) & (freqs <= 2000.0)
    f = freqs[sel]
    pc = (np.round(12 * np.log2(f / 440.0)) + 9) % 12
    mm = np.log1p(100.0 * m[:, sel] / (m.max() or 1.0))
    c = np.zeros((m.shape[0], 12))
    for k in range(12):
        c[:, k] = mm[:, pc == k].sum(axis=1)
    return c, sr / float(hop)


def key_of(profile):
    """Krumhansl-Kessler correlation over 24 keys. Returns ranked [{key, tonic, mode, r}]."""
    p = np.asarray(profile, np.float64)
    rows = []
    for t in range(12):
        rot = np.roll(p, -t)
        for mode, prof in (("major", KK_MAJOR), ("minor", KK_MINOR)):
            r = float(np.corrcoef(rot, prof)[0, 1]) if rot.std() > 0 else 0.0
            rows.append({"key": "%s %s" % (NAMES[t], mode), "tonic": t, "mode": mode, "r": round(r, 3)})
    rows.sort(key=lambda d: -d["r"])
    return rows


def grid_beats(env, fps, bpm, t0, drift=True):
    """Constant-tempo beat grid fitted to the onset envelope (period and phase), then nudged per 8-beat window by at
    most 8% of a beat toward the onsets. Generated songs are rendered at a fixed score tempo, where this is steadier
    than a free tracker (which slipped a beat in a sparse passage on the test song). Returns beat times (s)."""
    g = np.exp(-0.5 * (np.arange(-8, 9) / 2.0) ** 2)
    local = np.convolve(env, g / g.sum(), mode="same")
    n = len(local)
    idx = np.arange(n)

    def fit(period, phase):
        k = np.arange(phase, n - 1, period)
        return float(np.interp(k, idx, local).mean()) if len(k) else 0.0
    best = (-1.0, None, None)
    for b in np.arange(bpm * 0.985, bpm * 1.015, 0.02):
        period = 60.0 * fps / b
        for phase in np.arange(0.0, period, 0.5):
            v = fit(period, phase)
            if v > best[0]:
                best = (v, period, phase)
    _, period, phase = best
    k = np.arange(phase, n - 1, period)
    if drift and len(k) > 16:
        shifts = []
        for w in range(0, len(k), 8):
            seg = k[w:w + 8]
            opts = np.arange(-0.08, 0.0801, 0.01) * period
            vals = [float(np.interp(seg + o, idx, local).mean()) for o in opts]
            shifts.append(float(opts[int(np.argmax(vals))]))
        sh = np.array(shifts)
        sm = np.array([np.median(sh[max(0, i - 1):i + 2]) for i in range(len(sh))])
        k = k + np.repeat(sm, 8)[:len(k)]
    return k / fps + t0, 60.0 * fps / period


def analyze(x, sr, hint=None, bpb=4, sections=(), low=None):
    env, fps, t0 = onset_env(x, sr)
    bpm0, cands = tempo(env, fps, hint)
    bt, bpm = grid_beats(env, fps, bpm0, t0)
    ibi = np.diff(bt)
    # agreement with a free (dynamic-programming) tracker: low values mean the tempo drifts or the grid is off
    free = track_beats(env, fps, bpm0) / fps + t0
    agree = float(np.mean([np.min(np.abs(bt - f)) < 0.05 for f in free])) if len(free) else 0.0
    # bar phase: low-band onsets + chroma change + closeness of section starts to bar lines (sections dominate: in a
    # generated song they come from the score's own bar lines)
    lenv = onset_env(low, sr, fmax=150.0)[0] if low is not None else onset_env(x, sr, fmax=150.0)[0]
    ch, cfps = chroma(x, sr)
    cn = ch / (np.linalg.norm(ch, axis=1, keepdims=True) + 1e-9)
    novelty = np.concatenate([[0.0], 1.0 - (cn[1:] * cn[:-1]).sum(axis=1)])

    def at(series, rate, t):
        i = np.clip(np.round(t * rate).astype(int), 0, len(series) - 1)
        return series[i]
    phase_score = []
    for ph in range(bpb):
        sel = bt[ph::bpb]
        s = at(lenv, fps, sel).mean() / (lenv.mean() + 1e-9) + 2.0 * at(novelty, cfps, sel).mean() / (novelty.mean() + 1e-9)
        sec = 0.0
        for st in sections:
            if st <= 0.5 or not len(sel):
                continue
            d = np.min(np.abs(sel - st))
            sec += 1.0 if d < 0.3 * 60.0 / bpm else 0.0
        phase_score.append(float(s + 3.0 * sec))
    ph = int(np.argmax(phase_score))
    downbeats = bt[ph::bpb]
    prof = ch.sum(axis=0)
    keys = key_of(prof)
    # onset envelope resampled to 100 fps for alignment work
    tt = np.arange(0, len(env) / fps, 0.01)
    env100 = np.interp(tt, np.arange(len(env)) / fps + t0, env)
    return {"bpm": round(float(bpm), 2), "bpm_autocorr": round(bpm0, 2), "tempo_candidates": cands,
            "beats": [round(float(b), 3) for b in bt], "downbeats": [round(float(b), 3) for b in downbeats],
            "bar_phase": ph, "phase_scores": [round(v, 2) for v in phase_score], "beats_per_bar": bpb,
            "ibi_cv": round(float(np.std(ibi) / np.mean(ibi)), 4) if len(ibi) > 4 else None,
            "tracker_agree": round(agree, 3),
            "chroma": [round(float(v), 4) for v in prof / (prof.sum() or 1.0)], "key": keys[0]["key"],
            "key_candidates": keys[:4], "onset100": [round(float(v), 3) for v in env100],
            "duration": round(len(x) / float(sr), 3)}


# ----------------------------------------------------------------------------------------------- splicing

def splice(x, sr, segments, xfade, fade_out=0.0):
    """x: (n, ch). Equal-power crossfade of `xfade` s before each incoming segment's start."""
    ch = x.shape[1]
    xf = int(round(xfade * sr))
    out = []
    total = 0
    seams = []
    for k, (a, b) in enumerate(segments):
        ia, ib = int(round(a * sr)), int(round(b * sr))
        ia, ib = max(0, min(len(x), ia)), max(0, min(len(x), ib))
        if k == 0 or xf <= 0:
            out.append(x[ia:ib].copy())
            if k:
                seams.append(total / float(sr))
            total += ib - ia
            continue
        # incoming: take xf samples before ia as the fade-in region
        pre = x[max(0, ia - xf):ia]
        n = len(pre)
        prev = out[-1]
        n = min(n, len(prev))
        t = (np.arange(n) + 0.5) / max(1, n)
        fin = np.sin(0.5 * np.pi * t)[:, None]
        fout = np.cos(0.5 * np.pi * t)[:, None]
        if n:
            prev[-n:] = prev[-n:] * fout + pre[len(pre) - n:] * fin
        seams.append(total / float(sr))
        out.append(x[ia:ib].copy())
        total += ib - ia
    y = np.concatenate(out, axis=0) if out else np.zeros((0, ch), np.float32)
    if fade_out > 0 and len(y):
        n = min(len(y), int(fade_out * sr))
        t = np.arange(n) / float(max(1, n))
        y[-n:] *= (np.cos(0.5 * np.pi * t) ** 2)[:, None]       # smooth to silence
    return y.astype(np.float32), seams


def rms_db(seg):
    v = float(np.sqrt(np.mean(seg.astype(np.float64) ** 2))) if len(seg) else 0.0
    return round(20 * math.log10(v), 2) if v > 1e-9 else -120.0


def levels(x, sr, times, win=0.4):
    m = x.mean(axis=1) if x.ndim > 1 else x
    w = int(win * sr)
    rows = []
    for t in times:
        i = int(round(t * sr))
        rows.append({"t": round(t, 3), "before_db": rms_db(m[max(0, i - w):i]), "after_db": rms_db(m[i:i + w])})
        rows[-1]["step_db"] = round(rows[-1]["after_db"] - rows[-1]["before_db"], 2)
    # typical step between neighbouring windows across the whole file, for scale
    steps = []
    for i in range(w, len(m) - w, w):
        steps.append(abs(rms_db(m[i:i + w]) - rms_db(m[i - w:i])))
    return {"seams": rows, "typical_step_db": round(float(np.median(steps)), 2) if steps else None,
            "p90_step_db": round(float(np.percentile(steps, 90)), 2) if steps else None}


# ----------------------------------------------------------------------------------------------- harmony helpers

def select(plan, sr):
    hop = float(plan.get("hop", 0.02))
    copies = [read_raw(p, 1) for p in plan["copies"]]
    n = max(len(c) for c in copies) if copies else 0
    idx = np.asarray(plan["index"], np.int64)
    ramp = max(1, int(float(plan.get("ramp", 0.03)) * sr))
    out = np.zeros(n, np.float32)
    t = np.arange(n) / float(sr)
    fi = np.clip((t / hop).astype(np.int64), 0, len(idx) - 1) if len(idx) else np.zeros(n, np.int64)
    sample_idx = idx[fi] if len(idx) else -np.ones(n, np.int64)
    sample_idx[t / hop >= len(idx)] = -1
    k = np.hanning(2 * ramp + 1)
    k /= k.sum()
    for c, x in enumerate(copies):
        on = np.concatenate([[False], sample_idx == c, [False]]).astype(np.int8)
        turns = np.zeros(n + 2 * ramp + 1)
        for i in np.flatnonzero(np.diff(on)):                     # smooth gate: a raised-cosine ramp at every switch
            turns[i:i + 2 * ramp + 1] += k if on[i + 1] else -k
        g = np.cumsum(turns)[ramp:ramp + n].astype(np.float32)
        m = min(len(x), n)
        out[:m] += x[:m] * g[:m]
    return out


def place(plan, sr):
    n = int(round(float(plan["length"]) * sr))
    out = np.zeros((n, 2), np.float32)
    for it in plan["items"]:
        x = read_raw(it["file"], int(it.get("ch", 1)))
        if x.ndim == 1:
            pan = max(-1.0, min(1.0, float(it.get("pan", 0.0))))
            a = (pan + 1) * math.pi / 4
            x = np.stack([x * math.cos(a), x * math.sin(a)], axis=1)
        g = 10 ** (float(it.get("gain_db", 0.0)) / 20.0)
        at = int(round((float(it.get("at", 0.0)) + float(it.get("delay_ms", 0.0)) / 1000.0) * sr))
        src0 = max(0, -at)
        dst0 = max(0, at)
        m = min(len(x) - src0, n - dst0)
        if m > 0:
            out[dst0:dst0 + m] += x[src0:src0 + m] * g
    return out


def local_phase(local, fps, period, a, b):
    """Best phase (frames, 0..period) of a fixed-period comb over local[a:b], and its contrast (peak / mean)."""
    idx = np.arange(len(local))
    vals = []
    phases = np.arange(0.0, period, 0.25)
    for ph in phases:
        k = np.arange(a + ((ph - a) % period), b, period)
        vals.append(float(np.interp(k, idx, local).mean()) if len(k) else 0.0)
    vals = np.array(vals)
    i = int(np.argmax(vals))
    return float(phases[i]), float(vals[i] / (vals.mean() + 1e-9))


def seamcheck(x, sr, bpm, times, fmax=150.0, spans=None, absolute=False):
    """Beat phase of each span between seams (whole span, kick-band onsets) relative to the first span. A cut that
    keeps the beat leaves every span on the same grid (offsets near 0); a slipped cut shows up as a constant offset
    from that seam on. Short windows were too noisy on syncopated grooves, so every span is fitted as a whole."""
    env, fps, t0 = onset_env(x, sr, fmax=fmax)
    g = np.exp(-0.5 * (np.arange(-8, 9) / 1.5) ** 2)
    local = np.convolve(env, g / g.sum(), mode="same")
    period = 60.0 * fps / bpm
    edges = [0.0] + list(times) + [len(x) / float(sr)]
    spans = spans or list(zip(edges[:-1], edges[1:]))
    rows = []
    longest = max(range(len(spans)), key=lambda i: spans[i][1] - spans[i][0])
    order = [longest] + [i for i in range(len(spans)) if i != longest]
    rows = [None] * len(spans)
    ref = None
    for i in order:
        a_t, b_t = spans[i]
        a = max(0, int(round((a_t - t0) * fps)) + 4)
        b = min(len(local), int(round((b_t - t0) * fps)) - 4)
        if b - a < period * 4:
            rows[i] = {"t0": round(a_t, 3), "t1": round(b_t, 3), "offset_ms": None, "contrast": None}
            continue
        ph, c = local_phase(local, fps, period, a, b)
        if ref is None:
            ref = 0.0 if absolute else ph
        off = ((ph - ref + period / 2) % period) - period / 2
        rows[i] = {"t0": round(a_t, 3), "t1": round(b_t, 3), "offset_ms": round(1000 * off / fps, 1),
                   "contrast": round(c, 2)}
        if absolute:   # phase of the beat comb from t = 0, in ms (0..period)
            rows[i]["phase_ms"] = round(1000 * ((ph / fps + t0) % (period / fps)), 1)
    return {"bpm": bpm, "reference_span": longest, "spans": rows}


# ----------------------------------------------------------------------------------------------- CLI

def main(argv):
    if len(argv) < 3:
        raise SystemExit(__doc__)
    cmd = argv[1]
    if cmd in ("select", "place"):
        dst = argv[2]
        opts = dict(zip(argv[3::2], argv[4::2]))
        sr = int(opts.get("--sr", 48000))
        with open(opts["--plan"]) as f:
            plan = json.load(f)
        y = select(plan, sr) if cmd == "select" else place(plan, sr)
        y.astype("<f4").tofile(dst)
        peak = float(np.max(np.abs(y))) if y.size else 0.0
        print(json.dumps({"samples": int(len(y)), "peak_db": round(20 * math.log10(peak), 2) if peak > 0 else -120.0}))
        return
    src, dst = argv[2], argv[3]
    opts = dict(zip(argv[4::2], argv[5::2]))
    sr = int(opts.get("--sr", 22050))
    ch = int(opts.get("--ch", 1))
    if cmd in ("analyze", "chroma"):
        x = read_raw(src, 1)
        if cmd == "chroma":
            c, _ = chroma(x, sr)
            prof = c.sum(axis=0)
            keys = key_of(prof)
            res = {"chroma": [round(float(v), 4) for v in prof / (prof.sum() or 1.0)], "key": keys[0]["key"],
                   "key_candidates": keys[:4]}
        else:
            hint = float(opts["--bpm-hint"]) if opts.get("--bpm-hint") else None
            secs = [float(v) for v in opts.get("--sections", "").split(",") if v.strip()]
            low = read_raw(opts["--low"], 1) if opts.get("--low") else None
            res = analyze(x, sr, hint, int(opts.get("--beats-per-bar", 4)), secs, low)
        with open(dst, "w") as f:
            json.dump(res, f)
        print(json.dumps({k: res[k] for k in ("key", "bpm") if k in res}))
    elif cmd == "splice":
        with open(opts["--plan"]) as f:
            plan = json.load(f)
        x = read_raw(src, ch)
        if x.ndim == 1:
            x = x[:, None]
        y, seams = splice(x, sr, plan["segments"], float(plan.get("xfade", 0.0)), float(plan.get("fade_out", 0.0)))
        y.astype("<f4").tofile(dst)
        print(json.dumps({"seconds": round(len(y) / float(sr), 3), "seams": [round(s, 3) for s in seams]}))
    elif cmd == "seamcheck":
        x = read_raw(src, 1)
        times = [float(v) for v in opts.get("--times", "").split(",") if v.strip()]
        spans = [tuple(float(v) for v in sp.split(":")) for sp in opts.get("--spans", "").split(",") if sp.strip()]
        res = seamcheck(x, sr, float(opts["--bpm"]), times, spans=spans or None, absolute=bool(opts.get("--absolute")))
        with open(dst, "w") as f:
            json.dump(res, f)
        print(json.dumps(res))
    elif cmd == "levels":
        x = read_raw(src, ch)
        times = [float(v) for v in opts.get("--times", "").split(",") if v.strip()]
        res = levels(x, sr, times, float(opts.get("--win", 0.4)))
        with open(dst, "w") as f:
            json.dump(res, f)
        print(json.dumps(res))
    else:
        raise SystemExit("unknown command " + cmd)


if __name__ == "__main__":
    main(sys.argv)
