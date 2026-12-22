# Mix tools (Mix tab)

Four tools that work on a finished song. Each one makes a new version; the original is never touched.
API contract: `docs/LAB2.md` → "mixpro". Meters: `tools/mixpro_dsp.py` (numpy, run through `uv`).

| Tool | What it does | Time for a 1:34 song (M5 Air) |
|---|---|---|
| **Stem mixer** | Gain, pan, mute and solo per stem (vocals, drums, bass, guitar, piano, other), previewed live in the browser, then bounced and mastered | split about 2-3 min (once per song); preview build about 5 s; bounce about 9 s |
| **Reference match** | Moves tonal balance, stereo width and loudness toward a reference song | about 12 s |
| **Stereo check / fix** | Correlation over time, width and mono loss per band, warnings; fix = mono low end + width | check about 1.5 s; fix about 11 s |
| **Restore** | Codec clean-up with the restoration model (Apollo) | model about 0.5 s per second of audio (44 s for 1:34, 93 s for 2:50) + about 6 s |

## Stem mixer

1. `GET /api/x/mixpro/mixer?song=<id>`. If `stems_ready` is false, run job `mix-prepare` first (it splits the stems).
2. The browser loads the six `preview_url`s (AAC) and mixes them live with Web Audio: one `GainNode` and one
   `StereoPannerNode` per stem, all sources started together.
3. `POST /api/generate {"kind": "mix-bounce", "song": id, "stems": {"vocals": {"gain_db": 2.5}, "guitar": {"pan": -0.35}}}`
   renders the same settings with ffmpeg, using the same pan law, and masters the result (`transparent` at the
   parent's loudness unless `preset` / `target` are given). New version: `<title> · remix`.

How it stays honest:
- The six stems rebuild the mix. `vocals` includes the tiny vocal bleed the instrument splitter finds (-80 dB here),
  and `other` includes the residual. All six at unity null against the original at **-60.6 dB**. The rest is the
  44.1 to 48 kHz resampling of the stems.
- Stems are pulled down 6 dB plus the largest boost before the sum. The sum is float, so it cannot clip, and the
  master brings the level back. Example below: pre-master peak -8.3 dBFS, 0 clipped samples.
- The AAC previews decode with 0 samples of lag against the WAV stems (null -38.7 dB, which is just the codec).

Example `20261205-214754-faf0` (Chann Di Raat · remix): vocals +2.5, drums -1.5, guitar +2 panned -0.35,
piano +3 panned +0.35, other -2. Mastered to -11.6 LUFS / -1.2 dBTP (parent: -11.6 LUFS). LRA went from 11.5 to
9.7 LU with the drums down.

## Reference match

`POST /api/generate {"kind": "ref-match", "song": id, "reference": <song id>}` (or `"upload": <file>`).
Optional: `strength` 0-1, `max_db` (EQ cap, default 4, max 6), `width` (bool), `loudness` (bool).
Use `GET ref-curves?song=&reference=` to preview the plan without rendering.

- Both songs are measured in 28 third-octave bands (31.5 Hz to 16 kHz, long-term power average with silent frames
  gated out). Each curve is levelled on its mean over 50 Hz to 12.5 kHz, so only the *shape* is compared.
- EQ = reference minus song, smoothed over neighbouring bands, re-centred, capped at ±4 dB, linear-phase
  (`firequalizer`). There is no boost above the song's own high-frequency cut-off, because lifting there only
  raises noise.
- Width: the side level above 120 Hz moves toward the reference's side/mid ratio (capped ±3 dB).
- Loudness: mastered to the reference's integrated LUFS.

### Measured: Chann Di Raat → SAANJH (`20261205-065033-ref0`), example `20261205-215644-6874`

| | Before | After | Reference |
|---|---|---|---|
| **Band distance to reference** (RMS dB, 28 bands) | **5.42** | **3.76** (plan predicted 3.51) | 0 |
| Side/mid (150 Hz to 8 kHz) | -10.4 dB | -7.4 dB | -7.6 dB |
| Mean correlation | 0.974 | 0.938 | 0.907 |
| Loudness | -11.6 LUFS | -11.9 LUFS | -11.8 LUFS |
| Crest factor | 11.4 dB | 11.8 dB | 12.8 dB |

The distance stops at about 3.5 dB because of the ±4 dB cap. The song has about 12 dB less deep sub (31-50 Hz)
than the reference and a 125 Hz bump the cap won't fully remove. `max_db: 6` goes further, but that is no longer
a gentle correction. LRA dropped from 11.5 to 8.4 LU: the limiter works harder on the lifted sub. Weak spot: no
dynamics matching (crest stays at 11.8 against the reference's 12.8).

## Stereo and mono check

`GET /api/x/mixpro/stereo?song=<id>` returns correlation over time (broadband and below 120 Hz), and for 10 octave
bands the width (side minus mid), the mono fold-down loss and the correlation. It also returns warnings and a
suggested fix.
Mono loss: 0 dB means nothing is lost, -3 dB means uncorrelated, below -3 dB means parts cancel. Correlation
minima only count moments within 20 dB of the loudest point, because quiet tails make meaningless dips.

Job `stereo-fix` (`mono_below` Hz, default 120, 0 = off; `width` percent, default 100) rebuilds the image in
mid/side. The mid is untouched. The side is high-passed with a linear-phase FIR (-120 dB below 0.8 × the corner),
and width scales the side above the corner. An IIR high-pass was tried first and dropped: a 4th-order one left
7 dB of anti-phase bass at 100 Hz, and the low-end correlation only reached 0.52.

Measured:
- Synthetic bad bass (a 50 Hz tone in opposite phase L/R under mono pink noise, in the unit tests): low-end
  correlation **-0.995 → 1.00**, 63 Hz mono loss **-31.2 → 0.0 dB**, whole-song mono loss -5.5 → 0.0 dB. The
  `bass-phase` warning goes away.
- Chann Di Raat (its bass is already mono, so no warnings): `mono_below 120, width 120` → example
  `20261205-215656-001a`. Side below 63 Hz drops from -50.7/-65.4 to -76.9/-94.6 dB. Side above 250 Hz rises
  1.4-1.6 dB (20·log10 1.2 = 1.58). Side/mid -10.4 → -8.8 dB, mean correlation 0.974 → 0.963, mono loss
  -0.06 → -0.08 dB. Loudness is unchanged at -11.6 LUFS.
- SAANJH (reference): no bass problem (low correlation 0.96) but `corr-dips`: the correlation reaches -0.56 in
  loud passages.

## Restore

`POST /api/generate {"kind": "restore", "song": id}`. Optional: `amount` 0.05-1 (wet share, default 1),
`preset`, `target`. New version: `<title> · restored`, with a `restore.json` report (GET `restore-info`).

- Model: Apollo (`models/Apollo-GGUF/apollo-orig.gguf`, `--task s2s --family apollo`; brew audio-cpp 0.9.7 ships
  only `libexec/model_specs/apollo.json`, no model doc). The model works on 44.1 kHz stereo and keeps the length.
- **Whole-file inference does not fit.** It reserved a 15.1 GB GPU workspace for 94 s and ran for 5 minutes
  swapping before I killed it, so a 3-minute song would not fit in 24 GB. The spec's `audio_chunk_duration_sec`
  request option did not seem to take effect from the CLI (the chunked run allocated about 17.8 GB too). So the
  job cuts its own 10 s parts (1 s overlap), runs them as one `--request-sequence` (one model load, about 1.5 GB
  workspace per part, about 3 s each), and crossfades them back. The output lines up with the input (lag 0
  samples).
- The result is blended with the dry song by `amount`, pulled down 6 dB, and mastered (`transparent`, parent
  loudness).
- Work files live in `outputs/mixpro/.work/<job>`, not `outputs/songs/.work-*`. A studio restart sweeps the
  latter, and it once deleted a running restore's parts.

### Measured (M5 Air)

| | SAANJH (YouTube source, codec low-pass) | Chann Di Raat (YuE2 render) |
|---|---|---|
| Example | `20261206-071814-feec` (kept) | deleted (see below) |
| Model time / RTF | 92.8 s for 169.5 s / 0.55 | 44.3 s for 94 s / 0.47 |
| Level above 16 kHz (re whole) | **-74.9 → -51.3 dB** (refilled above the codec cut) | -43.1 → -51.4 dB |
| Level above 10 kHz | -31.8 → -31.1 dB | -34.6 → -37.2 dB |
| Spectral flatness 6-16 kHz | 0.233 → 0.240 | 0.289 → 0.232 |
| Null vs original (raw / best gain) | -17.4 / -17.5 dB (8 kHz band -16.2, 16 kHz band -10.5) | -18.8 / -22.4 dB (16 kHz band -3.8) |
| Crest factor | 12.8 → 11.8 dB | 11.4 → 11.4 dB |

What the numbers say: on a codec-damaged source, Apollo adds real content above the 16 kHz codec cut and slightly
lifts the top end. On a clean YuE2 render it does the opposite. It treats the render's hissy top octave as noise
and takes it down (8 dB above 16 kHz, 2.6 dB above 10 kHz, flatter → more tonal). The null of about -18 dB means it
changes the whole spectrum a little, not only the top. I can't listen, so whether that sounds cleaner or duller is
open. Use `amount` 0.3-0.5 to blend.

