# Drum kits, groove engine, ear candy, layers

Real-sounding drum hits generated one at a time by a sound model, then played on a groove measured from a
reference song. Also: transition effects at section boundaries, and a generated texture under a region.
Backend: `lab/kits.py`. Command-line helpers: `tools/groove_beat.py` (render a beat), `tools/groove_match.py` (score).

| Tool | What it does | Model | Time on this Mac |
|---|---|---|---|
| **Kit** | Samples each drum piece several times, cuts out clean single hits, keeps the best plus round-robin partners | Stable Audio 3 Small SFX | 74 s for 10 pieces x 4 takes |
| **Groove** | Replaces a song's drums and bass with a kit played on a template's grid and swing | none (uses a kit) | 25-36 s, plus stems if missing |
| **Candy** | Risers, impacts, downlifters, reverse swells, ambience at section boundaries | Stable Audio 3 Small SFX (or `source: synth`) | 15-17 s for 4 effects |
| **Layer** | A pad, drone or ambience under a region, tuned to the song | SA3 Small Music / SFX, or Magenta RT2 | 12 s (SA Music) to 36 s (Magenta), 20 s region |

## Kits

`POST /api/generate {"kind": "kit", "name": "Dhol room", "style": "punjabi dhol, warm, close mic", "takes": 4}`

- Pieces (default): kick, dagga, tilli, clap, snare, hat, shaker, conga_lo, conga_hi, rim. Optional `bass` (one
  plucked bass note; the groove re-pitches it to the chord roots). `style` is appended to every piece's prompt.
- Each take is 2 s. A take is sliced at its onsets; a hit is rejected if it is silent, runs into the next sound,
  starts inside another sound, or is an echo of a louder hit. The rest are ranked on spectral centroid in the band
  expected for that piece, attack time, and length. Up to two extra takes are made when no take was usable.
- Saved to `outputs/kits/<slug>/<piece>.wav` (+ `-2`, `-3` variants for round-robin), trimmed to the onset, faded,
  peak -1 dBFS, 24-bit, with `kit.json` (scores, features, prompts, rejection counts).
- `GET /api/x/kits/kits` lists kits (the built-in `synth` kit is always there); `POST /api/x/kits/kit-delete {"kit": slug}`
  removes a generated kit. Files are served at `/files/x/kits/<slug>/<piece>.wav`.

Measured (kit `dhol-room`, seed 2026): 40 takes, 71 hits found, 12 takes had more than one onset; all 10 pieces
found a usable hit, 9 of them scored 1.0 on the feature checks (shaker 0.99: 11 of 24 candidates usable).

## Groove

`POST /api/generate {"kind": "groove", "song": "<id>", "template": "analysis:saanjh", "kit": "dhol-room"}`

- Templates (`GET /api/x/kits/templates`): `song:<id>` for every analysed song, `genre:<slug>` from the genre
  atlas, `analysis:<folder>` for reference analyses in `outputs/analysis/`.
- The engine aligns the template's 16-step grids (kick, snare/clap, hats/shaker, bass) to the song's beat, applies
  the measured swing (`offbeat_position`), humanises timing (default 5 ms, per-piece looseness), varies velocity,
  rotates round-robin variants, adds fills at section ends, and plays the bass from the song's own chords.
- It keeps the vocals, guitar, piano and other stems (`keep`), pulls the mix down, then masters (no `loudnorm`).
- Options: `bass` (false keeps the song's bass stem), `swing`, `humanize`, `level_db`, `master`, `keep`.
- `groove_score` in the result measures the rendered drums and bass only. For the full score run Analyse on the
  new version and `python3 tools/groove_match.py <reference analysis.json> <new analysis.json>`.

- Templates from the genre atlas carry `steps_per_beat`: 4 = sixteenths, 3 = compound eighths (12/8, 6/8),
  2 = eighths (swung on the off-beat), 1 = one step per beat (tala cycles such as teentaal: 16 beats per cycle).
  The 4/4 backbeat and the default conga figure are only added to 16-step, 4-per-beat grids.

Measured on the test song (Mitti Di Khushboo, 95 BPM, Punjabi), template `analysis:saanjh`, scored with
`tools/groove_match.py` against the SAANJH reference after Analyse. Tags are mean tagger scores over 0:21-2:01
(the rebuilt part), summed per family.

| | Source song | Synth kit | Generated kit `dhol-room` | SAANJH (reference) |
|---|---|---|---|---|
| groove_match score | 68.2 | **88.7** | 86.9 | 100 |
| kick / bass / hats / snare grids | 0.97 / 0.84 / 0.63 / 0.72 | 0.98 / 0.94 / 0.94 / 0.89 | 0.98 / 0.97 / 0.96 / 0.95 | 1 |
| swing / balance / tone | 0.97 / 0.00 / 0.22 | 0.91 / 0.88 / 0.52 | 0.88 / 0.70 / 0.54 | 1 |
| electronic tags | 0.000 | 0.184 | **0.034** | 0.103 |
| percussion / drum tags | 0.000 | 0.000 | **0.296** (wood block 0.20, percussion 0.06, drum 0.03) | 0.000 |
| groove tags (Afrobeat, Music of Africa, ...) | 0.439 | 0.785 | 0.545 | 0.549 |
| render time (no model) | | 25 s | 36 s | |

What the numbers say: both kits play the reference grid closely (pattern similarity 0.89-0.98). The generated
kit is heard as acoustic percussion (electronic tags fall about 5x versus the synth kit; percussion tags appear
only with it), while its groove tags match the reference's level. The synth kit scores a little higher overall
because the tagger calls it "Afrobeat" more often and its drum level against the vocal is closer to the reference.
None of this is a listening test.

## Ear candy

`POST /api/generate {"kind": "candy", "song": "<id>", "density": 2}`

- Density 1: a riser ending on each chorus downbeat and an impact on it. 2 (default): + a downlifter where a chorus
  ends and a reverse swell into the other sung sections. 3: + reverse swells into every remaining section.
  `kinds` can add `ambience` (a looped room tone under the unsung sections).
- Section times come from the song's sections, aligned to its beat. `level_db` (default -6) sets the effects bus
  against the song. `source: "synth"` makes the effects in code, without the model.

Measured on the test song: 4 effects generated in one job (17 s, peak 2.1 GB). Placement check on the
rendered bus: impacts start 6 ms after the chorus downbeat, risers peak 100 ms before it, reverse swells peak
186 ms before their boundary, downlifters start on it (0 ms).

## Layers (experimental)

`POST /api/generate {"kind": "layer", "song": "<id>", "prompt": "warm tanpura drone, slow and soft", "start": 21.1, "end": 41.1}`

- Engine `auto`: ambience words (rain, vinyl, room tone, ...) use the SFX model, anything else the Music model,
  prompted with "sustained texture, no drums, no percussion, no vocals" and the song's key. `engine: "magenta"` uses
  Magenta RealTime 2 with a piano roll of the song's chords.
- The texture's pitch classes are compared with the song's over the region; a tonal texture is transposed when a
  shift fits clearly better. It is looped seamlessly, band-limited (180 Hz-9 kHz), faded, and set `level_db`
  (default -14) below the song.

Measured on the test song (F sharp minor, 20 s regions):

- Magenta RT2 "soft warm string pad" under the first chorus: follows the chord piano roll; pitch-class match with
  the song 0.75 with no transposition. 36 s, peak 1.7 GB. This is the one to use for tonal pads.
- SA3 Small Music "warm tanpura drone": ignores the key in its prompt. Its pitch classes were anti-correlated with
  the song (-0.28); the best transposition (-4 semitones) only reached -0.18. 12 s, peak 2.2 GB. Use it for
  atonal textures, or check `tuning.fit_after` in `meta.layer` before keeping a result.

## Licence

Stable Audio 3 Small (SFX and Music): Stability AI Community License, free for commercial use under US$1M annual
revenue. Magenta RealTime 2: weights CC BY 4.0 plus the upstream usage terms. The synth kit is plain code.
Versions record `stable_audio` / `magenta_rt2` in `meta.tools_used` and the kit in `meta.kit`.
