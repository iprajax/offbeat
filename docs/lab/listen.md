# Listening notes

A music-understanding model listens to the whole song and answers focused questions: genre and sub-genre,
instruments, vocals, mood, tempo and key, structure, a production critique, strengths, weaknesses and suggestions.
Its prose is parsed into fields, and every claim the studio can measure (tempo, key, metre, instruments, vocals,
language, length, brightness, stereo width, compression) is checked against the song's own analysis. Disagreements
are shown, not hidden: neither side is trusted blindly.

Model: Music Flamingo 2601 (Q8, 9.3 GB). **Licence: NVIDIA non-commercial.** The notes are analysis text for your
own use; nothing the model produces goes into the audio. The licence is recorded in CAPS and in every `listen.json`,
and the song's `tools_used` gets `music_flamingo`.

## Use it

| What | Call |
|---|---|
| Listen | `POST /api/generate {"kind": "listen", "song": "<id>", "depth": "full"}` (`quick` = summary, genre, mood) |
| Read the notes | `GET /api/x/listen/notes?song=<id>` → the `listen.json` below, or `{}` |
| Ask a free question | `POST /api/generate {"kind": "ask", "song": "<id>", "question": "..."}` → `{"song", "answer"}`, appended to `qa` |

Run the song's analysis (emotion map) first: without `analysis.json` the notes are saved but nothing can be checked.
If the song is analysed later, `GET notes` redoes the checks on the way out (no model run).

## What `listen.json` holds

`model, license, created, depth, duration, seconds, summary, genre {primary, sub[], fusion[]}, tempo_feel,
instruments[], vocals, mood[], structure, production, strengths[], weaknesses[], suggestions[], claims {bpm, meter,
key}, checks[], unchecked[], raw {question: answer}, raw_by_id, prompts, qa[]`. `meta.listen = {genre, mood, summary}`.

Each check is `{topic, claim, measured, agrees, note?, source?}`:

- **tempo**: within 3% (min 2 BPM) of the measured groove agrees; double/half time is explained, not agreed.
- **key**: same tonic agrees; relative major/minor, a fifth away and parallel major/minor get their own note.
- **instrument / vocals**: the separated stems confirm or deny vocals, drums, bass, guitar and piano
  (present ≥ −40 dB, absent < −55 dB). Anything else (synths, sitar, strings) lives in the separator's "other"
  stem, so only a sound-tagger hit can back it up; otherwise it lands in `unchecked` with the reason.
- **missed**: a loud stem (≥ −30 dB) or a confident tagger hit (≥ 0.2) the notes never mention.
- **production**: "bright/dull", "wide/narrow", "compressed/dynamic" against the band meter, L/R correlation and
  PLR. Only a clear contradiction disagrees.
- **duration / structure**: section times past the end of the song are removed and flagged.

## Measured on this Mac (M5 Air, 24 GB)

One model load answers all eleven questions (`--request-sequence`), but each question re-reads the whole song.

| Song | Length | Full notes (11 questions) | Peak memory |
|---|---|---|---|
| Ek Naya Raag (`20261203-223845-bf57`) | 1:30 | 446 s | 16.0 GB max RSS (14.0 GB footprint) |
| Reference with sitar intro (`20261205-065033-ref0`) | 2:49 | 484 s | 13.7 GB max RSS |

It needs most of the machine, so it waits for other model jobs (the engine lock).

### What it said, and how often the measurements agreed

- **Ek Naya Raag**: "energetic Indian EDM … Bollywood-style melodic sensibilities". Genre Progressive House
  (Deep House, Melodic House), 120 BPM, 4/4, Bb minor; male Hindi vocal. **11 of 13 checks agree**: tempo
  (measured 122.5), key (Bb minor), metre, drums/bass/vocals, language. Disagreements: it called the top end bright
  when the highs sit 13.8 dB under the mids (dull: the known YuE2 trait), and it listed a section at 1:34 in a
  1:29 song.
- **Reference**: "high-energy Punjabi Pop / Bhangra Pop", sub Desi Hip-Hop, 90.9 BPM, 4/4, E minor; male Punjabi
  rap. **8 of 12 checks agree**: tempo (92.2), metre (2/4 = fast 4/4), drums/bass/vocals, brightness, width.
  Disagreements: key (E minor vs measured B minor, a fifth apart), "heavily compressed" (PLR is 11.9 dB: dynamic),
  an invented section after the end, and it never mentioned the sitar intro (the sound tagger heard it at 0:00).

### Weak spots

- Instrument lists are generic ("synth pads, synth leads"), and it misses distinctive instruments (the sitar).
- Mix critique is stock ("bright", "wide", "polished"); it called YuE2's dull top end bright.
- Timelines are approximate and sometimes run past the end of the song.
- Free answers are confident but not checked beyond tempo and key. Asked "Is there a sitar, flute or any other
  Indian classical instrument in this song?" about Ek Naya Raag (58 s, 15.9 GB), it said no, the instrumentation is
  entirely electronic and the vocal "fully synthesized or heavily processed". The first part matches the tagger
  and stems; the vocal remark cannot be measured.
- Overall on the two songs: 19 of 25 checkable claims agreed with the measurements (76%).
