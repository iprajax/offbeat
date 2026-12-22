"""Song insight features (numpy): beats, beat-synchronous chroma + timbre, self-similarity, novelty, sections with
A/B/C labels, chords from chroma templates, key, a compact "sounds like" vector and a chroma fingerprint.
Run through uv (lab/insight.py does this):
  uv run --python 3.12 --with numpy python tools/insight_features.py analyze <spec.json>
      spec: {"songs": [{"wav": path, "out": path, "bpm_hint": float|null, "beats_per_bar": 4}]}
  uv run --python 3.12 --with numpy python tools/insight_features.py levels <spec.json>
      spec: {"wavs": {name: path}, "window": s, "hop": s, "out": path} -> {name: [RMS dB per window]}
  uv run --python 3.12 --with numpy python tools/insight_features.py map <in.json> <out.json>
      in: {"ids": [...], "X": [[...], ...]} -> out: {"ids", "xy": [[x, y]], "explained": [r1, r2]}
Each analysed song is written as one JSON file (shape in docs/lab/insight.md). Stdout: one JSON line per song."""
import json, math, shutil, subprocess, sys, time

import numpy as np

VERSION = 4
SR = 22050
HOP = 512
NFFT = 4096
FFMPEG = shutil.which("ffmpeg") or "/opt/homebrew/bin/ffmpeg"
FPS = SR / float(HOP)
BANDS = [(20, 60), (60, 250), (250, 500), (500, 2000), (2000, 6000), (6000, 14000)]   # audiolab bands (Air is above SR/2)
NAMES = ["C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B"]
# Krumhansl-Kessler key profiles
KK_MAJ = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
KK_MIN = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])


def load(path):
    raw = subprocess.run([FFMPEG, "-v", "error", "-i", path, "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"],
                         capture_output=True).stdout
    x = np.frombuffer(raw, dtype=np.float32).astype(np.float64)
    if x.size < SR:
        raise ValueError("audio too short or unreadable: %s" % path)
    return x


def sum_wavs(paths, n):
    acc = np.zeros(n)
    for p in paths:
        y = load(p)[:n]
        acc[:len(y)] += y
    return acc


def mel_fb(n_mels=64, fmin=30.0, fmax=11000.0):
    def hz2mel(f):
        return 2595.0 * np.log10(1.0 + f / 700.0)

    def mel2hz(m):
        return 700.0 * (10 ** (m / 2595.0) - 1.0)
    freqs = np.arange(NFFT // 2 + 1) * SR / float(NFFT)
    pts = mel2hz(np.linspace(hz2mel(fmin), hz2mel(fmax), n_mels + 2))
    fb = np.zeros((NFFT // 2 + 1, n_mels))
    for i in range(n_mels):
        lo, c, hi = pts[i], pts[i + 1], pts[i + 2]
        up = (freqs - lo) / max(1e-9, c - lo)
        dn = (hi - freqs) / max(1e-9, hi - c)
        fb[:, i] = np.maximum(0, np.minimum(up, dn))
    fb /= np.maximum(1e-9, fb.sum(0, keepdims=True))
    return fb


def pitch_map(lo=65.0, hi=4200.0):
    """FFT bin -> 120 fine pitch-class bins (10 cents)."""
    freqs = np.arange(NFFT // 2 + 1) * SR / float(NFFT)
    m = np.zeros((NFFT // 2 + 1, 120))
    for k, f in enumerate(freqs):
        if lo <= f <= hi:
            p = 69 + 12 * math.log2(f / 440.0)
            m[k, int(round(p * 10)) % 120] = 1.0
    return m


def frames_features(x, chroma_lo=65.0):
    """One STFT pass (in chunks): log-mel, fine chroma, bass chroma, band powers, centroid, rms."""
    win = np.hanning(NFFT)
    pad = np.concatenate([np.zeros(NFFT // 2), x, np.zeros(NFFT // 2)])
    n = 1 + (len(pad) - NFFT) // HOP
    fb = mel_fb()
    pm = pitch_map(chroma_lo)
    pmb = pitch_map(32.0, 260.0)
    freqs = np.arange(NFFT // 2 + 1) * SR / float(NFFT)
    bmask = [(freqs >= lo) & (freqs < hi) for lo, hi in BANDS]
    out = {"mel": [], "c120": [], "bass": [], "bands": [], "cent": [], "rms": []}
    for s in range(0, n, 2048):
        idx = np.arange(s, min(n, s + 2048))
        fr = np.stack([pad[i * HOP:i * HOP + NFFT] for i in idx]) * win
        mag = np.abs(np.fft.rfft(fr, axis=1))
        pw = mag ** 2
        out["mel"].append(np.log(1e-6 + pw @ fb))
        out["c120"].append(mag @ pm)
        out["bass"].append(mag @ pmb)
        out["bands"].append(np.stack([pw[:, m].sum(1) for m in bmask], 1))
        tot = pw.sum(1) + 1e-12
        out["cent"].append((pw * freqs).sum(1) / tot)
        out["rms"].append(np.sqrt(np.mean(fr ** 2, 1) / np.mean(win ** 2)))
    return {k: np.concatenate(v, 0) for k, v in out.items()}


def fold_chroma(c120):
    """Estimate the tuning (10-cent steps) from the fine histogram, then fold to 12 pitch classes."""
    h = c120.sum(0).reshape(12, 10).sum(0)
    ang = np.angle(np.sum(h * np.exp(2j * np.pi * np.arange(10) / 10.0)))
    shift = int(round(ang / (2 * np.pi) * 10))           # -5..5 tenths of a semitone
    rolled = np.roll(c120, -shift, axis=1)
    # bins j-5..j+4 around each semitone centre j*10
    rolled = np.roll(rolled, 5, axis=1)
    return rolled.reshape(len(c120), 12, 10).sum(2), shift * 10


def onset_env(mel):
    d = np.diff(mel, axis=0)
    o = np.concatenate([[0.0], np.maximum(0, d).mean(1)])
    k = int(FPS)                                         # remove a 1 s moving average
    ma = np.convolve(o, np.ones(k) / k, mode="same")
    o = np.maximum(0, o - ma)
    return o / (o.std() + 1e-9)


def tempo(o, hint=None):
    n = len(o)
    oc = o - o.mean()
    ac = np.correlate(oc, oc, mode="full")[n - 1:]
    ac /= ac[0] + 1e-9

    def at(lag):
        i = int(lag)
        f = lag - i
        return ac[i] * (1 - f) + ac[i + 1] * f if i + 1 < len(ac) else 0.0
    cands = []
    for b4 in range(60 * 4, 200 * 4 + 1):
        b = b4 / 4.0
        lag = 60.0 * FPS / b
        s = at(lag) + 0.5 * at(2 * lag) + 0.25 * at(4 * lag)
        cands.append((s, b))
    best = max(cands)
    if hint:
        near = [c for c in cands if abs(math.log(c[1] / hint)) < 0.04]
        oct_ = [c for c in cands if any(abs(math.log(c[1] / (hint * m))) < 0.04 for m in (0.5, 2.0))]
        pick = max(near) if near else (max(oct_) if oct_ else best)
    else:
        prior = [(s * math.exp(-0.5 * (math.log2(b / 120.0) / 0.9) ** 2), b) for s, b in cands]
        pick = max(prior)
    scores = sorted(cands, reverse=True)
    clarity = float(max(0.0, pick[0]) / 1.75)
    return pick[1], clarity, [b for _, b in scores[:5]]


def track_beats(o, bpm, tight=100.0):
    """Dynamic-programming beat tracker (Ellis 2007)."""
    period = 60.0 * FPS / bpm
    n = len(o)
    loc = o / (o.max() + 1e-9)
    cum = np.zeros(n)
    back = -np.ones(n, dtype=int)
    lo, hi = int(round(period * 0.5)), int(round(period * 2))
    lags = np.arange(lo, hi + 1)
    pen = -tight * np.log(lags / period) ** 2
    for i in range(n):
        prev = i - lags
        ok = prev >= 0
        if ok.any():
            cand = cum[prev[ok]] + pen[ok]
            j = int(np.argmax(cand))
            cum[i] = loc[i] + cand[j]
            back[i] = prev[ok][j]
        else:
            cum[i] = loc[i]
    # end at the best score in the last period
    tail = np.arange(max(0, n - int(period)), n)
    i = int(tail[np.argmax(cum[tail])])
    beats = []
    while i >= 0:
        beats.append(i)
        i = back[i]
    beats = np.array(beats[::-1])
    # extend back to the start at the same period
    while beats[0] - period > 0:
        beats = np.concatenate([[int(round(beats[0] - period))], beats])
    return beats


def sync(feat, beats, n):
    edges = list(beats) + [n]
    return np.stack([feat[edges[i]:max(edges[i] + 1, edges[i + 1])].mean(0) for i in range(len(beats))])


def l2(x):
    return x / (np.linalg.norm(x, axis=1, keepdims=True) + 1e-9)


def stack(x, k, center=True):
    """Each row joined with its neighbours over k beats (centred on the beat, so changes are not seen early)."""
    n = len(x)
    off = -(k // 2) if center else 0
    return np.concatenate([x[np.clip(np.arange(n) + j + off, 0, n - 1)] for j in range(k)], 1)


def rank01(m):
    flat = m.ravel()
    order = np.argsort(flat, kind="stable")
    r = np.empty(len(flat))
    r[order] = np.arange(len(flat))
    return (r / max(1, len(flat) - 1)).reshape(m.shape)


def checker_novelty(S, L):
    n = len(S)
    g = np.exp(-0.5 * (np.arange(-L, L) + 0.5) ** 2 / (0.5 * L) ** 2)
    k = np.outer(g, g) * np.outer(np.sign(np.arange(-L, L) + 0.5), np.sign(np.arange(-L, L) + 0.5))
    P = np.pad(S, L, mode="edge")
    nov = np.array([np.sum(P[i:i + 2 * L, i:i + 2 * L] * k) for i in range(n)])
    nov = np.maximum(0, nov)
    return nov / (nov.max() + 1e-9)


def downbeat_phase(chroma_b, low_b, bpb):
    n = len(chroma_b)
    ch = l2(chroma_b)
    d = np.zeros(n)
    for b in range(2, n - 2):
        a, c = ch[b - 2:b].mean(0), ch[b:b + 2].mean(0)
        d[b] = 1 - float(a @ c / (np.linalg.norm(a) * np.linalg.norm(c) + 1e-9))
    lo = np.concatenate([[0], np.maximum(0, np.diff(low_b))])
    sc = []
    for ph in range(bpb):
        sel = np.arange(ph, n, bpb)
        sc.append(d[sel].mean() / (d.mean() + 1e-9) + 0.5 * lo[sel].mean() / (lo.mean() + 1e-9))
    return int(np.argmax(sc)), [round(float(s), 3) for s in sc]


def pick_peaks(nov, min_gap, thr):
    peaks = []
    for i in range(1, len(nov) - 1):
        lo, hi = max(0, i - min_gap // 2), min(len(nov), i + min_gap // 2 + 1)
        if nov[i] >= thr and nov[i] == nov[lo:hi].max():
            peaks.append(i)
    # enforce the gap, keeping the stronger peak
    keep = []
    for p in sorted(peaks, key=lambda p: -nov[p]):
        if all(abs(p - q) >= min_gap for q in keep):
            keep.append(p)
    return sorted(keep)


def seg_similarity(R, segs, shift=2):
    """Mean of the rank-normalised SSM along the aligned diagonal of two segments (best of a few small shifts)."""
    k = len(segs)
    M = np.eye(k)
    n = len(R)
    for i in range(k):
        for j in range(i + 1, k):
            a0, a1 = segs[i]
            b0, b1 = segs[j]
            m = min(a1 - a0, b1 - b0)
            best = 0.0
            for s in range(-shift, shift + 1):
                ia = np.arange(m) + a0
                ib = np.arange(m) + b0 + s
                ok = (ib >= 0) & (ib < n)
                if ok.sum() >= max(2, m // 2):
                    best = max(best, float(R[ia[ok], ib[ok]].mean()))
            M[i, j] = M[j, i] = best
    return M


def label_segments(M, thr):
    labels, reps = [], []
    for i in range(len(M)):
        best, bl = -1.0, None
        for li, members in enumerate(reps):
            s = float(np.mean([M[i, j] for j in members]))
            if s > best:
                best, bl = s, li
        if bl is not None and best >= thr:
            labels.append(bl)
            reps[bl].append(i)
        else:
            labels.append(len(reps))
            reps.append([i])
    return [chr(65 + l) if l < 26 else "Z%d" % l for l in labels]


def chord_templates():
    names, T = [], []
    for r in range(12):
        for q, iv in (("", (0, 4, 7)), ("m", (0, 3, 7))):
            t = np.zeros(12)
            t[[(r + i) % 12 for i in iv]] = [1.0, 0.85, 0.9]
            names.append(NAMES[r] + q)
            T.append(t / np.linalg.norm(t))
    return names, np.array(T)


def chords_from_chroma(chroma_b, bass_b, energy_b, change_pen=0.18, key=None, key_prior=0.0):
    names, T = chord_templates()
    C = l2(np.maximum(chroma_b, 0) ** 1.5)
    B = l2(bass_b)
    roots = np.array([i // 2 for i in range(len(names))])
    em = C @ T.T + 0.25 * B[:, roots]
    if key is not None and key_prior:
        # a nudge toward triads of the song's key: decides open fifths (no third) the musical way
        tonic, mode = key
        scale = {(tonic + i) % 12 for i in ([0, 2, 4, 5, 7, 9, 11] if mode == "major" else [0, 2, 3, 5, 7, 8, 10])}
        if mode == "minor":
            scale_v = scale | {(tonic + 11) % 12}
        for j, t in enumerate(T):
            pcs = set(np.nonzero(t)[0].tolist())
            ok = pcs <= scale or (mode == "minor" and roots[j] == (tonic + 7) % 12 and pcs <= scale_v)
            if ok:
                em[:, j] += key_prior
    quiet = energy_b < (np.median(energy_b) * 0.05)
    em[quiet] = em[quiet] * 0.3
    n, k = em.shape
    cum = em[0].copy()
    back = np.zeros((n, k), dtype=int)
    for t in range(1, n):
        stay = cum
        jump = cum.max() - change_pen
        j = int(cum.argmax())
        better = stay >= jump
        back[t] = np.where(better, np.arange(k), j)
        cum = np.where(better, stay, jump) + em[t]
    path = [int(cum.argmax())]
    for t in range(n - 1, 0, -1):
        path.append(back[t][path[-1]])
    path = path[::-1]
    conf = [float(em[t, path[t]] - np.sort(em[t])[-2] if em[t].argmax() == path[t] else em[t, path[t]] - em[t].max())
            for t in range(n)]
    return [names[p] for p in path], conf


def key_of(chroma_b, weight):
    v = (l2(chroma_b) * weight[:, None]).sum(0)
    if v.std() == 0:                                     # silence has no key: every score is 0, not NaN
        return [(0.0, r, m) for r in range(12) for m in ("major", "minor")]
    out = []
    for r in range(12):
        for mode, prof in (("major", KK_MAJ), ("minor", KK_MIN)):
            out.append((float(np.corrcoef(v, np.roll(prof, r))[0, 1]), r, mode))
    out.sort(reverse=True)
    return out


def analyze(spec):
    t0 = time.time()
    x = load(spec["wav"])
    dur = len(x) / float(SR)
    F = frames_features(x)
    n = len(F["mel"])
    chroma, tuning = fold_chroma(F["c120"])
    bass, _ = fold_chroma(F["bass"])
    o = onset_env(F["mel"])
    bpm, clarity, cands = tempo(o, spec.get("bpm_hint"))
    beats = track_beats(o, bpm)
    beats = beats[beats < n]
    bt = beats / FPS
    bpb = int(spec.get("beats_per_bar") or 4)
    mfcc_full = F["mel"] @ dct_matrix(F["mel"].shape[1], 14)
    ch_b = sync(chroma, beats, n)
    bs_b = sync(bass, beats, n)
    mf_b = sync(mfcc_full, beats, n)
    low_b = sync(F["mel"][:, :8].mean(1, keepdims=True), beats, n)[:, 0]
    en_b = sync(F["rms"][:, None] ** 2, beats, n)[:, 0]
    phase, phase_scores = downbeat_phase(ch_b, low_b, bpb)
    phase_source = "audio"
    grid = spec.get("bar_grid")             # [a downbeat time, bar length] from the written score
    if grid and grid[1] > 0:
        def miss(ph):
            d = [((t - grid[0]) / grid[1]) % 1.0 for t in bt[ph::bpb]]
            return float(np.mean([min(x, 1 - x) for x in d])) if d else 1.0
        cand = min(range(bpb), key=miss)
        if miss(cand) < 0.12:
            phase, phase_source = cand, "score"

    # self-similarity: harmony (chroma) and timbre (MFCC 1-13, z-scored), each stacked over one bar
    Xc = l2(stack(l2(ch_b), bpb, spec.get("center", True)))
    first = 0 if spec.get("energy", True) else 1
    mz = (mf_b[:, first:] - mf_b[:, first:].mean(0)) / (mf_b[:, first:].std(0) + 1e-9)
    Xm = l2(stack(mz, bpb, spec.get("center", True)))
    Sc, Sm = Xc @ Xc.T, Xm @ Xm.T
    wc = float(spec.get("w_chroma", 0.5))
    S = wc * Sc + (1 - wc) * Sm
    R = rank01(S)
    nb = len(beats)
    L = int(spec.get("kernel_beats") or 4 * bpb)
    if spec.get("single_scale"):
        nov = checker_novelty(R, L)
    else:
        nov = 0.5 * checker_novelty(R, L) + 0.5 * checker_novelty(R, max(2, L // 2))
    nov = nov / (nov.max() + 1e-9)
    min_gap = int(spec.get("min_beats") or 4 * bpb)
    thr = float(spec.get("threshold") or max(0.2, np.median(nov) + 0.5 * nov.std()))
    peaks = pick_peaks(nov, min_gap, thr)
    # snap to the nearest downbeat when it is within two beats
    snapped = []
    for p in peaks:
        d = (p - phase) % bpb
        q = p - d if d <= bpb / 2 else p + (bpb - d)
        q = q if abs(q - p) <= 2 and 0 < q < nb and spec.get("snap", True) else p
        if q not in snapped:
            snapped.append(q)
    edge = max(2, min_gap // 2)                          # no sliver sections at the very start or end
    bounds = [0] + sorted(b for b in snapped if edge <= b <= nb - edge) + [nb]
    segs = [(bounds[i], bounds[i + 1]) for i in range(len(bounds) - 1) if bounds[i + 1] > bounds[i]]
    M = seg_similarity(R, segs)
    lab_thr = float(spec.get("label_threshold") or 0.78)
    labels = label_segments(M, lab_thr)

    def bt_at(i):
        return float(bt[i]) if i < nb else dur
    segments = [{"t0": round(bt_at(a) if a else 0.0, 2), "t1": round(bt_at(b), 2), "b0": int(a), "b1": int(b),
                 "label": lab, "bars": round((b - a) / float(bpb), 1),
                 "energy_db": round(10 * math.log10(float(en_b[a:b].mean()) + 1e-12), 1)}
                for (a, b), lab in zip(segs, labels)]

    # downsampled SSM for the UI
    step = int(math.ceil(nb / 200.0))
    m = nb // step
    Rd = R[:m * step, :m * step].reshape(m, step, m, step).mean((1, 3))
    ssm = {"size": int(m), "step_beats": step, "times": [round(float(bt[i * step]), 2) for i in range(m)],
           "data": [[int(round(v * 100)) for v in row] for row in Rd]}

    # chords and key
    hch, hbs = ch_b, bs_b
    if spec.get("harmony_wavs"):                       # chroma from the pitched stems only (no drums, no vocals, no bass:
        hx = sum_wavs(spec["harmony_wavs"], len(x))      # the bass's 5th harmonic reads as a major third)
        H = frames_features(hx, chroma_lo=float(spec.get("chroma_lo", 110.0)))
        hch = sync(fold_chroma(H["c120"])[0], beats, n)
    if spec.get("bass_wav"):
        B = frames_features(sum_wavs([spec["bass_wav"]], len(x)))
        hbs = sync(fold_chroma(B["bass"])[0], beats, n)
    keys = key_of(ch_b, np.sqrt(en_b / (en_b.max() + 1e-12)))
    names, conf = chords_from_chroma(hch, hbs, en_b, float(spec.get("chord_pen", 0.18)), (keys[0][1], keys[0][2]),
                                     float(spec.get("key_prior", 0.04)))
    chords = []
    for i, nm in enumerate(names):
        t1 = bt_at(i + 1)
        if chords and chords[-1][2] == nm:
            chords[-1][1] = round(t1, 2)
            chords[-1][3].append(conf[i])
        else:
            chords.append([round(bt_at(i) if i else 0.0, 2), round(t1, 2), nm, [conf[i]]])
    chords = [[a, b, c, round(float(np.mean(cf)), 3)] for a, b, c, cf in chords]
    # vector for "sounds like"
    bands_db = [10 * math.log10(float(F["bands"][:, i].mean()) + 1e-12) for i in range(len(BANDS))]
    tot = 10 * math.log10(float(F["bands"].sum(1).mean()) + 1e-12)
    rms_db = 20 * math.log10(float(np.sqrt(np.mean(x ** 2))) + 1e-12)
    peaks_o = pick_peaks(o, 3, 1.0)
    vec = {"bpm": round(float(bpm), 2), "pulse_clarity": round(clarity, 3),
           "key": NAMES[keys[0][1]] + ("m" if keys[0][2] == "minor" else ""), "key_score": round(keys[0][0], 3),
           "tonic": keys[0][1], "mode": keys[0][2],
           "rms_db": round(rms_db, 1), "band_balance_db": [round(b - tot, 1) for b in bands_db],
           "centroid_hz": round(float(np.average(F["cent"], weights=F["rms"] + 1e-9)), 1),
           "onsets_per_s": round(len(peaks_o) / dur, 2),
           "mfcc_mean": [round(float(v), 3) for v in mfcc_full[:, 1:].mean(0)],
           "mfcc_std": [round(float(v), 3) for v in mfcc_full[:, 1:].std(0)],
           "chroma_mean": [round(float(v), 3) for v in l2(ch_b).mean(0)],
           "dynamics_db": round(float(np.percentile(20 * np.log10(F["rms"] + 1e-9), 95) -
                                      np.percentile(20 * np.log10(F["rms"] + 1e-9), 10)), 1),
           "repetition": repetition(M)}
    # chroma fingerprint: 2 frames a second, 0-9
    hop2 = int(FPS / 2)
    fp = []
    for i in range(0, n - hop2 + 1, hop2):
        c = chroma[i:i + hop2].mean(0)
        c = c / (c.max() + 1e-9)
        fp.append("".join(str(min(9, int(v * 9.99))) for v in c))
    return {"version": VERSION, "created": time.time(), "wav": spec["wav"], "duration": round(dur, 2),
            "tempo": {"bpm": round(float(bpm), 2), "clarity": round(clarity, 3), "candidates": cands,
                      "hint": spec.get("bpm_hint")},
            "tuning_cents": tuning, "beats_per_bar": bpb, "downbeat_phase": phase, "phase_scores": phase_scores, "phase_source": phase_source,
            "beats": [round(float(t), 3) for t in bt],
            "novelty": [round(float(v), 3) for v in nov], "boundaries": [int(b) for b in bounds[1:-1]],
            "params": {"kernel_beats": L, "min_beats": min_gap, "threshold": round(thr, 3), "label_threshold": lab_thr},
            "segments": segments, "segment_similarity": [[round(float(v), 3) for v in row] for row in M],
            "ssm": ssm, "chords": chords,
            "key": {"name": vec["key"], "tonic": keys[0][1], "mode": keys[0][2], "score": round(keys[0][0], 3),
                    "candidates": [{"name": NAMES[r] + ("m" if md == "minor" else ""), "score": round(s, 3)}
                                   for s, r, md in keys[:4]]},
            "vector": vec, "fingerprint": fp, "seconds": round(time.time() - t0, 2)}


def repetition(M):
    """Mean, over segments, of the best match among the other segments (0-1; 0 when there is one segment)."""
    if len(M) < 2:
        return 0.0
    off = M - np.eye(len(M)) * 2
    return round(float(off.max(1).mean()), 3)


def levels(spec):
    """RMS dB per window for several files: {"wavs": {name: path}, "window": s, "hop": s, "out": path}."""
    win, hop = float(spec["window"]), float(spec["hop"])
    out = {}
    for name, path in spec["wavs"].items():
        x = load(path)
        n = int((len(x) / SR - win) // hop) + 1
        out[name] = [round(20 * math.log10(float(np.sqrt(np.mean(x[int(i * hop * SR):int((i * hop + win) * SR)] ** 2)))
                                           + 1e-9), 1) for i in range(max(1, n))]
    json.dump(out, open(spec["out"], "w"))


def dct_matrix(n_in, n_out):
    k = np.arange(n_out)[None, :]
    i = np.arange(n_in)[:, None]
    m = np.cos(np.pi / n_in * (i + 0.5) * k) * math.sqrt(2.0 / n_in)
    m[:, 0] /= math.sqrt(2)
    return m


def do_map(src, dst):
    d = json.load(open(src))
    X = np.array(d["X"], dtype=float)
    if len(X) < 3:
        xy, ev = np.zeros((len(X), 2)), [0.0, 0.0]
    else:
        X = (X - X.mean(0)) / (X.std(0) + 1e-9)
        U, s, Vt = np.linalg.svd(X, full_matrices=False)
        xy = U[:, :2] * s[:2]
        ev = list((s[:2] ** 2) / ((s ** 2).sum() or 1.0))
        xy = xy / (np.abs(xy).max(0) + 1e-9)
    json.dump({"ids": d["ids"], "xy": [[round(float(a), 4), round(float(b), 4)] for a, b in xy],
               "explained": [round(float(e), 3) for e in ev]}, open(dst, "w"))


def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    if sys.argv[1] == "map":
        do_map(sys.argv[2], sys.argv[3])
        return
    if sys.argv[1] == "levels":
        levels(json.load(open(sys.argv[2])))
        return
    spec = json.load(open(sys.argv[2]))
    for s in spec["songs"]:
        try:
            res = analyze(s)
            json.dump(res, open(s["out"], "w"), separators=(",", ":"))
            print(json.dumps({"out": s["out"], "ok": True, "seconds": res["seconds"]}), flush=True)
        except Exception as e:  # keep going with the other songs
            print(json.dumps({"out": s.get("out"), "ok": False, "error": str(e)[:300]}), flush=True)


if __name__ == "__main__":
    main()
