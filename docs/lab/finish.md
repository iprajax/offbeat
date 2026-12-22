# Finishing tools

Two tools for the last mile of a song:

| Tool | What it does | Time for a 1:30 song |
|---|---|---|
| **Air** | Adds a generated top octave above a crossover (default 9 kHz). Everything below it is the original, bit for bit before mastering | about 7.5 min (wide top end, both channels); about 4 min if centred; seconds for a second `amount` (cached) |
| **Extract** | Pulls one described sound ("sitar", "female vocal", "drums") out of the song as an extra stem plus the residual | about 2.5 min for a 2:49 song |

## Air

`POST /api/generate {"kind": "air", "song": "<id>", "amount": 0.5, "crossover_hz": 9000}`
→ `{"song": <new id>, "bands_before", "bands_after", "lift_db", "null_db", "mono", ...}`. Saves a new version
titled `<title> · air` with an `air.json` report; the original is never touched.

- **Why**: YuE2 renders have a dull top end (Ek Naya Raag's highs sit 13.8 dB under the mids; the reference
  track's sit 10.1 dB under). An EQ boost only lifts the hiss that is there; the model (UniverSR) generates real highs.
- **How**: the song is band-limited to below the crossover and the model regenerates everything above it at
  48 kHz, in 15 s chunks overlapping by 0.5 s with an equal-power crossfade (no seams). Its output is
  level-matched to the song in the 2–6.8 kHz band both share, high-passed with a linear-phase FIR whose transition
  ends at the crossover, time-aligned, and added to the original. Then it is mastered (`transparent` preset by
  default, same loudness as before).
- `amount` 0.05–1: 0.5 adds the highs at the level the model predicts, 1.0 is 6 dB hotter.
- `crossover_hz` 6000–16000. `stereo`: `auto` (mid only when the top end is centred, else left and right
  separately), `lr`, `mid`. `preset`, `target` (LUFS), `seed` are optional.
- **Checks on every run**: the null test (mix minus original, below the crossover, relative to the original there)
  must be under −40 dB or the job fails; band levels before and after; mono fold-down lift and L/R correlation.
- Generated highs are cached in `air-cache/` per song, so trying another `amount` skips the model.

### Measured on Ek Naya Raag (`20261203-223845-bf57`, 1:30, M5 Air)

Amount 0.5, crossover 9 kHz, model input 16 kHz, `lr` mode (side is only 8.4 dB under mid above 2 kHz).

| Band (dB RMS) | Sub | Bass | Low-mid | Mid | Presence | Brilliance | Air |
|---|---|---|---|---|---|---|---|
| Before | −23.0 | −21.1 | −27.4 | −24.4 | −34.9 | −38.2 | −49.8 |
| After (mastered) | −23.0 | −21.1 | −27.4 | −24.4 | −34.9 | −37.2 | −47.1 |

- Lift: **Brilliance +1.0 dB, Air +2.8 dB** (mono fold-down: +1.2 / +2.9 dB).
- Null test below 9 kHz: **−117 dB** before mastering (limit −40), −47.5 dB after the transparent master
  (the limiter touches peaks).
- Mono: L/R correlation 0.594 → 0.595; the highs alone 0.43 → 0.59 (the generated highs are a little more centred).
  Loudness −13.5 LUFS, true peak −1.2 dBTP, unchanged.
- Time: 430 s generating (2 channels × 90 s, about 2.4 s per mono second), 440 s total. Peak memory 0.9 GB.
- Kept as an example in project "Lab tests": `20261205-184219-303a` ("Ek Naya Raag · air").

What the numbers cannot tell: whether the new highs sound natural. Sampler settings were chosen by spectral
distance to a real full-band clip (rk4, 2 steps, no guidance), not by ear.

## Extract

`POST /api/generate {"kind": "extract", "song": "<id>", "prompt": "sitar", "anchors": [["+", 0, 20]]}`
→ `{"song": <same id>, "stem": "x-sitar", "rms_db", "peak_db", "residual_rms_db", "mix_rms_db", "silent", "url"}`.

- Writes `stems/x-<slug>.wav` and `stems/x-<slug>-residual.wav` (mono 48 kHz) and lists them in
  `stems/extracts.json`. `stems/stems.json` (the 6-stem split) is never touched.
- `GET /api/x/finish/extracts?song=<id>` → `{"extracts": [{name, prompt, url, residual_url, rms_db, peak_db,
  created, ...}]}`; only stems whose files exist are listed. Running the same prompt again replaces that stem.
- `anchors` (optional): `["+", start, end]` marks where the sound plays, `["-", start, end]` where it does not.
- Long songs are processed in 30 s chunks overlapping by 1 s, crossfaded.
- The model is SAM Audio (Meta SAM License; its T5 text encoder has its own licence). `tools_used` gets `sam_audio`.

### Measured

On the reference track (`20261205-065033-ref0`, 2:49, sitar intro then a Punjabi rap over drums and bass), M5 Air:

| Prompt | Stem level | Time | What it actually is (correlation with the 6-stem split, 40–80 s) |
|---|---|---|---|
| `drums` | −16.5 dB RMS (mix −13.0), active from 0:20 | 149 s, 4.4 GB max RSS | **the drums**: waveform corr 0.96 with the drums stem, 0.00 with vocals and bass. Residual is bass + vocals (0.91 with bass) |
| `sitar` | −18.7 dB RMS, silent (−116 dB) in the 0:00–0:20 intro where the sitar plays | 158 s, 4.4 GB | **not the sitar**: mostly the beat (0.55 with drums, 0.38 with bass, 0.01 with guitar). Deleted |

Earlier 30 s tests on the intro: "sitar playing", "plucked string instrument" and "sitar" with a `+` anchor over the
sitar all returned silence there. "guitar" and "string instrument" caught a little of it (−40 / −31 dB against a
−26 / −20 dB mix) but also everything after 0:20. Broad sources (drums, vocals, bass) work; a quiet, named
instrument in a short intro did not.

Every extract records `profile_db` (RMS per 5 s), `active_share` and `active_from` so a stem that is silent where
the instrument should be (or loud everywhere) is visible without listening.
