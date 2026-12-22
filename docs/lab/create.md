# Create lab: hum to song, take farm, prompt coach (`lab/create.py`)

All songs are made by YuE2 through the studio's own create job (same length guard, take check, metadata, rights).
Endpoints and result shapes: `docs/LAB2.md` → "### create".

## Hum to song (job `hum-song`)

Record or upload a hum, whistle or sung melody (webm/ogg/wav/m4a/mp3; up to 90 s is used), give a style line and,
if you like, lyrics. The studio:

1. decodes it to mono 44.1 kHz, high-passes rumble, levels the peak to -3 dBFS;
2. reads the notes with **ROSVOT** (singing-voice note transcription; pieces of at most 28 s);
3. tempo: `bpm` if given, else a "NN BPM" in the style line, else detected from the note onsets (eighth-note grid
   fit, 60-180 BPM, broad prior around 100). Key: `key` if given, else a key named in the style line (the hum is
   transposed into either), else detected (Krumhansl-Kessler on the hummed pitch classes). `auto` forces detection;
4. snaps the notes to an eighth-note grid and puts the bar lines where long notes start on strong beats and phrases end
   on bar lines; moves the melody by whole octaves into A3..D5;
5. writes a score in the studio's own format (`L:1/32`, Vocal + Ins voices, 4 bars a line): a 1-bar intro (the
   melody's first bar on the Ins voice), then one `% verse` / `% chorus` block per lyric section — each the whole
   hummed melody — as many as fit `max_seconds` (default 45), then a 1-bar outro. Sung sections are labelled
   verse/chorus because YuE2 hums through intro/outro labels;
6. no lyrics → vocables, one syllable per note ("la" in verses, "na" in choruses), one line per phrase;
7. runs the normal YuE2 create job with that score (`cot=melody`), then checks the take as usual;
8. **verifies**: reads the new take's separated vocal with ROSVOT, finds where the singing sits against the score
   (`lag_s`, searched within ±3 s), and compares: `time_locked.exact_pct` (written note vs. the note sung at that
   moment, same pitch class after the best transposition; octave errors folded out), `sequence` (one-to-one
   alignment of the two note lists: note, contour and interval agreement, tolerant of drift) and a **chance** level
   (same rhythm, written pitches shuffled, lag searched the same way). Read exact % against chance %.

The new song is in project "Lab tests 2" with `meta.note = "from a hum · notes read with ROSVOT"`, `hum.wav` (the
cleaned hum) and `hum.json` (notes, tempo, key, score, agreement).

## Take farm (job `take-farm`)

One prompt, `n` seeds (2-8), run one after another under the engine lock. Each take gets the take check; with a
`genre` (or a genre named in the style line) or a `reference` song, each take is also analysed and scored for genre
fit (`genre.match`) and groove (`kits.match`). Takes are ranked by a weighted mean of the parts every take has
(`weights`, default 1 each: qc, lyric, genre, groove). The best take is marked (`meta.farm.best`); it is favourited
only with `favorite_best: true`. Nothing is deleted. `GET farm?id=` returns the ranked table (also while running).

## Prompt coach (GET `coach`)

Reads every library song's style line and outcome (rating, favourite, take-check score, lyric match, farm rank),
counts each distinct prompt once, and reports which tags (comma phrases) and words go with better outcomes: effect,
standard error, z and a plain confidence label. With `prompt=` it rates each term of your draft and suggests additions
and removals, quoting the evidence ("'polished' is in 4 of your 4 best-scoring prompts ..."). Pure stdlib, ~20 ms.

## Measured (this Mac, 2026-12-05/06)

**Note reader on a hum.** Synthetic hum (`tools/create_hum_synth.py`: harmonics, nasal roll-off, 5.4 Hz vibrato,
50 ms scoops, ±15 cent detune; Ode to Joy, 8 bars, 100 BPM, E3 range, 20.6 s):

| Reader | Notes found | Pitch exact | Time |
|---|---|---|---|
| ROSVOT | 30 / 30, no extras | 100 % | 8.3 s in the job (one 219 s outlier under heavy memory pressure) |
| SheetSage2 | no result: killed after 1298 s on the same 20 s file (3.2 GB peak, swap full at the time) | – | – |

SheetSage2 is built for full mixes (melody + chords) and is far heavier; ROSVOT is the reader. Tempo 100.0 and key
C major detected exactly; the bar grid put the first note on the downbeat, 8 bars.

**Hum → song → melody check** (YuE2 q8_0, 8 steps, take check on):

| Input | Song | Wall time | Take check | Follows the hum? (exact % vs chance %) | Sequence note / contour |
|---|---|---|---|---|---|
| Synthetic hum, vocables, 45 s cap → verse + chorus, 44.8 s | `20261206-070507-f716` (kept) | 170 s (notes 8 s, song 126 s, check 20 s) | 95, lyric match 83 | **96.7 % vs 31 %** (lag +0.2 s) | 95 % / 90 % |
| 12 s of a real sung vocal stem (Pardesi Shaam, 0:47-0:59), Punjabi lyrics, tempo detected (155 BPM, wrong: song is 92) | deleted | 94 s | 63 | 69 % vs 32 % (lag −0.8 s) | 97 % / 95 % |
| same, "92 BPM" in the style line | deleted | 242 s (waited for the engine) | 89, lyric match 81 | **85.4 % vs 30 %** (lag −1.0 s) | 100 % / 96 % |

A different tune scored against the synthetic-hum take gives 27 % exact (the "other tune" control), close to chance.
The singing sat 0.2 s late to 1.0 s early against the supplied score, not the 1.4 s lead seen on scores YuE2 writes
itself, so the lag is searched rather than assumed.

**Take farm**: n = 3, 35 s cap, Punjabi bhangra-pop prompt, genre `bhangra`: 439 s in all (each take ≈ 90-100 s
with its take check, analysis ≈ 50 s per take). Ranked 70.4 / 63.9 / 62.7 (qc 95/84/79, lyric 83/76/84, genre fit
33/32/25); margin 6.5. Farm `farm-20261206-070957-795a`, best `20261206-071400-d250`.

**Coach**: 20-30 ms over 69 songs (17 distinct YuE2 prompts with an outcome, 28 songs).

## Weak spots

- Tempo detection from fast, ornamented singing is unreliable (155 vs 92 BPM on the real stem); hums with clear
  quarter/eighth notes are fine. Put the BPM in the style line or pass `bpm`. Half/double tempo is inherently
  ambiguous; both make a playable score.
- The score gives every sung section the whole hummed melody; there is no separate chorus melody unless you hum one.
- Grid is eighth notes (sixteenths with `grid: 4`); triplets and swing are flattened.
- The melody check folds octaves and transposition out, so it measures shape and pitch classes, not register.
  `within_1_pct` flatters stepwise tunes; use `exact_pct`.
- Genre fit for YuE2 takes against the atlas was low (25-33 for bhangra): it ranks takes against each other, it
  does not say the take is good bhangra.
- Coach: with 4 ratings/favourites in the library its outcome is mostly the automatic take check, and language words
  track the checker's ASR. It says so in `caveats`.
