# Song insight

Four ways to see inside a song, all from the audio the studio already has:

- **Structure map**: where the music repeats and changes. A self-similarity matrix (every beat against every other
  beat), a novelty curve (how much the music changes at each beat), detected sections labelled A/B/C by sound, and
  how well they line up with the sections written in the score.
- **Chords and MIDI**: the chord timeline with Roman numerals, chords from outside the key, cadences, a one-line
  harmony summary, and a MIDI file (melody, lead, chords, bass, drums) to open in any DAW.
- **Instrument timeline**: what plays when, from an audio tagger run over short windows.
- **Sounds like**: library songs that sound closest to this one, with a reason, a near-duplicate warning, and a 2-D
  map of the whole library.

Contract (endpoints, shapes): `docs/LAB2.md` → "### insight". Code: `lab/insight.py` (server, stdlib) and
`tools/insight_features.py` (numpy, run through `uv`). Only the instrument timeline runs a model (the CED tagger,
22 MB, Apache-2.0); everything else is CPU work of a second or three per song, cached in the song folder.

## Use it

| What | Call |
|---|---|
| Structure map | `GET /api/x/insight/structure?song=<id>` (first call ≈ 2-4 s, then cached) |
| Chords | `GET /api/x/insight/chords?song=<id>` (`source=score\|transcribed\|audio` to pick) |
| MIDI | `GET /api/x/insight/midi?song=<id>` → `url` to download (`align=score` puts score bar 1 at 0 s) |
| Instrument timeline | `POST /api/generate {"kind": "instruments", "song": "<id>"}`, then `GET /api/x/insight/instruments?song=<id>` |
| Sounds like | `GET /api/x/insight/similar?song=<id>&n=6` |
| Library map | `GET /api/x/insight/library-map` |
| Index the library | `POST /api/generate {"kind": "insight-index"}` (songs not yet indexed; `fresh: true` redoes all) |

Files written into the song folder (never anything else): `insight_features.json` (beats, matrix, chords, vector),
`insight_vector.json` (the compact sounds-like vector), `insight_instruments.json`, `insight.mid`.
They are rebuilt automatically when `song.wav` changes or the tool version moves on.

## How it works

**Beats.** Onset strength from a 64-band log-mel spectrogram, tempo from its autocorrelation (held within 4% of the
song's measured or written tempo when one exists), beats from a dynamic-programming tracker. Downbeats: the beat
phase where the harmony changes most.

**Structure.** Per beat: 12-bin chroma (tuning-corrected) and 14 MFCCs (timbre and loudness), each joined with its
neighbours over one bar, **centred on the beat**. Self-similarity is the cosine of those vectors (half harmony, half
timbre), rank-normalised so every song uses the full 0-100 range. Novelty: a Gaussian checkerboard kernel slid down
the diagonal at 4 and 2 bars; peaks at least 4 bars apart become boundaries, snapped to the nearest downbeat. Each
segment is compared with every other along the aligned diagonal; segments that match well (≥ 0.78) share a letter.

**Score comparison.** The written score's `%` section labels give times in score seconds; the audio runs ahead
of it by `song_lead()` (first chord of the score, or measured by the take check), so each is moved earlier by that. A score boundary counts as found when a detected boundary lies within one bar.
`chance_recall` is what the same number of boundaries dropped at random would score.

**Chords.** Source, best first: the written score (YuE2 songs), a transcription in `analysis.json` (songs without
their own score), or chords read from the audio. Audio chords: chroma of the pitched stems (bass, guitar, piano,
other; the whole mix when there are no stems), major/minor triad templates plus the bass note, a small nudge toward
the triads of the song's key, and a smoothing pass that makes changes cost something. Roman numerals follow the pop
convention: in a minor key the degrees are counted from natural minor (i, ii°, III, iv, v, VI, VII), so the classic
loop reads `i–VI–III–VII`. A chord is diatonic when its notes are in the key (in minor, V and vii° from harmonic minor
count); otherwise it is **borrowed** (from the parallel key, or Dorian/Mixolydian/Phrygian/Lydian), a **secondary
dominant** (a major chord a fifth above a chord of the key: V/V, V/vi...), or **chromatic**. Cadences: authentic
(V→I), minor-v (v→i), plagal (IV→I), subtonic (VII→i, the Aeolian/Mixolydian cadence), leading-tone, deceptive
(V→vi/VI), half (a bar or more on V before a section boundary). Loops count rotations together, starting from the
tonic when it is in the loop.

**MIDI.** Type 1, 480 ticks a quarter, the score's tempo (or the measured one). Tracks: `melody` (the score's Vocal
voice), `lead` (its Ins voice), `chords` (block chords around middle C), `bass` (chord roots, on the bass pattern's
steps when the song has an analysed groove), `drums` (channel 10: kick 36, clap 39, closed hat 42, from the analysed
step grids, laid on the detected beats, silent where the drum stem is). `align=audio` (default): 0 s is the start of
the audio, so the file lines up with `song.wav` in a DAW; `align=score`: score bar 1 is at 0 s (the audio then starts
`song_lead()` seconds in). The ABC reader handles key signatures, bar accidentals, ties, tuplets, broken rhythm, chords (top note)
and multi-bar rests; every written file is read back and its note counts and tempo checked (`check.ok`).

**Instrument timeline.** The CED tagger (AudioSet, 527 labels) runs over 3 s windows every 2 s, one model load per
source, on the mix and on each separated stem that is not silent. Labels are grouped (vocals, drums, tabla, hand
percussion, bass, guitar, sitar/zither, flute/woodwind, piano/keys, organ/harmonium, synth, strings, brass,
bells/mallets); a group's score is its best label's probability, taken over the mix and the stems that can carry it
(vocals from the vocal stem, sitar from "other" or "guitar", and so on). When the song has stems, **vocals, drums and
bass take their on/off from the stem's level** (on = within 18 dB of the mix and above -50 dB; `source: "stem"`),
with the tagger's score kept alongside; every other group "plays" when its tagger score is ≥ 0.1
(`source: "tagger"`). Why: on the test song the tagger called the drum kit in 11% of windows and the bass in 14%
while those stems played in 61% and 100% (it hears "house music", not its parts). AudioSet has no dhol, harmonium or
bansuri: they show up as drums, organ/accordion and flute.

**Sounds like.** Per song: tempo, key, tonal balance (6 bands relative to the total), spectral centroid, onset rate,
pulse clarity, MFCC mean and spread, loudness and LRA (from the meters), valence/arousal (from the emotion map),
groove (analysed kick/clap/hat grids and off-beat position), tagger label means, and a chroma fingerprint (2 frames a
second). Part scores 0-100: tempo (half/double time counts as close), key (same 100, relative 85, parallel 70, then
by distance on the circle of fifths), timbre (MFCCs, z-scored over the library), tone, loudness, mood, groove, tags.
Overall = weighted mean of the parts both songs have (timbre 24, tempo 15, groove 13, key 12, tone 12, mood 10, tags 8,
loudness 6). **Near-duplicate**: overall ≥ 88, timbre ≥ 85 and the chroma fingerprints match ≥ 0.9 at some lag
within 5 s. Results from the same lineage (a version, master or remix of the same parent) are marked
`relation: "version"`. The library map is a PCA of the vectors (numpy, via uv).

## Measured (M5 Air, 2026-12-05)

**Speed.** Feature extraction 0.6-1.5 s a song (90-245 s songs; a bit more with stems), including `uv` start-up;
then every GET answers from the cache: structure 2 ms, chords 6 ms, MIDI 18 ms, similar 0.3 s (fingerprint check
against the whole library), library map 0.2 s (then cached). `insight-index` over the whole library: 67 songs in 49 s,
peak RSS 668 MB. `insight_features.json` ≈ 100-250 KB a song, `insight_vector.json` ≈ 4-10 KB.

**Structure vs. the written score** (23 original YuE2 songs with scores, 115 score boundaries, tolerance ±1 bar):
recall **67%** (77/115) against **21%** for the same number of boundaries placed at random; precision 56% (many
"extra" boundaries are real changes inside a long written section, e.g. the second half of a chorus). Median offset
of a hit: +0.1 s. Same-name score sections get the same letter (and different names different letters) in **77%** of
388 section pairs. Test song Ek Naya Raag: both score boundaries found (0.6 s and 0.4 s late), form `A B C D C`
(intro, verse, chorus, chorus variant, chorus), label agreement 100%.
What moved the numbers: centring the one-bar feature stack on the beat (recall 51% → 67%, it had been finding every
change about a bar early); kernel size, harmony/timbre weights and the peak threshold changed recall by at most ±3
points. Snapping to the score's own bar grid made it *worse* (57%), so downbeats come from the audio.

**Chords.** The audio reader against the written chords of the YuE2 songs (per 0.25 s): exact (root + major/minor)
**43%** mean, 46% median, root only 54% (21 songs). Best on clear pop/house songs (Ek Naya Raag 88%, Pardesi Shaam
82%, groove test 77%); worst where YuE2 plays open fifths or a different mode from the one written (Haridwar/Surya
Udaya takes: root ~50%, exact under 12%: the audio sounds major where the score says D#m). What moved it: chroma from
the pitched stems instead of the mix (+3 points), a 0.04 nudge toward in-key triads (+4 points; it decides chords with
no third). The written score is what YuE2 was *asked* to play, not ground truth, so these numbers mix reader errors
with the model not following its score. Key: audio estimate equals the score's `K:` in 15/25 songs, same tonic or
relative/parallel in 20/25 (the misses are mostly D#m written, Eb major heard).

**MIDI.** The ABC reader gives exactly the same note count as `abc2midi` for both voices of all 63 scores in the
library. Every export is read back; the test song: melody 151, lead 114, chords 54, bass 369, drums 369 notes,
tempo 122, `check.ok` true (drums gated off in the verse and breakdown, where the drum stem is silent).

**Sounds like / near-duplicates.** Fingerprint match on all 2,536 pairs of unrelated songs: median 0.70, max 0.905.
On parent/child pairs that keep the same performance (master, air, ear candy, layer, stereo fix, tuning, remix,
reference match, arc shaping, vocal clarity, partial redo/replace/extend): 0.953-1.0. New takes of the same score
(`song` kind), covers, remakes, restyles: 0.75-0.917. So `duplicate` (fingerprint ≥ 0.95) flags the same recording
however it was mixed, and never fired on an unrelated pair. A radio edit (0.926) and a key/tempo change (0.82) are
*not* flagged. Overall scores: same-performance versions 80-100, unrelated songs mostly 35-70.

**Instrument timeline.** CED tiny: about 10 ms per 3 s window plus ~2 s load per source on an idle GPU (20 windows
in 1 s; peak footprint 8 MB plus the model); while other jobs loaded the machine it ran at up to 0.45 s a window (test
song, mix + 5 stems, 264 windows: 122 s). Tagger vs. stem energy, per window (on = stem within 18 dB of the mix):

| Song | vocals | drums | bass |
|---|---|---|---|
| Ek Naya Raag (Indo house; mix + stems tagged) | 73% agree, r 0.47 | 50%, r 0.44 (tagger on 11% vs stem 61%) | 14%, r -0.06 (tagger 14% vs stem 100%) |
| Kaali Aankhen classical (mix only) | 52%, r 0.46 (37% vs 84%) | 49%, r 0.22 (0% vs 51%) | 16%, r 0.06 (0% vs 84%) |

So the tagger under-calls the parts of a full mix: it names the style ("house music", "tender music") rather than the
drum kit or the bass. That is why vocals, drums and bass take their timeline from the stems when a song has them.
The tagger-only groups (synth, strings, sitar, flute, keys, bells) are low-confidence hints: on the test song
synth 32%, strings 23% of windows; on the classical cover flute, keys and strings each 5%, and no sitar or tabla
label crossed 0.1 even though the style asks for them. Treat them as "heard at some point", not as a mix sheet.

## Weak spots

- Section boundaries miss a third of the written ones, mostly where YuE2 does not change the arrangement at a written
  label (verse → chorus over the same loop). Extra boundaries are often real changes inside a long section.
- Audio chords: open fifths and modal ambiguity (written D#m, heard Eb major) dominate the errors; the written score
  is what YuE2 was told, not proof of what it played.
- Downbeats come from harmonic change and bass onsets; a song that changes chords off the bar line can be a beat or
  two off (structure boundaries are snapped to them).
- One tempo per song (no tempo map): long songs that drift will slide against the MIDI grid.
- The instrument tagger is weak on full mixes (above); dhol, harmonium and bansuri have no AudioSet label.
- Sounds-like weights are hand-set; the library is small (73 songs), so scores are relative, not absolute.
