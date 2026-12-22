"""Long-term chroma of a backing track, for the raga lens's tonic estimate (numpy; run through uv, never imported by
the server).

  uv run --python 3.12 --with numpy python tools/raga_chroma.py backing.wav out.json [--tuning CENTS]

Input: mono WAV (16-bit), 22.05 kHz is plenty. Output JSON:
  mean     12 floats, share of spectral energy per pitch class (C = 0), 65-2000 Hz, log-compressed frames
  low      the same for 40-260 Hz only (bass notes and the lower drone strings)
  sustain  per pitch class, the share of frames in which that class is among the three strongest: a drone or pedal
           note scores near 1 because it never stops, a melody note does not
  frames   frames used (quiet frames are skipped)
The tuning offset (cents from A440, e.g. from tools/f0_track.py `tuning`) shifts the pitch-class grid.
"""
import json, sys, wave

import numpy as np


def read_wav(path):
    with wave.open(path, "rb") as w:
        sr, ch, sw, n = w.getframerate(), w.getnchannels(), w.getsampwidth(), w.getnframes()
        raw = w.readframes(n)
    if sw != 2:
        raise SystemExit("16-bit WAV expected")
    x = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    if ch > 1:
        x = x.reshape(-1, ch).mean(axis=1)
    return x, sr


def chroma(path, tuning=0.0, n=8192):
    x, sr = read_wav(path)
    if len(x) < n * 2:
        return {"mean": [0.0] * 12, "low": [0.0] * 12, "sustain": [0.0] * 12, "frames": 0}
    hop = n // 2
    win = np.hanning(n)
    freqs = np.fft.rfftfreq(n, 1.0 / sr)
    band = (freqs >= 65) & (freqs <= 2000)
    low = (freqs >= 40) & (freqs <= 260)
    midi = np.zeros_like(freqs)
    midi[1:] = 69 + 12 * np.log2(freqs[1:] / 440.0) - tuning / 100.0
    pc = np.mod(np.round(midi), 12).astype(int)
    starts = np.arange(0, len(x) - n, hop)
    rms = np.array([np.sqrt(np.mean(x[s:s + n] ** 2)) for s in starts])
    gate = np.percentile(rms, 90) * 10 ** (-30 / 20.0)
    acc, acc_low, top3, used = np.zeros(12), np.zeros(12), np.zeros(12), 0
    for s, r in zip(starts, rms):
        if r < gate:
            continue
        mag = np.abs(np.fft.rfft(x[s:s + n] * win))
        # whiten: divide by a smoothed spectrum so a loud bass does not swamp everything, keep the peaks
        p = np.log1p(100.0 * mag / (mag.max() + 1e-12))
        c = np.bincount(pc[band], weights=p[band], minlength=12)
        cl = np.bincount(pc[low], weights=p[low], minlength=12)
        if c.sum() > 0:
            c = c / c.sum()
            acc += c
            top3[np.argsort(c)[-3:]] += 1
            used += 1
        if cl.sum() > 0:
            acc_low += cl / cl.sum()
    if not used:
        return {"mean": [0.0] * 12, "low": [0.0] * 12, "sustain": [0.0] * 12, "frames": 0}
    mean = acc / acc.sum()
    lowc = acc_low / max(acc_low.sum(), 1e-12)
    return {"mean": [round(float(v), 4) for v in mean], "low": [round(float(v), 4) for v in lowc],
            "sustain": [round(float(v) / used, 3) for v in top3], "frames": int(used), "tuning": tuning}


def main(argv):
    if len(argv) < 3:
        raise SystemExit(__doc__)
    opts = dict(zip(argv[3::2], argv[4::2]))
    res = chroma(argv[1], float(opts.get("--tuning", 0.0)))
    with open(argv[2], "w", encoding="utf-8") as f:
        json.dump(res, f)
    print("chroma ok frames=%d" % res["frames"])


if __name__ == "__main__":
    main(sys.argv)
