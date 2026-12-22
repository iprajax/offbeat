# Edit lab: key and tempo, radio edit, mashup, harmonies

Module `lab/edit.py`, numeric helper `tools/edit_dsp.py` (numpy, run through `uv`). API: `docs/LAB2.md` → "### edit".
Pitch shifting and time stretching use the **Rubber Band** command-line tool (v4.0.0, `brew install rubberband`; GPL,
run as a separate program, never linked). Every tool works on the cached vocal/instrumental stems when it needs
them; a song without stems is separated first (engine lock, about 0.65× the song length).

Test songs: Raat Di Sadak `20261205-083836-2333` (F# minor, 100 BPM, 107 s) and Maa Di Bukkal (source)
`20261205-084042-b5cb` (E minor, 86 BPM, 94 s). Timings are on the base M5 Air with stems already cached.

## How the beat is found (shared by all four)

`GET song-info?song=<id>` runs `edit_dsp.py analyze` on the mix: log spectral-flux onsets → tempo by
autocorrelation (soft prior around the score's `Q:` / analysis tempo) → a **constant-tempo grid** fitted to the
onsets, nudged at most 8% of a beat per 8 beats. Bar lines come from the drum+bass stems' low-band onsets, chord
changes, and above all the song's section marks (YuE2 sections start on bar lines). Cached per song in
`outputs/lab-edit/cache/`.

- Onset timing was calibrated on noise-burst clicks: beats land within 1 ms of the clicks.
- Tempo: 100.01 BPM measured on Raat Di Sadak (score 100), 86.0 on Maa Di Bukkal (score 86). (`meta.bpm` says 90 for
  Raat Di Sadak: that is the prompt, not the audio.)
- A free dynamic-programming tracker was tried first. It slipped a beat in a sparse passage of Maa Di Bukkal, so the
  fixed-tempo grid is used, with the free tracker kept only as an agreement figure.
- Key: the score's `K:` is used when the audio's chroma fits it within 0.12 of the best key. On Raat Di Sadak, chroma
  alone says E major (r 0.60) against F# minor (0.57). Those keys are one scale step apart and the chords are
  F#m–D–E, so the score's key is kept.

## 5. Key and tempo (`retune-song`)

The vocal stem is shifted with formant preservation (`rubberband -3 -F`). The instrumental is shifted without it
(`-3 --centre-focus`). Both get the same time ratio, then they are summed and mastered to the parent's loudness
(`transparent` preset). `mode: "mix"` processes the whole mix in one pass instead. Title: `· +2 st`, `· 92 BPM`, or both.

Measured on Raat Di Sadak, +2 st and 100 → 92 BPM (`20261205-220144-c3ed`, 63 s total, 39 s of it Rubber Band):

| check | result |
|---|---|
| tempo re-detected on the new file | 92.0 BPM (target 92.0, 0.0% error) |
| key | chroma rotation between before and after = +2 semitones (r 0.90); detected key G# minor (F# minor + 2) |
| duration | 116.80 s, the exact expected value (107.44 × 100/92) |
| transient sharpness (onset p99/mean) | 9.75 → 9.66 (−1%: attacks barely smeared) |
| vocal pitch track (processed stem) | voiced 53.9% → 54.7%, frame-to-frame jitter 5.2 → 5.23 cents (no added warble) |
| stereo correlation (mean / min) | 0.740 / −0.02 → 0.745 / −0.31 |
| bands (dB change, Sub…Air) | −2.5, +0.3, 0.0, −0.2, −0.7, −0.4, +1.2 |

The −2.5 dB in the Sub band is the bass moving up past the band edge at 60 Hz, not an artefact. On the
instrumental alone, +2 st gives −2.5 dB, −2 st gives +1.8 dB, and stretching alone changes it by only −0.2 dB.
Without `--centre-focus` the instrumental's correlation fell from 0.866 to 0.824; with it, 0.864. The momentary
minimum of −0.31 means short out-of-phase moments are still there: check the result in mono.

## 6. Radio edit / length cut (`cut`, `GET cut-plan`)

The plan works on sections snapped to bar lines. It scores every keep/drop combination and every intro and ending
option. Overshooting the target costs 1.6× more than undershooting. The cheapest moves are dropping a repeated
verse, then repeated choruses and interludes. Shortening a long intro (first 2 bars + last bars) and fading out
the last section in whole bars cost more. The plan always tries to keep one verse, one chorus and the song's real
ending. `keep: [indices]` overrides all of this.

Each seam is an equal-power crossfade of 1 beat (capped at 0.6 s), placed *before* the incoming downbeat, so the new
section lands on its downbeat at full level. A faded ending fades over the last 2 bars. `GET cut-plan` returns all
of this, with timestamps, without rendering anything.

Plans for Raat Di Sadak (107 s; intro 9 bars, verse 5, chorus 8, verse 5, chorus 18):
90 s → 90.6 s (intro to 2 bars, everything else kept, natural ending); 60 s → 60.8 s (intro to 4 bars, drop the second
verse, the last chorus to 8 bars + fade); 30 s → 32.0 s (intro, verse, 4 bars of the last chorus).
Maa Di Bukkal at 60 s → 60.5 s (drops the second verse and interlude, keeps the outro: natural ending).

Rendered 60 s edit (`20261205-215833-c6d0`, 15 s):

| check | result |
|---|---|
| cut points vs. the source's beat grid | 0.0 ms at all 4 cut points |
| groove continuity (`phase_slip_ms` per kept span) | 0.0, 0.0, 0.0 ms |
| loudness step across the seams | −0.3 dB and +3.2 dB, against this song's typical step of 1.8 dB between neighbouring 0.4 s windows (p90 3.7 dB) |
| tempo of the new file | 99.99 BPM, grid steadiness 0.008 |
| length | 60.77 s (target 60) |

How groove continuity is measured: the kick-band beat phase of every kept span is fitted in the new file and in the
same span of the source, and the difference is the slip. A control cut made deliberately 0.17 beat off read 99 ms
(the true slip was 100 ms). Short-window checks were tried first, and so was comparing seams against a beat grid
re-detected on the edited file. Both gave 120–340 ms "jumps" on *untouched* audio of these syncopated afro-house
grooves, so both were dropped. The +3.2 dB seam is chorus 1's tail going into the second chorus's opening bar:
it is inside the song's own p90 step, but it is the seam to listen to.

## 7. Mashup (`mashup`, `GET mashup-plan`)

A's vocal stem gets the smallest key move into B's key. With the same mode that means B's tonic. With different
modes it means the relative key (same notes) first, then the parallel key. The vocal is stretched to B's tempo
(half/double time is chosen if it is closer) in one formant-preserving Rubber Band pass. A's first vocal downbeat
goes on B's first vocal downbeat. If the vocal runs past B's end, B's instrumental gets whole bars of its longest vocal
section inserted before its last section (`fit: "extend"`); `fit: "trim"` fades the vocal one bar before B ends instead.

The vocal level is set so the sung-passage balance (vocal RMS minus instrumental RMS, silent stretches excluded)
equals B's own vocal-to-instrumental balance, then one correction pass is made. The mix is mastered to B's
loudness. The result is a child of B. `rights_flags` is the union of both songs' flags, and `tools_used` includes A's
engine when it differs from B's.

Raat Di Sadak vocal over Maa Di Bukkal (`20261205-220757-9d67`, 137 s):

| check | result |
|---|---|
| key | F# minor → −2 st → E minor; best chroma rotation between the shifted vocal and B's instrumental = 0 (r 0.82); vocal chroma reads E minor |
| tempo | 100.01 → 86.0 BPM (time ratio 1.163, 16% stretch) |
| beat alignment, grids | median 0.5 ms, p90 7.5 ms (117 beats); downbeats median 0.7 ms (29 bars) |
| beat alignment, rendered audio | 8 ms median signed / 9 ms median abs / 16 ms p90 (beat analysis of A's stretched, placed instrumental vs. B's instrumental; under the 15 ms correction threshold, so no shift applied) |
| balance (vocal − backing, sung passages) | B's original −3.4 dB, A's original −10.8 dB, mashup −3.35 dB (vocal +2.85 dB) |
| length / loudness | 116.3 s (B extended by 8 bars of its verse), −14.5 LUFS, −1.2 dBTP |

Two alignment methods were tried and dropped. Full-band onset cross-correlation moved the vocal 140 ms off the beat
(the off-beat hats won). A kick-band beat comb read B's off-beat bassline, which sits half a beat from its drums, as
the beat. The grids agree with the drum stems to within about 10–20 ms.

Caveat: A's drums were rebuilt by the groove tool and sit about 0.3 beat ahead of where A's vocal phrasing
sits on the score grid. The mashup keeps the vocal's timing relative to A's drums, so that offset carries over.
`vocal_db` adds a manual trim.

## 8. Harmonies (`harmony`)

1. Track the lead's pitch (`tools/f0_track.py`, 50 fps) and measure the backing's tuning offset.
2. Split the lead into notes, each held on one scale note. Runs under 120 ms merge into a neighbour, and a note is
   held through unvoiced gaps up to 140 ms so consonants stay in the harmony.
3. Give each note its **diatonic** interval in the key: a 3rd is 2 scale steps, a 5th is 4, a 6th is 5. Octaves are
   exactly 12 semitones.
4. Render the vocal once per distinct shift, with formants preserved and a few cents of detune.
5. Switch between those copies per 20 ms frame, with 30 ms raised-cosine crossfades.
6. Delay each voice 12–33 ms and pan it, then sum the voices at `level_db` (split evenly across them).
7. Mix with the lead and the untouched instrumental, then master to the parent's loudness.

A diatonic 5th that is a tritone (the 2nd degree in minor, the 7th in major) is replaced by the in-scale perfect
4th unless `strict: true`.

Raat Di Sadak choruses, 3rd up + 5th up + octave down at −6 dB (`20261205-221059-8098`, 48 s):

| voice | notes | shifts used | harmony frames in key | frames within 50 cents of the intended pitch |
|---|---|---|---|---|
| 3rd up | 126 | +3 ×89, +4 ×37 | 86.8% | 84.0% |
| 5th up | 126 | +7 ×72, +5 ×54 (tritones replaced) | 91.8% (84.8% with tritones) | 77.4% |
| octave down | 126 | −12 | 99.3% | 82.8% |

The lead itself is 93.4% in key. Harmony bus peak −9.5 dBFS, mix peak before mastering −4.0 dBFS, 0 clipped samples,
−1.2 dBTP after mastering. The off-target frames are mostly at note edges (glides and consonants, where the switch
between shifted copies happens) and pitch-tracker misses on the detuned copies. They do not mean wrong notes: every
planned target is a scale note by construction (unit-tested).

## Weak spots (what the numbers cannot show)

- Nobody has listened to these. Formant preservation on a 2-semitone shift should sound natural, but the harmony
  voices are the same singer shifted. Expect a "doubled" rather than a "second singer" sound, and possible phasiness
  where a voice switches shift mid-word.
- Bar lines lean on section marks. A song with no sections (an upload without analysis) relies only on the
  low-band onsets and chord changes, which were ambiguous between beats 1 and 3 on these grooves.
- The cut planner keeps sections whole except the intro (head + tail) and the faded ending. It cannot shorten a
  middle chorus.
- The mashup keeps A's own vocal timing. It does not re-time phrases to B's form, so a verse of A may run over B's
  interlude. It also inherits any separation bleed from both stems.
