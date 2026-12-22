"""Pitch and timbre meters for the vocal lab (numpy; run through uv, never imported by the server).

  uv run --python 3.12 --with numpy python tools/f0_track.py track  vocal.wav out.json [--fmin 70 --fmax 1100]
  uv run --python 3.12 --with numpy python tools/f0_track.py tuning backing.wav out.json
  uv run --python 3.12 --with numpy python tools/f0_track.py timbre vocal.wav out.json

track   f0 contour at 50 frames per second (0 = unvoiced). YIN difference function + a Viterbi pass over the
        candidate dips, so octave jumps cost more than staying on the line. Frame i is centred at i * 0.02 s.
tuning  how far the backing track sits from A = 440 Hz, in cents (-50..50), from interpolated spectral peaks.
timbre  spectral centroid and a pitch-independent spectral envelope (cepstrally smoothed, 24 bands) over the
        frames where someone is singing: a rough "is this a different voice" meter, not speaker verification.

Input: a WAV file (PCM 16/24/32-bit). Give it mono 32 kHz for `track` and `timbre`, mono 22.05 kHz for `tuning`.
"""
import json, sys, wave

import numpy as np

FPS = 50


def read_wav(path):
    with wave.open(path, "rb") as w:
        sr, ch, sw, n = w.getframerate(), w.getnchannels(), w.getsampwidth(), w.getnframes()
        raw = w.readframes(n)
    if sw == 2:
        x = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    elif sw == 3:
        b = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 3).astype(np.int32)
        v = b[:, 0] | (b[:, 1] << 8) | (b[:, 2] << 16)
        v = np.where(v >= 1 << 23, v - (1 << 24), v)
        x = v.astype(np.float32) / float(1 << 23)
    elif sw == 4:
        x = np.frombuffer(raw, dtype="<i4").astype(np.float32) / float(1 << 31)
    else:
        raise SystemExit("unsupported sample width %d" % sw)
    if ch > 1:
        x = x.reshape(-1, ch).mean(axis=1)
    return x, sr


# ------------------------------------------------------------------------------------------------ f0

def yin_candidates(x, sr, fmin, fmax, k=4, batch=512):
    """Per frame: up to k (f0 Hz, cost) candidates from the dips of the cumulative-mean-normalised difference."""
    hop = sr // FPS
    tmax = int(sr / fmin) + 2
    tmin = max(2, int(sr / fmax))
    w = int(0.04 * sr)                       # integration window: 40 ms
    size = w + tmax
    nfft = 1 << int(np.ceil(np.log2(size + w)))
    n = len(x) // hop + 1
    pad = np.concatenate([np.zeros(size // 2, np.float32), x, np.zeros(size + hop, np.float32)])
    f0 = np.zeros((n, k), np.float32)
    cost = np.ones((n, k), np.float32)
    rms = np.zeros(n, np.float32)
    for s in range(0, n, batch):
        idx = np.arange(s, min(n, s + batch))
        fr = pad[idx[:, None] * hop + np.arange(size)[None, :]].astype(np.float64)
        fr = fr - fr.mean(axis=1, keepdims=True)
        head = fr[:, :w]
        rms[idx] = np.sqrt((head ** 2).mean(axis=1))
        spec = np.fft.rfft(fr, nfft) * np.conj(np.fft.rfft(head, nfft))
        acf = np.fft.irfft(spec, nfft)[:, :tmax + 1]            # sum_j x[j] * x[j + tau], j < w
        cs = np.cumsum(np.concatenate([np.zeros((len(idx), 1)), fr ** 2], axis=1), axis=1)
        taus = np.arange(tmax + 1)
        e_tau = cs[:, taus + w] - cs[:, taus]
        d = np.maximum(cs[:, w:w + 1] + e_tau - 2 * acf, 0.0)
        cm = np.cumsum(d[:, 1:], axis=1) / taus[None, 1:]
        dn = np.ones_like(d)
        dn[:, 1:] = d[:, 1:] / np.maximum(cm, 1e-12)
        body = dn[:, tmin:tmax]
        dips = (body[:, 1:-1] < body[:, :-2]) & (body[:, 1:-1] <= body[:, 2:])
        # every multiple of the true period is a dip too (equally deep on a steady note): charge a little per octave
        # of period so the shortest one wins the tie, as in YIN's "first dip under the threshold"
        lag = np.arange(body.shape[1] - 2) + tmin + 1
        val = np.where(dips, body[:, 1:-1] + 0.03 * np.log2(lag / float(tmin))[None, :], 9.0)
        for j in range(k):
            a = np.argmin(val, axis=1)
            v = val[np.arange(len(idx)), a]
            t = a + tmin + 1
            y0, y1, y2 = dn[np.arange(len(idx)), t - 1], dn[np.arange(len(idx)), t], dn[np.arange(len(idx)), t + 1]
            den = y0 - 2 * y1 + y2
            off = np.where(np.abs(den) > 1e-12, 0.5 * (y0 - y2) / np.where(np.abs(den) > 1e-12, den, 1), 0.0)
            off = np.clip(off, -0.5, 0.5)
            ok = v < 9.0
            f0[idx, j] = np.where(ok, sr / (t + off), 0.0)
            cost[idx, j] = np.where(ok, np.minimum(v, 1.0), 1.0)         # dip depth + the period charge
            # mask this dip and its neighbours before taking the next one
            for o in (-2, -1, 0, 1, 2):
                val[np.arange(len(idx)), np.clip(a + o, 0, val.shape[1] - 1)] = 9.0
    return f0, cost, rms


def viterbi(f0, cost, rms, gate_db=-52.0, voiced_cost=0.42, jump=0.9, switch=0.25):
    """Pick one candidate (or 'unvoiced') per frame. Cost = dip depth + a penalty per octave of jump."""
    n, k = f0.shape
    loud = 20 * np.log10(np.maximum(rms, 1e-9)) > gate_db
    logf = np.where(f0 > 0, np.log2(np.maximum(f0, 1e-6)), 0.0)
    local = np.where((f0 > 0) & loud[:, None], cost + 0.02 * np.arange(k)[None, :], 9.0)
    local = np.concatenate([local, np.full((n, 1), voiced_cost)], axis=1)     # last state = unvoiced
    back = np.zeros((n, k + 1), np.int32)
    acc = local[0].copy()
    for i in range(1, n):
        dj = np.abs(logf[i][:, None] - logf[i - 1][None, :]) * jump            # [to, from]
        tr = np.full((k + 1, k + 1), switch)
        tr[:k, :k] = np.minimum(dj, 1.2)
        tr[k, k] = 0.0
        tot = tr + acc[None, :]
        back[i] = np.argmin(tot, axis=1)
        acc = tot[np.arange(k + 1), back[i]] + local[i]
    path = np.zeros(n, np.int32)
    path[-1] = int(np.argmin(acc))
    for i in range(n - 1, 0, -1):
        path[i - 1] = back[i, path[i]]
    out = np.where(path < k, f0[np.arange(n), np.minimum(path, k - 1)], 0.0)
    return out


def clean(hz, min_run=3):
    """Drop voiced islands shorter than min_run frames (clicks, consonant blips)."""
    hz = hz.copy()
    n, i = len(hz), 0
    while i < n:
        if hz[i] > 0:
            j = i
            while j < n and hz[j] > 0:
                j += 1
            if j - i < min_run:
                hz[i:j] = 0
            i = j
        else:
            i += 1
    return hz


def track(path, fmin=70.0, fmax=1100.0):
    x, sr = read_wav(path)
    if sr % FPS:
        raise SystemExit("sample rate must be a multiple of %d" % FPS)
    if len(x) < sr // 5:
        return {"hop": 1.0 / FPS, "hz": [], "sr": sr, "voiced_pct": 0.0}
    f0, cost, rms = yin_candidates(x, sr, fmin, fmax)
    # gate relative to the loud parts of this file as well as absolutely (stems carry low-level bleed)
    ref = 20 * np.log10(max(1e-9, float(np.percentile(rms, 95))))
    hz = clean(viterbi(f0, cost, rms, gate_db=max(-52.0, ref - 34.0)))
    return {"hop": 1.0 / FPS, "hz": [round(float(v), 2) for v in hz], "sr": sr,
            "voiced_pct": round(100.0 * float((hz > 0).mean()), 1)}


# -------------------------------------------------------------------------------------------- tuning

def tuning(path, n=8192):
    """Cents offset of the track's pitch grid from A440 equal temperament (circular mean of spectral peaks)."""
    x, sr = read_wav(path)
    if len(x) < n * 2:
        return {"cents": 0.0, "strength": 0.0, "peaks": 0}
    hop = n // 2
    win = np.hanning(n)
    frames = (len(x) - n) // hop
    step = max(1, frames // 400)                 # at most ~400 frames: plenty for a histogram
    lo, hi = int(110 * n / sr), int(2200 * n / sr)
    ang, wts = [], []
    for i in range(0, frames, step):
        mag = np.abs(np.fft.rfft(x[i * hop:i * hop + n] * win))
        seg = mag[lo - 1:hi + 2]
        if seg.max() <= 1e-6:
            continue
        pk = np.where((seg[1:-1] > seg[:-2]) & (seg[1:-1] >= seg[2:]) & (seg[1:-1] > seg.max() * 0.05))[0] + 1
        if not len(pk):
            continue
        a, b, c = np.log(seg[pk - 1] + 1e-12), np.log(seg[pk] + 1e-12), np.log(seg[pk + 1] + 1e-12)
        off = 0.5 * (a - c) / (a - 2 * b + c)
        f = (pk + lo - 1 + off) * sr / n
        cents = 1200 * np.log2(f / 440.0)
        ang.append(2 * np.pi * (cents % 100) / 100.0)
        wts.append(seg[pk])
    if not ang:
        return {"cents": 0.0, "strength": 0.0, "peaks": 0}
    ang, wts = np.concatenate(ang), np.concatenate(wts)
    z = (wts * np.exp(1j * ang)).sum() / wts.sum()
    cents = float(np.angle(z) / (2 * np.pi) * 100.0)
    return {"cents": round(cents, 1), "strength": round(float(np.abs(z)), 3), "peaks": int(len(ang))}


# -------------------------------------------------------------------------------------------- timbre

BAND_EDGES = np.geomspace(150.0, 12000.0, 25)


def timbre(path, n=2048):
    x, sr = read_wav(path)
    hop = sr // FPS
    if len(x) < n * 4:
        return {"centroid_hz": None, "bands_db": [], "frames": 0}
    win = np.hanning(n)
    idx = np.arange(0, len(x) - n, hop)
    cent, env, wts = [], [], []
    freqs = np.fft.rfftfreq(n, 1.0 / sr)
    lifter = int(sr / 500.0)                      # keep quefrencies below 2 ms: envelope, not harmonics
    rms_all = np.array([np.sqrt((x[i:i + n] ** 2).mean()) for i in idx[::4]])
    gate = max(1e-4, float(np.percentile(rms_all, 95)) * 10 ** (-30 / 20.0))
    for s in range(0, len(idx), 256):
        fr = x[idx[s:s + 256, None] + np.arange(n)[None, :]] * win
        keep = np.sqrt((fr ** 2).mean(axis=1)) > gate * 0.6
        if not keep.any():
            continue
        p = np.abs(np.fft.rfft(fr[keep], n)) ** 2
        cent.append((p * freqs).sum(axis=1) / np.maximum(p.sum(axis=1), 1e-20))
        ceps = np.fft.irfft(np.log(p + 1e-12), n)
        ceps[:, lifter:n - lifter + 1] = 0
        env.append(np.fft.rfft(ceps, n).real)
        wts.append(p.sum(axis=1))
    if not cent:
        return {"centroid_hz": None, "bands_db": [], "frames": 0}
    cent, env, wts = np.concatenate(cent), np.concatenate(env), np.concatenate(wts)
    mean_env = env.mean(axis=0) * (10 / np.log(10))                     # dB
    bands = []
    for a, b in zip(BAND_EDGES[:-1], BAND_EDGES[1:]):
        m = (freqs >= a) & (freqs < b)
        bands.append(float(mean_env[m].mean()) if m.any() else float("nan"))
    bands = np.array(bands)
    bands = bands - np.nanmean(bands)
    return {"centroid_hz": round(float((cent * wts).sum() / wts.sum()), 1),
            "centroid_median_hz": round(float(np.median(cent)), 1),
            "bands_db": [round(float(b), 2) for b in bands],
            "band_hz": [round(float(np.sqrt(a * b)), 1) for a, b in zip(BAND_EDGES[:-1], BAND_EDGES[1:])],
            "frames": int(len(cent))}


def main(argv):
    if len(argv) < 4 or argv[1] not in ("track", "tuning", "timbre"):
        raise SystemExit(__doc__)
    cmd, src, out = argv[1], argv[2], argv[3]
    opts = dict(zip(argv[4::2], argv[5::2]))
    if cmd == "track":
        res = track(src, float(opts.get("--fmin", 70)), float(opts.get("--fmax", 1100)))
    elif cmd == "tuning":
        res = tuning(src)
    else:
        res = timbre(src)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(res, f)
    print("%s ok %s" % (cmd, {k: v for k, v in res.items() if not isinstance(v, list)}))


if __name__ == "__main__":
    main(sys.argv)
