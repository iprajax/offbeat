# Genre atlas and DNA profiles (`lab/genre.py`)

No model, no GPU. The atlas is `lab/data/genres.json`: 61 genres in 14 families, each with tempo, feel, playable drum
grids (158 named variants), harmony (scales, ragas with scale degrees, Roman-numeral progressions), melody, form,
instruments, vocals, lyric conventions, mix targets, a valence/arousal position, a YuE2 style line, pitfalls and
fusions. It names no real artists, composers, bands or films.

Families: Punjabi · Devotional & Sufi · Hindustani & light classical · Carnatic · Filmi & Indian pop · Regional folk &
dance · Indo-fusion · Afro, Caribbean & Latin · Hip hop · Soul & groove · Electronic · Pop & rock · Roots & jazz ·
Screen & ambient.

## What you can do

- **Browse** the atlas (Genre atlas button). Search matches names, aliases, tags, instruments, ragas, moods and themes.
- **Use this genre** fills Create: the style line (with `{language}` filled in), BPM, key, the genre's section plan,
  lyric tips (with your topic if you give one), the structure template and a master preset.
- **Genre match** (Emotion view → Understand) ranks the closest genres for an analysed song and scores it against one
  genre or profile on nine parts, with advice for each part that falls short.
- **DNA profiles**: pick analysed songs that belong together. The profile averages them: tempo range, swing, mean
  step grids, chord loops as Roman numerals, tonal balance, stem balance, loudness and LRA, the emotion path, the
  typical form and the audio tags. You can then measure new songs against it or start a song from it.

Everything is read from `analysis.json`. Run **Analyze emotion** on a song first.

## How the scores work

Each part is scored 0-100:

| Part | Compares |
|---|---|
| tempo | BPM against the range. Half or double time counts, at a small cost. Compound metres also allow 3:2. |
| swing | `groove.offbeat_position` against `feel.offbeat` (0.50 straight, 0.67 triplet). 0.12 off scores 0. |
| groove | Measured 16-step kick, snare/clap, hats and bass against the genre's grids, taking the best variant and the best beat phase. |
| harmony | Minor tonic, chord colour (7ths, 9ths, sus), chord changes per bar, and the chords as Roman numerals against the genre's progressions. |
| tone | Seven-band balance relative to the Mid band. |
| balance | Drum and bass stems against the vocal, in dB. |
| loudness | LUFS, and LRA against the range. |
| emotion | Mean valence and arousal. Against a profile, the shape of the path is compared too. |
| form | Section order and length in bars. |

`classify` also uses what the audio tagger heard (`dna.hears`) and returns `confidence`.

Limits:
- Talas and 12/8 cycles get no groove score: the analysis grid is 16 steps of 4/4. They are still scored on tempo, swing and the other parts.
- Harmony comes from the score's chords, so a take without a score gets no harmony score.
- Balance needs the stem split and a real vocal.

## Measured on this Mac (2026-12-05)

Timings:
- classify: 39 ms (all 61 genres)
- match: 4 ms
- profile-build: 25 ms for 5 songs
- atlas load: 6 ms

Classify on the 15 analysed library songs:
- Every song marked `high` confidence is right:
  - SAANJH reference → Punjabi afro fusion, 80 vs 64.
  - Ek Naya Raag → Indo house, 84 vs 74.
  - All 7 groove-rebuilt Saanjh variants → Punjabi afro fusion.
- The misses are all `low`:
  - The raw YuE2 "source" takes, which asked for afro house but did not get the groove. The tagger hears R&B and tender music, and they land on filmi 90s melody, soul or R&B.
  - The thumri cover, measured at 120 BPM straight with no chords and tagged R&B.
  - A 40-second groove test with almost no measurable drums.

The ranking is stable when the weights change. Both anchors stay first with tags removed, with equal weights, and
without groove, emotion or harmony.

Synthetic check: an analysis built from each genre's own data classifies as that genre for 61 of 61. With noise added
(tempo ±6%, bands ±3 dB, emotion ±0.15, grids ±0.2, half the tags dropped), 183 of 183 runs still put it first.

The closest pairs are true siblings:
- Hindustani instrumental and khayal
- disco and filmi retro disco
- reggaeton and dancehall
- Punjabi pop and desi hip hop

Example profile "Saanjh sound" (5 songs from project Saanjh variants):

> 91-102 BPM (mean 95.4) · swung 0.59 · minor · loop i – bVI – bVII – i · tense · -11.7 LUFS, LRA 9.2

Match against it:

| Song | Score |
|---|---|
| Groove-rebuilt version | 89-91 |
| Raw sources | 52-69 |

For the raw sources the advice is:
- rebuild the groove on `song:<reference>`;
- bring Sub and Bass up about 6 dB;
- drums up 5 dB and bass up 10 dB against the vocal;
- master to about -11 LUFS.

## Editing the atlas

Edit `lab/data/genres.json` by hand. Its `about` block defines every field. Then run
`python3 -m unittest tests.test_lab_genre`. The test checks:
- every field is present and filled;
- grid lengths match `steps`;
- tempo, swing and emotion ranges;
- the emotion words come from `emotion.WORDS`;
- the progressions parse;
- fusion targets exist;
- presets and templates are known;
- no real names appear.

It also checks that every genre still classifies as itself.
