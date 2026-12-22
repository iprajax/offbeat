"""Synthesise a test hum (voice-like: harmonics, nasal 'mm' tone, vibrato, scoops, breath noise) from a note list.
Stdlib only. Writes a 44.1 kHz mono WAV and a JSON with the ground-truth notes (seconds + MIDI).

  python3 tools/create_hum_synth.py out.wav [--tune ode|twinkle] [--bpm 100] [--transpose -12] [--seed 1]

The tunes are public-domain melodies written as (MIDI, beats); 0 = rest."""
import json, math, random, struct, sys, wave

TUNES = {
    # Ode to Joy, first 8 bars, C major, 4/4
    "ode": [(64, 1), (64, 1), (65, 1), (67, 1), (67, 1), (65, 1), (64, 1), (62, 1),
            (60, 1), (60, 1), (62, 1), (64, 1), (64, 1.5), (62, 0.5), (62, 2),
            (64, 1), (64, 1), (65, 1), (67, 1), (67, 1), (65, 1), (64, 1), (62, 1),
            (60, 1), (60, 1), (62, 1), (64, 1), (62, 1.5), (60, 0.5), (60, 2)],
    # Twinkle Twinkle, 8 bars, C major, 4/4
    "twinkle": [(60, 1), (60, 1), (67, 1), (67, 1), (69, 1), (69, 1), (67, 2),
                (65, 1), (65, 1), (64, 1), (64, 1), (62, 1), (62, 1), (60, 2),
                (67, 1), (67, 1), (65, 1), (65, 1), (64, 1), (64, 1), (62, 2),
                (67, 1), (67, 1), (65, 1), (65, 1), (64, 1), (64, 1), (62, 2)],
}
SR = 44100


def notes_of(tune, bpm, transpose, lead=0.6):
    beat = 60.0 / bpm
    t, out = lead, []
    for midi, beats in TUNES[tune]:
        if midi:
            out.append({"t0": round(t, 4), "t1": round(t + beats * beat, 4), "midi": midi + transpose})
        t += beats * beat
    return out, t + 0.8


def render(notes, total, seed=1):
    rng = random.Random(seed)
    n = int(total * SR)
    x = [0.0] * n
    phase = 0.0
    lp = 0.0
    prev = None
    for i, nt in enumerate(notes):
        a = int(nt["t0"] * SR)
        b = int(nt["t1"] * SR)
        nxt = notes[i + 1] if i + 1 < len(notes) else None
        legato = nxt is not None and abs(nxt["t0"] - nt["t1"]) < 1e-3
        f_target = 440.0 * 2 ** ((nt["midi"] - 69) / 12.0)
        f_from = 440.0 * 2 ** ((prev - 69) / 12.0) if prev else f_target * 2 ** (-0.6 / 12)
        detune = rng.uniform(-15, 15)                       # a hummer is never exactly in tune
        for k in range(a, min(b, n)):
            tt = (k - a) / SR
            left = (b - k) / SR
            glide = min(1.0, tt / 0.05)                     # 50 ms scoop into the note
            f = f_from + (f_target - f_from) * (1 - (1 - glide) ** 2)
            vib = 22 * math.sin(2 * math.pi * 5.4 * tt) * min(1.0, tt / 0.35)
            f *= 2 ** ((vib + detune) / 1200.0)
            phase += 2 * math.pi * f / SR
            att = min(1.0, tt / 0.04)
            rel = min(1.0, left / (0.05 if legato and nxt["midi"] != nt["midi"] else 0.09))
            env = att * rel * (0.85 + 0.15 * math.sin(2 * math.pi * 0.7 * tt))
            s = 0.0
            for h in range(1, 9):                           # nasal hum: strong low harmonics, fast roll-off
                s += math.sin(h * phase) * (1.0 / h ** 1.6) * (1.4 if h == 2 else 1.0)
            s += rng.gauss(0, 0.02)
            lp += 0.35 * (s - lp)
            x[k] += 0.28 * env * lp
        prev = nt["midi"]
    return x


def write_wav(path, x):
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(b"".join(struct.pack("<h", int(max(-1.0, min(1.0, v)) * 32000)) for v in x))


def main(argv):
    if not argv or argv[0].startswith("-"):
        sys.exit(__doc__)
    out = argv[0]
    opts = dict(zip(argv[1::2], argv[2::2]))
    tune = opts.get("--tune", "ode")
    bpm = float(opts.get("--bpm", 100))
    tr = int(opts.get("--transpose", -12))
    notes, total = notes_of(tune, bpm, tr)
    write_wav(out, render(notes, total, int(opts.get("--seed", 1))))
    with open(out[:-4] + ".json", "w") as f:
        json.dump({"tune": tune, "bpm": bpm, "transpose": tr, "notes": notes, "duration": round(total, 3)}, f, indent=1)
    print(out, len(notes), "notes", round(total, 1), "s")


if __name__ == "__main__":
    main(sys.argv[1:])
