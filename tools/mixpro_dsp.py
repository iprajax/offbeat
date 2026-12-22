"""Mix meters for lab/mixpro.py (numpy; run through uv, never imported by the server).

  uv run --python 3.12 --with numpy python tools/mixpro_dsp.py measure song.wav out.json
  uv run --python 3.12 --with numpy python tools/mixpro_dsp.py null    a.wav b.wav out.json [--max-lag-ms 100]

measure  long-term spectrum and stereo image of one file, decoded by ffmpeg to 48 kHz stereo float:
         - third-octave tonal balance (28 bands, 31.5 Hz .. 16 kHz): level dB of (L+R)/2 power, mid and side dB
         - octave bands (10, 31.5 Hz .. 16 kHz): width (side minus mid, dB), mono fold-down loss (dB, 0 = nothing
           lost, -3 = uncorrelated, below -3 = phase cancelling), correlation
         - correlation over time (broadband and below 120 Hz), at most 400 points; min only over loud points
         - crest factor (sample peak minus RMS), side/mid ratio 150 Hz .. 8 kHz
         - high band: level above 10 kHz and 16 kHz relative to the whole, spectral flatness 6-16 kHz, the highest
           frequency whose long-term level is within 60 dB of the peak (a codec low-pass shows up here)
         Frames quieter than 60 dB under the loudest frame are left out (silence would only drag the averages).
null     how far b is from a: lag found by cross-correlation (b later than a = positive), residual level of a - b
         relative to a, raw and after the best single gain, overall and per octave band.
"""
import json, math, shutil, subprocess, sys

import numpy as np

SR = 48000
N = 16384                      # 2.9 Hz bins: the 31.5 Hz third-octave band still spans a few bins
HOP = N // 2
GATE_DB = -60.0
THIRD = [1000.0 * 2 ** (k / 3.0) for k in range(-15, 13)]          # 31.5 Hz .. 15.9 kHz, 28 bands
OCT = [31.5, 63, 125, 250, 500, 1000, 2000, 4000, 8000, 16000]
OCT_NAMES = ["31", "63", "125", "250", "500", "1k", "2k", "4k", "8k", "16k"]
LOW_HZ = 120.0
LOUD_DB = -20.0                 # correlation minima only count where the music is within 20 dB of its loudest
FFMPEG = shutil.which("ffmpeg") or "/opt/homebrew/bin/ffmpeg"


def load(path, sr=SR):
    r = subprocess.run([FFMPEG, "-v", "error", "-i", path, "-ac", "2", "-ar", str(sr), "-f", "f32le", "-"],
                       capture_output=True)
    if r.returncode != 0:
        raise SystemExit("ffmpeg could not read %s: %s" % (path, r.stderr.decode(errors="replace")[-300:]))
    x = np.frombuffer(r.stdout, dtype="<f4")
    return x.reshape(-1, 2).astype(np.float64)


def db(p, floor=1e-20):
    return 10.0 * np.log10(np.maximum(p, floor))


def edges(centers, frac):
    return [(c * 2 ** (-frac / 2.0), c * 2 ** (frac / 2.0)) for c in centers]


def spectra(x):
    """Per-frame band powers. Returns dict of arrays [frames, bins] summed into bands later (memory: frames are
    reduced to band sums as we go)."""
    win = np.hanning(N)
    freqs = np.fft.rfftfreq(N, 1.0 / SR)
    third_e, oct_e = edges(THIRD, 1 / 3.0), edges(OCT, 1.0)
    def masks(es):
        return [(freqs >= lo) & (freqs < hi) for lo, hi in es]
    m3, mo = masks(third_e), masks(oct_e)
    low = freqs < LOW_HZ
    mid_band = (freqs >= 150) & (freqs < 8000)
    hi10, hi16, all_ = freqs >= 10000, freqs >= 16000, freqs >= 20
    flat_band = (freqs >= 6000) & (freqs < 16000)
    n = len(x)
    if n < N:
        x = np.vstack([x, np.zeros((N - n, 2))])
        n = N
    starts = list(range(0, n - N + 1, HOP))
    w2 = win ** 2
    frame_tot = np.array([float(np.sum((x[s:s + N] ** 2).sum(axis=1) * w2)) for s in starts])
    keep = frame_tot > frame_tot.max() * 10 ** (GATE_DB / 10.0) if len(frame_tot) else np.array([], bool)
    if not keep.any():
        raise SystemExit("the file is silent")
    keys = ("L", "R", "M", "S", "C")
    b3 = {k: [] for k in keys}
    bo = {k: [] for k in keys}
    frame_low, frame_all = [], []
    lt = {k: np.zeros(len(freqs)) for k in ("P", "M", "S")}   # long-term spectrum over the kept frames
    flat = []
    for s in starts:
        seg = x[s:s + N] * win[:, None]
        X = np.fft.rfft(seg, axis=0)
        L, R = X[:, 0], X[:, 1]
        PL, PR = np.abs(L) ** 2, np.abs(R) ** 2
        PM, PS = np.abs((L + R) / 2) ** 2, np.abs((L - R) / 2) ** 2
        C = np.real(L * np.conj(R))
        P = (PL + PR) / 2
        for d, ms in ((b3, m3), (bo, mo)):
            d["L"].append([PL[m].sum() for m in ms])
            d["R"].append([PR[m].sum() for m in ms])
            d["M"].append([PM[m].sum() for m in ms])
            d["S"].append([PS[m].sum() for m in ms])
            d["C"].append([C[m].sum() for m in ms])
        frame_low.append((C[low].sum(), PL[low].sum(), PR[low].sum()))
        frame_all.append((C[all_].sum(), PL[all_].sum(), PR[all_].sum()))
        if keep[len(flat)]:
            lt["P"] += P
            lt["M"] += PM
            lt["S"] += PS
        fp = P[flat_band] + 1e-20
        flat.append(math.exp(np.mean(np.log(fp))) / np.mean(fp))
    nk = float(keep.sum())
    for k in lt:
        lt[k] /= nk
    arr3 = {k: np.array(v)[keep].mean(axis=0) for k, v in b3.items()}
    arro = {k: np.array(v)[keep].mean(axis=0) for k, v in bo.items()}
    return {"freqs": freqs, "third": arr3, "oct": arro, "keep": keep, "frame_low": np.array(frame_low),
            "frame_all": np.array(frame_all), "lt": lt, "flat": np.array(flat), "masks": {
                "mid_band": mid_band, "hi10": hi10, "hi16": hi16, "all": all_}}


def corr(c, pl, pr):
    den = np.sqrt(pl * pr)
    return np.where(den > 0, c / np.maximum(den, 1e-30), 1.0)


def series(frames, keep, n_out=400):
    """Correlation per frame, averaged into at most n_out points; silent frames become None."""
    c = corr(frames[:, 0], frames[:, 1], frames[:, 2])
    step = max(1, int(math.ceil(len(c) / float(n_out))))
    out, energy = [], []
    for i in range(0, len(c), step):
        k = keep[i:i + step]
        if not k.any():
            out.append(None)
            energy.append(0.0)
            continue
        f = frames[i:i + step][k]
        out.append(round(float(corr(f[:, 0].sum(), f[:, 1].sum(), f[:, 2].sum())), 3))
        energy.append(float(f[:, 1].sum() + f[:, 2].sum()) / len(f))
    return out, step * HOP / float(SR), energy


def loud_min(vals, energy, below_db=LOUD_DB):
    """Lowest value among the points within below_db of the loudest point (quiet passages give meaningless dips)."""
    top = max(energy) if energy else 0.0
    pick = [v for v, e in zip(vals, energy) if v is not None and top > 0 and e >= top * 10 ** (below_db / 10.0)]
    return min(pick) if pick else None


def r1(v):
    return None if v is None or not np.isfinite(v) else round(float(v), 1)


def measure(path):
    x = load(path)
    sp = spectra(x)
    t, o, lt, m = sp["third"], sp["oct"], sp["lt"], sp["masks"]
    P3 = (t["L"] + t["R"]) / 2
    Po = (o["L"] + o["R"]) / 2
    total = lt["P"][m["all"]].sum()
    hi10 = lt["P"][m["hi10"]].sum()
    hi16 = lt["P"][m["hi16"]].sum()
    ltdb = db(lt["P"])
    peak_bin = ltdb[m["all"]].max()
    above = np.where((ltdb > peak_bin - 60) & m["all"])[0]
    cutoff = float(sp["freqs"][above[-1]]) if len(above) else None
    peak = float(np.abs(x).max())
    rms = float(np.sqrt(np.mean(x ** 2)))
    keep = sp["keep"]
    cs, step_s, ce = series(sp["frame_all"], keep)
    ls, _, le = series(sp["frame_low"], keep)
    fa, fl = sp["frame_all"][keep], sp["frame_low"][keep]
    side_mid = db(lt["S"][m["mid_band"]].sum()) - db(lt["M"][m["mid_band"]].sum())
    return {
        "duration": round(len(x) / float(SR), 2),
        "third": {"centers": [round(c, 1) for c in THIRD], "level_db": [r1(v) for v in db(P3)],
                  "mid_db": [r1(v) for v in db(t["M"])], "side_db": [r1(v) for v in db(t["S"])]},
        "octave": {"centers": OCT, "names": OCT_NAMES, "level_db": [r1(v) for v in db(Po)],
                   "width_db": [r1(v) for v in db(o["S"]) - db(o["M"])],
                   "mono_loss_db": [r1(v) for v in db(o["M"]) - db(Po)],
                   "corr": [round(float(v), 3) for v in corr(o["C"], o["L"], o["R"])]},
        "corr": {"mean": round(float(corr(fa[:, 0].sum(), fa[:, 1].sum(), fa[:, 2].sum())), 3),
                 "low_mean": round(float(corr(fl[:, 0].sum(), fl[:, 1].sum(), fl[:, 2].sum())), 3),
                 "min": loud_min(cs, ce), "low_min": loud_min(ls, le),
                 "step_s": round(step_s, 3), "series": cs, "low_series": ls},
        "side_mid_db": r1(side_mid),
        "peak_db": r1(20 * math.log10(max(peak, 1e-10))), "rms_db": r1(20 * math.log10(max(rms, 1e-10))),
        "crest_db": r1(20 * math.log10(max(peak, 1e-10) / max(rms, 1e-10))),
        "hf": {"above_10k_db": r1(db(hi10) - db(total)), "above_16k_db": r1(db(hi16) - db(total)),
               "flatness_6_16k": round(float(np.mean(sp["flat"][keep])), 4),
               "cutoff_hz": None if cutoff is None else int(round(cutoff))},
        "frames_kept": int(keep.sum()), "frames": int(len(keep)),
    }


def find_lag(a, b, max_lag):
    """Lag in samples of b relative to a (positive: b is late), from the first 30 s of the mono sums."""
    n = min(len(a), len(b), 30 * SR)
    am, bm = a[:n].mean(axis=1), b[:n].mean(axis=1)
    size = 1 << int(math.ceil(math.log2(2 * n)))
    xc = np.fft.irfft(np.conj(np.fft.rfft(am, size)) * np.fft.rfft(bm, size), size)
    lags = np.concatenate([xc[:max_lag + 1], xc[-max_lag:]])
    idx = np.concatenate([np.arange(0, max_lag + 1), np.arange(-max_lag, 0)])
    return int(idx[int(np.argmax(lags))])


def band_db(sig):
    out = []
    X = np.fft.rfft(sig.mean(axis=1))
    f = np.fft.rfftfreq(len(sig), 1.0 / SR)
    for lo, hi in edges(OCT, 1.0):
        sel = (f >= lo) & (f < hi)
        out.append(np.sum(np.abs(X[sel]) ** 2))
    return np.array(out)


def null(a_path, b_path, max_lag_ms=100.0):
    a, b = load(a_path), load(b_path)
    lag = find_lag(a, b, int(max_lag_ms * SR / 1000.0))
    if lag > 0:
        b = b[lag:]
    elif lag < 0:
        a = a[-lag:]
    n = min(len(a), len(b))
    a, b = a[:n], b[:n]
    ea = float(np.sum(a ** 2))
    if ea <= 0:
        raise SystemExit("the first file is silent")
    g = float(np.sum(a * b) / max(np.sum(b ** 2), 1e-30))
    d_raw, d_fit = a - b, a - g * b
    ba = band_db(a)
    bd = band_db(d_raw)
    return {"lag_samples": lag, "lag_ms": round(lag * 1000.0 / SR, 2), "compared_s": round(n / float(SR), 2),
            "null_db": r1(db(np.sum(d_raw ** 2)) - db(ea)), "null_fit_db": r1(db(np.sum(d_fit ** 2)) - db(ea)),
            "fit_gain_db": r1(20 * math.log10(max(abs(g), 1e-10))),
            "band_names": OCT_NAMES, "band_null_db": [r1(v) for v in db(bd) - db(ba)]}


def main(argv):
    if len(argv) < 2:
        raise SystemExit(__doc__)
    cmd = argv[1]
    if cmd == "measure" and len(argv) >= 4:
        res = measure(argv[2])
        out = argv[3]
    elif cmd == "null" and len(argv) >= 5:
        ml = 100.0
        if "--max-lag-ms" in argv:
            ml = float(argv[argv.index("--max-lag-ms") + 1])
        res = null(argv[2], argv[3], ml)
        out = argv[4]
    else:
        raise SystemExit(__doc__)
    with open(out, "w") as f:
        json.dump(res, f)
    print("ok")


if __name__ == "__main__":
    main(sys.argv)
