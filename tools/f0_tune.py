"""Time-varying pitch shifter for the vocal lab (numpy; run through uv, never imported by the server).

  uv run --python 3.12 --with numpy python tools/f0_tune.py in.f32 out.f32 --sr 48000 --ch 2 --plan plan.json

in/out   raw interleaved float32 (ffmpeg `-f f32le`), same length in and out, sample-aligned.
plan     {"hop": 0.02, "cents": [c0, c1, ...], "ramp": 0.04}: the pitch change wanted at each 20 ms frame
         (0 = leave alone). The curve is smoothed over `ramp` seconds so a correction glides in and out.

Method: where the curve is non-zero the audio is time-stretched with WSOLA (waveform-similarity overlap-add, which
repeats or drops whole pitch periods) and then read back at a varying rate with a windowed-sinc interpolator, so the
pitch moves and the timing stays. Everything outside those islands is copied bit-for-bit. Formants move with the
pitch (2.9% for 50 cents), which is why this is meant for corrections of a semitone or less.
"""
import json, sys

import numpy as np

CTRL = 1000            # control rate of the pitch curve, Hz
TAPS = 16
PHASES = 512


def sinc_table():
    t = np.arange(-TAPS // 2 + 1, TAPS // 2 + 1)[None, :] - (np.arange(PHASES + 1) / float(PHASES))[:, None]
    w = np.kaiser(TAPS * 64 + 1, 8.0)
    win = np.interp((t / (TAPS / 2.0)) * (TAPS * 32) + TAPS * 32, np.arange(len(w)), w, left=0.0, right=0.0)
    tab = np.sinc(t) * win
    return tab / tab.sum(axis=1, keepdims=True)


TABLE = sinc_table()
OFFS = np.arange(-TAPS // 2 + 1, TAPS // 2 + 1)


def read_at(y, pos, block=131072):
    """y at fractional positions pos (windowed sinc, phase-interpolated table)."""
    pad = TAPS
    yp = np.concatenate([np.zeros(pad, y.dtype), y, np.zeros(pad + 2, y.dtype)])
    out = np.empty(len(pos), np.float32)
    for s in range(0, len(pos), block):
        p = pos[s:s + block]
        i0 = np.floor(p).astype(np.int64)
        fr = (p - i0) * PHASES
        ph = np.minimum(fr.astype(np.int64), PHASES - 1)
        a = (fr - ph)[:, None]
        w = TABLE[ph] * (1.0 - a) + TABLE[ph + 1] * a
        idx = np.clip(i0[:, None] + OFFS[None, :] + pad, 0, len(yp) - 1)
        out[s:s + block] = (yp[idx] * w).sum(axis=1)
    return out


def curve(plan, n, sr):
    """Per-sample cents from the frame plan: step-hold per frame, smoothed with a Hann window of `ramp` seconds."""
    hop = float(plan.get("hop", 0.02))
    cents = np.asarray(plan.get("cents") or [0.0], np.float64)
    m = int(np.ceil(n / float(sr) * CTRL)) + 1
    fi = np.clip(np.round(np.arange(m) / float(CTRL) / hop).astype(np.int64), 0, len(cents) - 1)
    c = cents[fi]
    c[np.round(np.arange(m) / float(CTRL) / hop) >= len(cents)] = 0.0
    k = max(3, int(float(plan.get("ramp", 0.04)) * CTRL) | 1)
    win = np.hanning(k + 2)[1:-1]
    c = np.convolve(c, win / win.sum(), mode="same")
    c[np.abs(c) < 0.05] = 0.0
    return c


def islands(c, pad=0.15, n_ctrl=None):
    on = np.abs(c) > 0
    if not on.any():
        return []
    edges = np.diff(np.concatenate([[0], on.astype(np.int8), [0]]))
    starts, ends = np.where(edges == 1)[0], np.where(edges == -1)[0]
    p = int(pad * CTRL)
    out = []
    for s, e in zip(starts, ends):
        s, e = max(0, s - p), min(len(c), e + p)
        if out and s <= out[-1][1]:
            out[-1][1] = e
        else:
            out.append([s, e])
    return out


def wsola(x, mono, u, sr, tail_from):
    """Stretch x (frames x channels) so that intermediate position u[n] holds input sample n. Returns y."""
    n = len(mono)
    hs = int(0.010 * sr)
    L = 2 * hs
    tol = int(0.008 * sr)
    total = int(np.ceil(u[-1])) + 1
    frames = total // hs + 2
    win = np.hanning(L + 1)[:L]
    mp = np.concatenate([np.zeros(tol + L, np.float64), mono.astype(np.float64), np.zeros(tol + 2 * L, np.float64)])
    xp = np.concatenate([np.zeros((tol + L, x.shape[1]), x.dtype), x, np.zeros((tol + 2 * L, x.shape[1]), x.dtype)])
    base = tol + L
    cs = np.concatenate([[0.0], np.cumsum(mp ** 2)])
    y = np.zeros((frames * hs + L, x.shape[1]), np.float64)
    norm = np.zeros(frames * hs + L, np.float64)
    ideal_all = np.interp(np.arange(frames) * hs, u, np.arange(n), right=n - 1 + 0.0)
    # beyond the mapped range keep advancing 1:1
    over = np.arange(frames) * hs > u[-1]
    ideal_all[over] = (n - 1) + (np.arange(frames)[over] * hs - u[-1])
    prev = None
    jumps = 0
    for k in range(frames):
        ideal = int(round(ideal_all[k]))
        ideal = min(max(ideal, -hs), n + L)
        if prev is None:
            pos = ideal
        else:
            nat = prev + hs
            returning = ideal >= tail_from and nat != ideal
            if abs(nat - ideal) <= tol and not returning:
                pos = nat
            else:
                lo = ideal - tol
                tmpl = mp[base + nat:base + nat + L]
                seg = mp[base + lo:base + lo + 2 * tol + L]
                if len(tmpl) < L or len(seg) < 2 * tol + L:
                    pos = ideal
                else:
                    cc = np.correlate(seg, tmpl, mode="valid")
                    en = cs[base + lo + L:base + lo + 2 * tol + L + 1] - cs[base + lo:base + lo + 2 * tol + 1]
                    te = float((tmpl ** 2).sum())
                    ncc = cc / np.sqrt(np.maximum(en * te, 1e-18))
                    if te < 1e-9:
                        ncc[:] = 0.0
                    dist = np.abs(np.arange(-tol, tol + 1)) / float(tol)
                    score = ncc - (0.3 if returning else 0.02) * dist
                    pos = lo + int(np.argmax(score))
                    jumps += 1
        seg = xp[base + pos:base + pos + L]
        if len(seg) < L:
            seg = np.concatenate([seg, np.zeros((L - len(seg), x.shape[1]), x.dtype)])
        y[k * hs:k * hs + L] += seg * win[:, None]
        norm[k * hs:k * hs + L] += win
        prev = pos
    y /= np.maximum(norm, 1e-3)[:, None]
    return y, jumps


def shift_island(x, cents, sr):
    """x: frames x channels, cents: per-sample curve (zero at both ends). Same length out."""
    n = len(x)
    r = 2.0 ** (cents / 1200.0)
    u = np.concatenate([[0.0], np.cumsum(r[:-1])])
    nz = np.where(np.abs(cents) > 0)[0]
    tail_from = int(nz[-1]) + 1 if len(nz) else n
    y, jumps = wsola(x, x.mean(axis=1), u, sr, tail_from)
    z = np.stack([read_at(y[:, ch], u) for ch in range(x.shape[1])], axis=1)
    return z, tail_from, jumps


def tune(x, sr, plan):
    n = len(x)
    c = curve(plan, n, sr)
    out = x.copy()
    report = {"islands": 0, "seconds": 0.0, "max_cents": round(float(np.abs(c).max()), 1), "jumps": 0}
    xf = int(0.020 * sr)
    for s_c, e_c in islands(c):
        s, e = int(s_c * sr / CTRL), min(n, int(e_c * sr / CTRL))
        if e - s < 4 * xf:
            continue
        cents = np.interp(np.arange(s, e) / float(sr), np.arange(len(c)) / float(CTRL), c)
        cents[:xf] = 0.0
        z, tail_from, jumps = shift_island(x[s:e].astype(np.float32), cents, sr)
        seg = x[s:e].astype(np.float32)
        # head: identical signals, plain crossfade. Tail: rejoin the untouched audio at its quietest 20 ms.
        g = np.zeros(e - s, np.float32)
        g[xf:] = 1.0
        g[:xf] = np.linspace(0.0, 1.0, xf, dtype=np.float32)
        lo = min(max(tail_from + int(0.03 * sr), xf), e - s - xf)
        hi = e - s - xf
        if hi > lo:
            en = np.convolve((seg[lo:hi + xf] ** 2).mean(axis=1), np.ones(xf, np.float32), mode="valid")
            at = lo + int(np.argmin(en))
        else:
            at = max(0, e - s - xf)
        g[at:at + xf] = np.linspace(1.0, 0.0, len(g[at:at + xf]), dtype=np.float32)
        g[at + xf:] = 0.0
        out[s:e] = seg * (1.0 - g[:, None]) + z * g[:, None]
        report["islands"] += 1
        report["seconds"] += (e - s) / float(sr)
        report["jumps"] += jumps
    report["seconds"] = round(report["seconds"], 2)
    return out, report


def main(argv):
    if len(argv) < 3:
        raise SystemExit(__doc__)
    src, dst = argv[1], argv[2]
    opts = dict(zip(argv[3::2], argv[4::2]))
    sr, ch = int(opts.get("--sr", 48000)), int(opts.get("--ch", 2))
    with open(opts["--plan"], encoding="utf-8") as f:
        plan = json.load(f)
    x = np.fromfile(src, dtype="<f4")
    x = x[:len(x) // ch * ch].reshape(-1, ch)
    out, report = tune(x, sr, plan)
    np.clip(out, -1.0, 1.0).astype("<f4").tofile(dst)
    print("tune " + json.dumps(report))


if __name__ == "__main__":
    main(sys.argv)
