# Emotion arc

Choose how a song should feel over time, then either plan a new song around that path or push a finished song
toward it. No model is used: everything here is ffmpeg plus the studio's valence/arousal measure (`emotion.py`).

An arc is a list of points `[time 0..1, valence -1..1, arousal -1..1]`. Time is a share of the song, so the same arc
fits any length. Arousal is energy (quiet to intense); valence is mood (dark to bright).

| Tool | What it does | Time |
|---|---|---|
| **Presets** | Seven built-in arcs, plus "Like <song>" for every analysed song | instant |
| **Plan** | Turns an arc into sections in whole bars, style words and a lyric skeleton for Create | instant |
| **Fit** | Scores how closely a song follows an arc, section by section | under 1 s (first time), then cached |
| **Shape** | Rides the stem faders of a finished song toward the arc and saves a new version | 17-40 s for a 1:34 song |

## Presets

`GET /api/x/arc/presets` returns `slow-burn`, `wave`, `drop`, `plateau-release`, `rise`, `fall`, `journey-return`,
and one `like:<song id>` for each song that has an emotion map (its own measured path, in 24 steps, lightly smoothed).

Anywhere an arc is asked for you can pass a preset slug, `like:<song id>`, or your own `{"points": [[t, v, a], ...]}`.

## Plan a song

`POST /api/x/arc/plan {"arc": "slow-burn", "duration": 150, "bpm": 96, "meter": "4/4", "genre": "bhangra"}`

- Sections use the tags the model sings from: `[Intro] [Verse] [Pre-Chorus] [Chorus] [Bridge] [Interlude] [Outro]`.
  Each is a whole number of bars at the tempo, and together they fill the length to within two bars.
- With a `genre` from the genre atlas, the genre's own form is laid on the arc. Without one, the built-in form that
  follows the arc most closely is chosen (verse-chorus, cold open, build, late bloom, drop, strip down, swells, arch,
  hold and release). Section lengths stretch so that quiet roles sit where the arc is low and choruses where it peaks.
- Each section comes with the arc's mean valence and arousal there, a mood word, energy 1-5, a density word
  (sparse, light, medium, full, dense), whether it is sung, how many lines to write, and an arrangement hint.
- `style_additions` is a comma-separated phrase to append to the style prompt. `lyrics_skeleton` has the tags with
  placeholder lines in parentheses: replace every one before generating, because anything left in the box is sung.
- A plan is a request. The model follows section tags well, and follows energy words loosely: check the result with Fit.

## Fit

`GET /api/x/arc/fit?song=<id>&arc=rise` (without `arc` it uses the target saved with `POST /api/x/arc/set`).

- `score` 0-100 = 45% shape (correlation of the song's arousal with the arc) + 40% arousal distance
  + 15% valence distance. Above 70 follows the arc closely; under 30 does not follow it.
- `sections` lists target and measured arousal per section and `delta` (measured minus target): positive means the
  section is more intense than the arc asks.
- `series` has both curves second by second for drawing.

## Shape a finished song

`POST /api/generate {"kind": "arc-shape", "song": "<id>", "arc": "slow-burn", "strength": 1.0}`

What it changes, per section, each as a slow fader ride:

- the level of each stem: drums up to ±6 dB, bass ±5, other instruments ±4.5, vocals -2.5 to +4.5;
- brightness: the band above 2 kHz, up to ±4 dB;
- nothing else. Notes, chords, timing and words are untouched, and the original song is never overwritten.

How it works: it measures the song, computes how far each section is from the arc, moves the faders, measures the
rendered result and corrects, up to five rounds, keeping the best one. Then it masters (tone chain, static gain,
true-peak limiter; never `loudnorm`) and measures the fit again on the mastered file. That last number is the one reported.

- `strength` 0-1 scales every limit (0.5 = at most ±3 dB on the drums).
- Fader moves across a section boundary take 0.5-2 s (one bar, clamped): a rise finishes on the boundary, a fall starts
  at it. Inside long sections the fader glides. Gain changes are applied every 256 samples, so there are no steps.
- `master`: left out or `"auto"` uses the Transparent preset at the loudness (-16 to -10 LUFS) that keeps the most
  contrast. A preset name (`"streaming"`, `"loud"`, ...) uses that preset and its target. `false` skips mastering and
  only applies a peak-safe static gain. `target` sets the LUFS yourself.
- Needs the 6-stem split and runs it when missing (that part uses the separation models and takes a few minutes).
- The new version is titled `<song> · <arc name> arc`, with the moves listed in its notes.

### What it achieved on the test song

Chann Di Raat (1:34), strength 1.0, fit measured on the mastered result:

| Arc | Fit before → after | Arousal distance (RMSE) | Shape (correlation) | Master |
|---|---|---|---|---|
| slow-burn | 13 → 38 | 0.57 → 0.43 | -0.08 → 0.34 | -16.2 LUFS, -1.2 dBTP |
| drop | 18 → 36 | 0.50 → 0.46 | 0.02 → 0.33 | -14.6 LUFS, -1.2 dBTP |
| rise | 25 → 50 | 0.47 → 0.35 | 0.10 → 0.48 | -16.1 LUFS, -1.2 dBTP |
| fall | 15 → 38 | 0.48 → 0.36 | -0.10 → 0.32 | -16.0 LUFS, -1.2 dBTP |
| slow-burn at strength 0.5 | 13 → 24 | 0.57 → 0.49 | -0.08 → 0.12 | -16.0 LUFS, -1.7 dBTP |
| slow-burn, "loud" master | 13 → 29 | 0.57 → 0.54 | -0.08 → 0.32 | -10.2 LUFS, -1.2 dBTP |

### Limits

- Fader rides move the measured arousal by about 0.15-0.3 at most. A song can be pushed toward an arc, not turned
  into a different song: 13 → 38 is a clear change of shape, and still far from a song written for that arc.
- It can only use what is in the song. A section with no drums cannot be made driving; in the test song the last
  section stays quiet whatever the arc asks.
- Valence barely moves (0.16 → 0.16 RMSE on the test song): it depends mostly on the chords, which are not changed.
- Loud, compressed masters flatten the contrast the faders created (38 with the automatic master, 29 with "loud").
  The automatic master may therefore come out quieter than the original.
- The score is a rule-based measurement of level, onset rate, brightness and drum share. It was not checked by ear here.
