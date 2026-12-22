# Raga and taal lenses (`lab/raga.py`)

No model of its own. The raga lens reads the separated lead vocal (the studio's vocal separator runs first only if the
song has no `stems/vocals.wav`); the taal lens reads drum onsets. Everything else is CPU: about 1-2 s per song for
the raga job once the pitch is cached, 1-2 s for the taal job.

## Raga lens (Emotion → Understand)

What you get: the likely Sa (tonic), a pitch-class histogram relative to Sa (12 bins, and 72 bins of 16.7 cents for
the fine shape of each swara), the top three ragas with a 0-100 score, confidence and evidence in words ("komal Ga and
Pa strong", "tivra Ma absent", "phrase P m g m heard 3 times (3.9x what chance predicts)") plus what counts against
each, the closest thaat and a Western scale name, the same lens on the written vocal line (score), and the top raga
per section. When the evidence is weak the verdict says so: **"Closest: Kafi thaat with Sa = A ... Not one raga with
confidence"**. That is the normal answer for film, pop and fusion melodies; it is not a failure.

Change Sa: `GET raga?song=<id>&tonic=D` rescores at another Sa in about 0.1 s from the cached pitch (nothing saved).

### How it works

1. **Pitch**: `tools/f0_track.py track` (YIN + Viterbi, 50 fps) on the vocal stem, cached in `raga_f0.json`. Held
   frames (pitch steady within 25 cents) build the histogram; glides do not. The singer's tuning offset from A440 is
   the circular mean of the held frames. The contour is cut into notes (a semitone held 80 ms or more) and phrases
   (gaps of 0.25 s).
2. **Sa**: each of the 12 semitones is tried. Score = best raga fit at that Sa (45%) + how much that note is sung
   (20%) + the backing's sustained pitch classes (a drone or pedal on Sa and Pa, or Sa and Ma; 25%; from
   `tools/raga_chroma.py` on the instrumental stem, cached in `raga_chroma.json`) + phrase endings on it (13%) + Pa or
   Ma present (7%) + the score's key (7%). A Sa that is hardly sung is penalised.
3. **Each raga** (`lab/data/ragas.json`, 51 ragas): allowed-note share (30%), foreign notes over 1.5% each (20%),
   coverage of its own non-weak notes (20%), vadi and samvadi prominence (10%), pakad phrases (15%: count vs. what the
   singer's own note-to-note habits predict, so a phrase only counts if it is more common than chance) and notes the
   raga skips going up actually approached from above (5%). Light ragas (Pilu, Pahadi, Sindhu Bhairavi, Dhani) allow
   many notes, so they must also show their colour notes and score x0.93.
4. **Confidence**: high = score 80+ and 6+ ahead of the next raga; medium = 68+ and 3+ ahead; else low. Ragas with
   identical notes (Asavari / Jaunpuri, Bhupali / Deshkar) differ only in phrasing and vadi, so they often sit close.

### Measured

Synthetic singing (`tests/test_lab_raga.py` helper: phrases drawn from each raga's own aroha, avaroha and pakad, with
vibrato, pitch noise and glides; 51 ragas x 3 seeds = 153 runs):

| Check | Result |
|---|---|
| right raga first, Sa given | 146 / 153 (95%); top 3: 152 / 153 |
| misses | Pahadi → Shuddh Kalyan (3), Pilu → Patdeep (3), Asavari → Jaunpuri (1, same notes) |
| Sa found, with a drone in the backing | 153 / 153 |
| Sa found from the voice alone | 123 / 153 (80%) |
| pentatonic rotations (Bhupali / Durga / Malkauns share one note set) | told apart once the drone fixes Sa |

This is an easy test: the singing uses only the raga's own phrases. Real songs are harder (below).

Library songs:

| Song | Sa (conf.) | Notes sung | Verdict (confidence low) | Top 3 |
|---|---|---|---|---|
| Kaali Aankhen classical `20261203-232322-a9be` | A (medium; D close behind) | S g m P d n N | closest Bhairavi thaat | Bhairavi 73, Pilu 71, Sindhu Bhairavi 70 |
| Ragatrance 11.5 `20261202-195219-5998` | A (low) | S R g m P n | closest Kafi thaat | Kafi 84, Bhimpalasi 81, Darbari Kanada 78 |
| Pardesi Shaam `20261205-080631-517a` | C# (high) | S R g m P n | closest Kafi thaat | Kafi 78, Bhimpalasi 76, Darbari Kanada 75 |

None of these is sung as one raga: they are film/fusion melodies over a minor-family scale, and the lens says so
instead of naming a raga. On Kaali, Sa = A and Sa = D score 83 vs. 78. Set `tonic=D` and Bhimpalasi comes first
with medium confidence (74 vs. 70). The rescore (`GET raga?tonic=`) takes 35-37 ms. Section verdicts wander (Kaali:
Asavari, Sindhu Bhairavi, Chandrakauns, Charukeshi...), because a 20-30 s section holds only a few phrases.
Matching takes 13-20 ms. A job rerun on cached f0/chroma takes 0.2-0.7 s. The first run also tracks f0 on the vocal stem
(the run waited on the engine lock, so that time was not measured separately).

## Taal lens (Groove tab)

What you get: the closest taal with its theka, cycle length, pulse level (one matra per beat, half beat or third of a
beat), the measured bass and treble strength at every matra next to what the theka expects (for a circular display,
sam at the top), the time of every sam, how the beat subdivides (twos/fours vs. threes), and the other candidates.

### How it works

1. **Onsets** at 100 fps in a bass band (< 150 Hz: kick, tabla bayan, dhol dagga) and a treble band (> 1.2 kHz:
   dayan, tilli, snare, hats), from the drums stem (else the instrumental, else the mix).
2. **Beats** by dynamic programming at the analysed tempo (`analysis.json`; else estimated, preferring the score's
   tempo octave), then split into halves and thirds. Each pulse gets its bass and treble strength.
3. **Subdivision**: onset strength at 1/3 and 2/3 of each beat against 1/4, 1/2, 3/4. A reading in thirds needs a
   triplet share near 0.5 or more; without it every song looked like dadra (every song is strong on the beat and weak
   on triplet positions, which is dadra's shape).
4. **Each taal** at each pulse level: how well the pattern repeats every N matras (autocorrelation, 35%), the folded
   pattern vs. the theka's bass/treble weights at the best rotation (50%; the rotation gives the sam), and the tempo in
   matras per minute against the taal's laya range (15%). Confidence uses the margin over the best reading with a
   *different* cycle length (keherwa, dholak keherwa and the dhol chaal are one eight-matra family).
5. **Sam over time**: the rotation is refitted every four cycles, so a section that shifts the downbeat moves the sam.

Western mapping: every entry in `lab/data/taals.json` has a `western` note (keherwa = one 4/4 bar in eighths, dadra =
6/8, rupak = 7/8 as 3+2+2 starting on the open beat, jhaptaal = 10/8 as 2+3+2+3, teentaal = four 4/4 bars with the
third bar khali, deepchandi = 3+4+3+4, bhangra chaal = one 4/4 bar of swung eighths with the dagga on 1, the and of 3,
and 4).

### Measured

Synthetic onset curves played from each theka (jitter + noise; `tests/test_lab_raga.py` and 5 seeds each by hand):
teentaal (in beats and in halves), keherwa (halves), dadra (thirds), rupak, jhaptaal, ektaal, chautaal, dhamar,
deepchandi and the bhangra chaal are each found 5/5 (keherwa vs. dholak keherwa differ by one stroke and may swap).
The sam is found within 30 ms even when the recording starts on matra 9 of teentaal.

Library songs (`taal` job, 0.2-0.5 s each):

| Song | Taal | Pulse | Score / conf. | Margin | BPM | Sam shifts | Triplet share |
|---|---|---|---|---|---|---|---|
| Kaali Aankhen `a9be` (drums stem) | dholak keherwa | half beat | 81 / high | 27 | 120 | 11 | 0.18 |
| Ragatrance 11.5 `5998` (instrumental) | keherwa | beat | 72 / medium | 6 | 121 | 4 | 0.36 |
| Pardesi Shaam `517a` (drums stem) | keherwa | half beat | 74 / medium | 12 | 91 | 4 | 0.21 |

All three are 4/4 songs, so the eight-matra family is the right answer. Sam shifts are where the refit moved the
downbeat: on Kaali the sam jumps by a half bar at fills and section joins (e.g. 16.25 s to 17.27 s).

## Limits

- **A plain 4/4 pop or house groove folds onto keherwa** (or teentaal at a slow matra) almost equally: the lens says
  "closest", and the confidence reflects the margin. It cannot tell a Western backbeat from a tabla theka by sound;
  it only compares where the bass and treble strokes fall.
- Ornaments (meend, andolan, gamak) are smoothed into held notes; a raga defined mainly by how a note is approached
  (Darbari's slow komal Ga, Megh's oscillating Re) is only partly captured.
- The vocal stem must hold a few seconds of steady singing (less than 4 s held: the job refuses). Hummed or chanted
  vocals work; rap does not.
- Sa from the voice alone is right 80% of the time on clean synthetic singing; on real songs without a drone, check the
  candidates (`tonic.candidates`) and set it yourself if you know it.
- Vadi/samvadi and pakads follow common modern teaching; schools differ, and `vadi_note` marks the contested ones.
