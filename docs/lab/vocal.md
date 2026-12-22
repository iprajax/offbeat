# Vocal lab

Four tools that work on a song's vocal without re-rendering the song. Each one separates the vocal from the mix,
changes only the vocal, puts it back on the untouched backing and saves the result as a new version. The original
is never overwritten.

| Tool | What it does | Time for a 2:30 song |
|---|---|---|
| **Vocal notes** | Shows every sung note, how far off pitch it is, the key, the range, and a pitch score | about 1.5 min |
| **Tune** | Moves off-pitch notes onto their target and keeps vibrato and slides | about 6.5 min (3.5 min with the quick check) |
| **Clearer vocal** | Tone, dynamics and level chain that brings the voice forward, then re-checks the words | about 3.5 min |
| **Voice swap** | Re-sings the vocal in a stored voice (yours, with consent) | about 8 min, plus 3 min for a take check |

Times include separating the vocal (about 1.7 min for a 2:30 song, done once per song and cached).

## Vocal notes

Run it from the Vocal view, or `POST /api/generate {"kind": "vocal-notes", "song": "<id>"}`. Read the result with
`GET /api/x/vocal/notes?song=<id>`.

- **Pitch score (0-100)**: 75% is how close each note sits to a semitone (full marks within 10 cents, none from 45),
  25% is how much of the singing is in the song's key. Long notes count more than short ones.
  Above 90 is tight, 75-90 is natural singing, under 70 is audibly loose.
- **Off notes**: held notes (a quarter of a second or longer) more than 35 cents from the nearest semitone.
- **Key**: taken from the song's score, checked against the notes that were actually sung. The key written in the
  style prompt is only a request. In the test song the prompt said B minor and the model sang C# minor; judged
  against B minor only 71% of the notes were "in key", against C# minor 94.5%.
- Pitch is judged against the backing track's own tuning, measured from the instrumental stem.
- Words under the notes appear after a take check has run on the song (they come from its timed transcript).

## Tune

`{"kind": "vocal-tune", "song": "<id>", "strength": 0.8, "scale": "key"}`

- `strength` 0-1: how much of the distance to the target each note is moved. 1 lands on the target, 0.5 goes halfway.
- `scale`: `key` pulls notes to the song's key when a scale note is within `max_cents` (default 60), and to the nearest
  semitone otherwise. `chromatic` always uses the nearest semitone.
- Each note is moved as a whole by one amount (its median goes to the target). Vibrato, scoops and slides inside the
  note keep their shape. Consonants and breaths are not touched: audio outside the moved notes is copied bit for bit.
- `verify`: `full` (default) separates the vocal from the new mix and measures it again from scratch; `quick` measures
  the tuned vocal on the original note boundaries and saves about 3 minutes.

Limits: the shifter moves the formants together with the pitch (2.9% for 50 cents), so it is built for corrections
of a semitone or less, not for rewriting a melody. A note that starts flat and ends sharp is moved by its median, so
its ends stay off. Notes the two pitch readers disagree on by more than half an octave are left alone.

## Clearer vocal

`{"kind": "vocal-clarity", "song": "<id>", "amount": "medium", "duck": true}`

| Amount | High-pass | 280 Hz | Compression | 3.2 kHz | Air shelf | De-esser | Vocal level |
|---|---|---|---|---|---|---|---|
| light | 80 Hz | -1.5 dB | 2:1 | +2 dB | +1.5 dB | 0.25 | +1.5 dB |
| medium | 90 Hz | -2.5 dB | 3:1 | +3.5 dB | +2.5 dB | 0.4 | +3 dB |
| strong | 100 Hz | -3.5 dB | 4:1 | +5 dB | +3.5 dB | 0.55 | +4.5 dB |

The level lift is set by measurement after the chain (compression changes the level), with a peak limiter on the
vocal at -1 dBFS. `duck` lowers the backing by about 1.5 dB while the voice sings (measured and corrected, not
guessed). The new version is mastered to the same loudness as the original, so the comparison is fair, and then gets
a real take check: the vocal is separated from the new mix and read back by the speech recogniser.

Measured on the test song (`medium`, `duck` on; the backing came down 1.45 dB under the voice):

| | Original | Clearer vocal |
|---|---|---|
| Lyric match (take check) | 48% | 51.4% |
| Vocal level in the sung sections | -21.2 dB | -18.8 dB |
| Vocal minus backing (stems, LUFS) | -2.8 dB | +1.3 dB |
| Take-check score | 58 | 62 |

The voice sits 4.1 dB further forward, but the words were recognised only a little better. A 3-point change in
lyric match is within the recogniser's run-to-run spread (the tuned version, with no clarity work, scored 51.7%).
The chain makes the singing louder and brighter; it cannot fix syllables the singer slurred.

## Voice swap

1. Add a voice: drop a recording of one voice singing or speaking, 10 to 60 seconds, **without music behind it**,
   give it a name and tick "This is my voice, or I have permission to use it." Without that tick the studio refuses.
   The studio keeps the 25 seconds with the most voice in them, mono, in `outputs/voices/<name>/`.
2. Pick a song and the voice: `{"kind": "voice-swap", "song": "<id>", "voice": "<slug>", "pitch_shift": "auto"}`.

- `pitch_shift: "auto"` moves the vocal by whole octaves only (0, ±12, ±24) so that it sits in the stored voice's
  range. Any other shift puts the vocal in a different key from the backing; the job allows it and warns.
- `mix` (0-1) blends the new voice with the original; 1 is all new voice.
- `steps` (default 32): fewer steps is faster and rougher.
- Songs made this way carry the `voice_clone` rights flag and `meta.voice`. The rights panel then says: release only
  if the voice is yours or you have the singer's written permission.

What is lost: the voice model writes 24 kHz mono. The new voice has **nothing above 12 kHz** and sits in the centre
(the stereo spread and reverb tail of the original vocal are gone). The band above 12 kHz is copied from the original
vocal's breath and sibilance, which in these songs is quiet to begin with (-50 dB above 12 kHz in the test song's vocal, 27 dB below the vocal itself).

Re-singing a melody from written notes is not offered: that model handles only Mandarin, English and Cantonese and
needs phoneme-aligned lyrics.

Measured on the test song with the test voice (cut from one of your own generated songs, not a real person),
`pitch_shift: "auto"` (it chose -12), 32 steps:

| | Original vocal | New voice | Stored voice |
|---|---|---|---|
| Median pitch (MIDI) | 61.1 | 49.3 | 51.1 |
| Spectral centroid | 713 Hz | 510 Hz | 685 Hz |
| Spectral envelope distance to the stored voice | 5.7 dB | 2.0 dB | |

- The melody survived: 93% of voiced frames sit within 50 cents of the original melody shifted down an octave
  (median 8 cents).
- Words: the standard take check read only 9.6% of the lyric (original 48%) because its recogniser picks the language
  by itself and heard the lower voice as English. With the language set to Hindi, the same stems scored 62.7% for the
  new voice and 78.8% for the original. The words are still there, a little less clear.
- The vocal came out about 2.5 dB quieter in the separated check (sung sections -22.9 vs -20.1 dB).

## Measured on this Mac (M5 MacBook Air, 24 GB)

Test song: *Pardesi Shaam (source)*, 2:30, Punjabi, about 100 s of singing.

| Step | Time | Peak memory |
|---|---|---|
| Vocal separation (cached per song) | 104 s | n/m |
| Note reading, 6 pieces, 125 s of audio | 79-86 s (0.69 s per second) | 1.2 GB |
| Pitch contour + backing tuning (numpy) | 1.4 s | small |
| Per-note pitch shift, 52-95 s of moved audio (numpy) | 3-4 s | small |
| Mix + master | about 10 s | small |
| Words read back with the language set (Qwen3-ASR, 150 s vocal) | 21-67 s | 5.1 GB |
| Voice conversion | 436 s for 125 s of singing (3.5 s per second, 32 steps) | 2.4 GB |
| Take check on a new version (separation + words) | about 170 s (105 s separation, the rest words) | n/m |

The note reader must be fed short pieces: one 150 s request took 198 s, a 60 s request 107 s, a 30 s request 20 s.

## Tune: measured

| Song | Before | After (new vocal separated again) | After, on the same notes |
|---|---|---|---|
| Test song, strength 1, key C# minor | score 92, 7.2 cents average, 8 off notes | 97, 3.8 cents, 4 off | 99, 1.9 cents, 1 off |
| Test song detuned on purpose (held notes pushed 25-45 cents) | 52, 31.2 cents, 64 off | 95, 4.8 cents, 2 off | 98, 2.1 cents, 0 off |

On the test song 124 notes moved, by 17 cents on average (largest 58). The take check on the tuned version read
51.7% of the lyric (original 48%): tuning does not make words clearer, and was not expected to.

## What the numbers cannot tell

Nobody listened to these results. The meters say the pitch landed, the level moved, the words were or were not
recognised better, and the voice's pitch and spectrum changed. They do not say whether the tuned notes sound natural,
whether the clarity chain is pleasant, or whether the swapped voice sounds like the person. Listen before release.
