# Share: lyric videos, Shorts and karaoke

Turn a finished song into videos you can upload (YouTube, Shorts, Reels, Instagram) and a sing-along mode.
No new model: ffmpeg encodes, a small Pillow script draws the pictures, and the lyrics are timed with the forced
aligner the take check already uses. Endpoint shapes: `docs/LAB2.md` → "As built" → share.

## Lyric video

`POST /api/generate {"kind": "lyric-video", "song": "<id>", "size": "16:9"}`

- **Sizes**: `16:9` 1920×1080 (YouTube), `9:16` 1080×1920 (Shorts, Reels, TikTok), `1:1` 1080×1080 (feed).
- **Styles**: `cover` (default): the cover art blurred and slowly panning behind, the sharp cover as a card, title and
  artist, the lyrics, spectrum bars and (16:9, 1:1) a progress line, all in the coral accent. `minimal`: dark warm
  background, bigger lyrics, no cover card.
- **Lyrics**: the current line is big; the sung part turns coral word by word (a wipe follows each word's timing);
  the previous line is dim above, the next one dim below. In long instrumental gaps the next line fades in 4 s
  before it is sung. A whole-song video opens on a title card when the first line starts after 2.5 s.
- **Part of a song**: `start`/`end` in seconds.
- **Output** in the song's `share/` folder: the MP4 (H.264 High, yuv420p, 30 fps, CRF 19; AAC 320 kb/s 48 kHz;
  `+faststart`), a poster PNG and a JSON sidecar with the measured checks. Tags: title and artist only.
- **Checks on every render** (sidecar `checks`, shown as `ok`): resolution, codec/pixel format, AAC ≥ 256 kb/s at
  48 kHz, duration within 0.15 s, moov atom before mdat (faststart), and the release leak scan on the finished file
  (any model name in the file name, tags or header bytes deletes the video and fails the job).
- The cover is the song's own `cover.png` (Release → Cover art) if it has one; otherwise one is drawn the same way
  into `share/cover.png` (the song's metadata is not touched).

## Shorts / Reels clip

`POST /api/generate {"kind": "short-clip", "song": "<id>", "seconds": 30}` (15, 30 or 60; `size` defaults to 9:16)

The window is picked automatically (`GET /api/x/share/best-window?song=<id>&seconds=30` shows the pick and why,
without rendering). Candidates start on bars of the score (the score's tempo; the audio runs 1.4 s ahead of the score,
which the section times already include). Each is scored on:

| Part | Weight | Measured as |
|---|---|---|
| chorus | 34 | share of the window inside chorus/hook/refrain sections |
| hook lines | 14 | repeated lyric lines that fit whole inside the window (4 = full marks) |
| energy | 20 | mean level vs. the song's 10th-97th percentile |
| vocals | 14 | share of the window where the vocal stem is within 6 dB of its median |
| entry | 10 | level rise over the two bars across the start |
| boundary | 8 | starts on a section start, or one bar before a chorus (pickup) |
| ends a section | 6 | the window ends where a section ends |
| cut lines | −12 | a lyric line runs across the start or the last second |

Give `start` (seconds) to choose yourself: it snaps to the nearest bar. The clip fades in 0.12 s (audio) / 0.25 s
(picture) and out over the last 1.5 s / 0.8 s. The 9:16 layout keeps text out of the bottom 340 px and the right
edge, where the apps draw their buttons.

## Lyric timing

No model runs by default. Best source first:
1. **The score.** A YuE2 song comes with the score it was sung from. The vocal voice's notes are read (key signature,
   accidentals, the 1.4 s the audio runs ahead of the score), the lyric blocks are paired with the sung sections in
   order, each section's notes are cut into lines (cuts prefer rests and bar lines, and each line gets notes in
   proportion to its syllables), pickup notes at the end of a section go to the section they lead into, and each word
   starts on the note of its first syllable. Used only when the separated vocal is actually voiced during at least
   half of the note time (`score_fit`).
2. **Forced alignment** (opt-in: `"align": "always"`, runs the aligner under the engine lock, cached in
   `share/align.json`). The aligner has no Hindi/Punjabi, so romanised lyrics go in as English.
3. **Take check words** (`words.json`): matched to the written lines by sound (Devanagari and Latin spellings meet).
4. **Sections**: lines spread over their section, words spread by syllables. Readable, but not synced.

`GET /api/x/share/lyrics-timed?song=<id>` shows the result, with `source` per line and per word.

## Karaoke

1. `POST /api/generate {"kind": "karaoke-prep", "song": "<id>"}`: separates the vocal if needed (cached), times the
   lyrics, tracks the singer's pitch (50 per second) and writes `karaoke.json`.
2. `GET /api/x/share/karaoke?song=<id>`: the instrumental and guide-vocal URLs, the timed lines and words, the target
   pitch lane (`pitch.midi`, 20 ms hop, 0 = nothing to sing) and the notes, the singer's range and the scoring rules.
3. The browser listens to the mic, compares each 20 ms frame with the lane (±50 cents, any octave, ±150 ms for
   latency), and posts per-line accuracy to `POST /api/x/share/karaoke-score`. Scores are kept in
   `share/karaoke_scores.json` (last 200) and come back as `history` with the best score.

The pitch lane only counts frames inside sung lines, and frames more than 11 semitones from the singer's median are
dropped: separated vocals carry flute/lead bleed that would otherwise show up as notes an octave and a half up.

## Measured (Mitti Di Khushboo `20261205-081957-c6dd`, 2:20, base M5 Air)

| What | Result |
|---|---|
| Full lyric video 16:9 | 40 s on an idle machine, 133 s while other workers ran models; 21.9 MB (1.25 Mb/s total) |
| 30 s Short 9:16 | 11 s, 5.1 MB; window 0:38.6-1:08.6 (one bar before the chorus pickup, whole chorus, no line cut) |
| 15 s Short 9:16 | 15 s, 2.8 MB; window 1:41.1-1:56.1 (second chorus) |
| 60 s window | 0:21.1-1:21.1 (verse + chorus, ends where the interlude ends) |
| ffprobe on all three | H.264 High yuv420p, AAC 320 kb/s 48 kHz stereo, duration within 0.02 s, moov first; leak scan clean |
| Frame generator alone | ~100 frames/s at 1080p (x264 is the slow part) |
| Lyric timing (score) | 12/12 lines; `score_fit` 0.90; line starts within ±0.32 s of a sung-note onset in the pitch track |
| Lyric timing (forced aligner, tested) | 45 s excerpt: chorus line 2 placed at 43.6 s against 45.2 s in the score and the sung pitch; later words squashed to 0.08 s each or stretched to 3 s. Not used by default. |
| Frame check | stills at 23.5, 41.3, 47.5, 106.8 s show exactly the words the timeline says are sung (wipe mid-word where expected) |
| karaoke-prep (stems cached) | 1.0 s: 115 notes, range MIDI 53.9-61 (F#3-C#4), key F#m; 546 bleed frames dropped (flute at MIDI 76-80) |
| Pitch vs score | the sung notes are the score's vocal melody an octave down (verse F#-G#-A-C#, chorus pickup B-B-B-G#), sung ~0.1-0.3 s ahead of the score |
| karaoke.json | 69 KB on disk, 42 KB as GET JSON |

What the numbers cannot show: whether the word wipe *feels* in time (word timing is note-level from the score, not
heard), and how the bars look in motion. Look at a clip before posting.

Weak spots: songs without a score (uploads) fall back to take-check words, then to section spreading; melismas
(one syllable over many notes) put the next words early; the 16:9 cover card repeats the title (the cover has it
typeset too).
