# OffBeat

**A song studio that runs on your own Mac.** Type a style and some lyrics, get a full song with vocals, then keep working
on it: edit the score, redo or replace any part, split the stems, mix, master and export.

OffBeat runs [ACE Music](https://acemusic.ai) v1 Flash, YuE2-3B and ACE-Step 1.5 on Apple silicon through
[audio.cpp](https://github.com/0xShug0/audio.cpp). No account and no subscription, and songs are made on your Mac.

![The studio: library, arrangement with synced lyrics and stems, and the Create panel](docs/img/studio.webp)

**Contents:** [Install](#install) · [First song](#your-first-song) · [Features](#features) · [Engines](#engines) ·
[Speed](#speed) · [Languages](#languages) · [Shortcuts](#keyboard-shortcuts) · [Privacy](#what-uses-the-internet) ·
[Developers](#for-developers) · [Licences](#licences-and-credits)

## Install

You need a Mac with Apple silicon, [Homebrew](https://brew.sh) and enough disk space for the models. OffBeat is built and
tested on Macs with 24 GB of memory; rendering peaks at about 5 to 13 GB depending on the engine.

```sh
git clone https://github.com/iprajax/offbeat && cd offbeat
./install_engine.sh                                        # the engine, into engine/ (pinned version, checked by hash)
brew install ffmpeg abcmidi yt-dlp uv huggingface-cli      # audio, MIDI, links, Python tools, model downloads
brew install rubberband fribidi                            # key and tempo changes, Indic text in lyric videos
./download_models.sh flash                                 # ACE Music v1 Flash + the YuE2 base
./download_models.sh studio                                # stems, lyric timing, take checks, covers
./start.sh                                                 # opens http://127.0.0.1:7870
```

`./status.sh` shows what is running and `./stop.sh` stops the studio and any render.

<details>
<summary><b>Model downloads and sizes</b></summary>

`./download_models.sh [cover|studio|flash|ace|extra|lab|all]`. Every choice also downloads the YuE2 base if it is missing.

| Tier | Adds | Size |
|---|---|---|
| (none) | YuE2 Q8_0 and its decoder, needed by the remake tools | 4.6 GB |
| `cover` | melody and lyric transcription, vocal isolation, take checks | 5.5 GB |
| `studio` | everything in `cover`, plus stems, word timing, sound tags and audio to MIDI | 5.5 + 1.3 GB |
| `flash` | ACE Music v1 Flash Q8_0 | 6.8 GB |
| `ace` | ACE-Step 1.5 Turbo | 10.1 GB |
| `extra` | other sizes of YuE2, its decoder and Flash | 15.4 GB |
| `lab` | drum and FX sounds, note reader, voice conversion, listening model and more | about 27 GB |

</details>

## Your first song

1. Open **Create** and choose **Flash**.
2. Describe the sound: `Warm indie folk pop, fingerpicked acoustic guitar, soft drums, intimate female vocal, 96 BPM`.
3. Add lyrics with `[Verse]` and `[Chorus]` tags, or leave them empty for an instrumental.
4. Press **⌘↵**. A one-minute song takes about a minute on an M5 Pro. OffBeat then checks the take and times the lyrics.
5. Drag over a part you don't like and choose **Replace**, or put the playhead there and choose **Redo from**.

## Features

### Create

- **Three engines** behind one form: Flash for whole songs, YuE2 for score-first work, ACE-Step for drafts and repaints.
- **Prompt builder** for genre, tempo, key, metre, voice, instruments (Indian ones included), mood and mix.
- **Takes:** render 1 to 4 versions at once and switch between them at the same playhead position.
- **Lyric lab** for rhymes, syllables against notes, and hooks. **Prompt coach**, and **hum to song** ¹.
- **Job queue** with progress, time left, Stop and Retry. It survives a restart, and the Mac stays awake while a job runs.

### Score

![The score editor with live sheet music](docs/img/score.webp)

- Flash and YuE2 write a real **score** in ABC notation: melody, chords and sections. Flash can also skip it.
- **Score first** writes only the score, so you can change notes before any audio is made.
- Live sheet music, melody playback, chords with Roman numerals, and MIDI export.

### Remake any song

| Tool | What it does |
|---|---|
| Variation | same settings, new seed |
| Redo from the playhead | keeps everything before it and makes a new take after it |
| Replace / Repaint | redoes only the part you drag over (YuE2, experimental / ACE-Step) |
| Extend | continues the song; ACE-Step holds the vocal better than YuE2 here |
| Restyle | same score and lyrics, new sound |
| Switch style mid-song | changes style at the playhead (songs of 0:47 or longer) |
| Studio render | the same performance rendered with more steps |

Flash songs use the same music tokens as YuE2, so all of YuE2's remake tools work on them.

### Take check

Each new take is checked automatically: length, ending, silence, peaks, loops, and how much of your lyric can be heard
back. The result is a score on the song, lyrics that follow the singing, and a one-click fix when a take gets stuck.

### Covers

Drop in a file, paste a YouTube link (up to 15 minutes) or choose **Cover this** on a library song. OffBeat transcribes
the melody, reads the lyrics and sings them in a new style. Instrumentals work too: the lead line becomes the vocal.

### Mix and master

![Meters, mastering presets and the stem mixer](docs/img/mix.webp)

- **Six-stem split** with live faders, mute and solo.
- **Meters:** loudness (LUFS), loudness range, true peak, stereo correlation and seven bands.
- **Mastering presets:** Streaming, Loud, Warm, Club, Cinematic and Transparent, or match a **reference track**.
  Masters keep their dynamics and stay at or below −1.2 dBTP.
- A/B against the original at the same position. Stereo and mono check, and audio to MIDI.
- Add air to dull recordings, or pull out a sound you describe ¹.

### Edit

![Key and tempo, radio edit and mashup](docs/img/edit.webp)

Change key and tempo with the voice kept natural, cut a radio edit to length, or mash up two songs.

### Emotion

![The emotion map: the song's path through mood and energy](docs/img/emotion.webp)

- **Map:** the song's path through mood and energy, following playback.
- **Arc:** compare the song with a target curve and shape it.
- **Understand:** structure map, instrument timeline and raga lens. Listening notes and questions about the song ¹.

The mood model is a transparent set of rules on measured features, not a trained classifier.

### Groove and vocals

![Playable drum pads and groove tools](docs/img/groove.webp)

- **Groove:** playable drum pads, a groove moved from another song or a genre pattern, ear candy and a taal lens. New drum
  kits and textures from a text description ¹.
- **Vocal:** clearer words and harmonies. Sung notes with cents off pitch, tuning, and voice change with a consent step ¹.

### Genre atlas

![The genre atlas](docs/img/atlas.webp)

61 genres with 158 drum patterns you can play, plus tempo, harmony and prompt notes for each. Press `A` anywhere.

### Karaoke and lyric videos

![Karaoke with Hindi lyrics](docs/img/karaoke.webp)

Sing along with lyrics that follow the song and live pitch scoring from your microphone. Export lyric videos and Shorts as
MP4 in 16:9, 9:16 or 1:1.

### Release

![Licence light, disclosure texts and exports](docs/img/release.webp)

- **Licence light:** green, amber or red for each song, with the reasons. This is information, not legal advice.
- **Release pack:** masters for SoundCloud, Spotify, Apple Music and YouTube, cover art, synced lyrics and tags.
- **Exports:** WAV 24 and 16-bit, FLAC, MP3 320k, AAC 256k, stems, and a bundle with the song's provenance.

### Library

Search, filters, projects, favourites, lineage ("from …"), a map of songs that sound alike, and near-duplicate warnings.
Dark and light themes.

![The light theme with a Hindi song](docs/img/light.webp)

¹ Needs the optional `lab` models: `./download_models.sh lab`, about 27 GB.

## Engines

| Engine | Good for | Length | Using the songs |
|---|---|---|---|
| **ACE Music v1 Flash** | whole songs, fast, with an editable score | 5 s to 10 min | commercial use is free up to US$500,000 yearly revenue, affiliates included; credit required when shared |
| **YuE2-3B** | score-first work and all remake tools | up to the score's length | individuals may monetise; otherwise non-commercial |
| **ACE-Step 1.5 Turbo** | quick drafts, repaint, extend, cover from audio | up to 10 min | MIT |

The engine runs once per job, so Stop really stops it and the studio uses no model memory while idle.

## Speed

Measured on an M5 Pro with 24 GB, 2026-12-22:

| Job | Time | Peak memory |
|---|---|---|
| Flash, 1:00 song with score | 62 s | 8.4 GB |
| Flash, 1:00 song, reference decoder (GPU only) | 94 to 104 s | 7.2 to 7.9 GB |
| Flash, 2:30 song, including its take check | 182 s | – |
| Flash, 3:55 song, including its take check | 284 s | – |
| YuE2 Q8_0, 1:00 song with score, 8 steps | 39 to 42 s | 5.4 GB |

Flash is fast because its decoder runs on the Neural Engine while the GPU writes the next part. The result is within 36 dB
signal-to-noise of the GPU decoder; *Reference decoder* in Advanced uses the GPU only.

<details>
<summary><b>On a base M5 MacBook Air</b> (YuE2 Q8_0, 2026-12-02)</summary>

| Job | Time |
|---|---|
| 30 s song | 44 s |
| 1:00 song, Fast | about 85 s |
| Redo from 0:20 | 23 s |
| Style switch | 73 s |
| Transcribe a 46 s clip | 45 s |

</details>

Time estimates in the app adjust to your Mac as you use it.

## Languages

- **Flash:** 30 listed languages, Hindi included. Punjabi, Urdu and 18 more can be tried.
- **ACE-Step:** more than 50. **YuE2:** English and Mandarin are best.

Hindi and Punjabi, measured on one 45 s song each (2026-12-22). The numbers are the share of the lyric a speech
recogniser heard back, one per take:

| Engine | Hindi, Devanagari | Hindi, Latin letters | Punjabi, Gurmukhi | Punjabi, Latin letters |
|---|---|---|---|---|
| ACE Music v1 Flash | 47, 47, 43% | 91, 96, 96% | 82, 88% | 95, 89% |
| YuE2 | 93, 72% | 64, 77% | – | – |
| ACE-Step 1.5 | 92, 93% | 77, 92% | – | – |

Flash garbles Devanagari, so OffBeat sends it those lyrics in Latin letters. Your song keeps them as you wrote them.

## Keyboard shortcuts

| Key | Action | Key | Action |
|---|---|---|---|
| `Space` | play / pause | `V` `G` `D` `E` | Vocal, Groove, Edit, Emotion view |
| `←` `→` | seek 5 s (`⇧` 1 s) | `K` | karaoke |
| `L` | loop the region | `A` | genre atlas |
| `+` `−` `0` | zoom in, out, fit | `B` | flip between two versions |
| `1` to `4` | switch take | `M` `S` | mute, solo the focused stem |
| `⌘↵` | submit the open tab | `?` | all shortcuts |

## What uses the internet

Making, checking, mixing and mastering songs happens on your Mac, and the page loads its fonts and scripts from this
folder. These parts go online:

- **Setup:** the engine and model downloads. Some tools fetch Python packages through `uv` the first time they run.
- **YouTube covers:** `yt-dlp` downloads the link you paste.
- **The Agent tab:** optional. It sends the song's style, lyrics and score to Claude through
  [Claude Code](https://claude.com/claude-code) if that is installed. You can copy the prompt to another assistant instead.

## Good to know

- Closing the lid still puts the Mac to sleep, even during a job.
- YuE2's Extend tends to drift into humming. Use ACE-Step for that.
- Re-singing from edited notes is not available for Hindi and Punjabi.
- Deleting a song is permanent. The app asks first.

## For developers

```
songstudio.py     server, job queue and API (Python standard library only)
audiolab.py       meters, mastering, export and remix with ffmpeg
qc.py             take checks and lyric matching
rights.py         licences, provenance and disclosure texts
emotion.py        mood and energy model
lab/              plug-in tools, one module each
web/              the page: plain HTML, CSS and JavaScript, no build step
outputs/songs/    your songs, one folder each (not in git)
```

- **Docs:** [HTTP API](docs/API.md) · [plug-in contract](docs/LAB.md) · [Lab 2](docs/LAB2.md) · [tool guides](docs/lab)
- **Tests:** `python3 -m unittest discover -s tests` for the backend. `node tools/ui-test.mjs shots` checks the page in
  headless Chrome (Node 22 or newer); the other scenarios are listed at the top of that file.
- **Settings:** `STUDIO_PORT` (7870), `STUDIO_HOSTS` (extra host names to answer), `AUDIOCPP_THREADS` (4),
  `AUDIOCPP_BIN_DIR` (another engine build).

<details>
<summary><b>Command-line tools</b></summary>

- **Move a groove:** `python3 tools/groove_beat.py <ref analysis.json> <song id> out.wav` plays new drums and bass on the
  reference's measured timing. No audio from the reference is used. **Analyze** in the app writes `analysis.json` into the
  song's folder.
- **Compare grooves:** `python3 tools/groove_match.py <ref> <candidate>...` scores them from 0 to 100.
- **Add a mix to the library:** `python3 tools/import_mix.py <parent> out.wav "Title"`.
- **Run the engine by hand:** use `tools/gpu_run.py`, so that it waits for the studio's own jobs.

</details>

## Licences and credits

- **OffBeat's code:** MIT, see [LICENSE](LICENSE). It bundles abcjs (MIT), d3 (ISC) and the Google Sans Flex, Roboto Mono
  and Material Symbols fonts, with their licence files in `web/vendor/`.
- **Engine:** [audio.cpp](https://github.com/0xShug0/audio.cpp), Apache-2.0.
- **Models are not included** and keep their own licences. Read them before you release music:
  - **[ACE Music](https://acemusic.ai) v1 Flash:** commercial use is free while yearly revenue, affiliates included, is at
    most US$500,000. An app offered to others must show "ACE Music" linked to https://acemusic.ai where people create or
    play music; the studio's footer does.
  - **YuE2-3B:** CC BY-NC 4.0, with permission for individual creators in the upstream MODEL_LICENSE.
  - **ACE-Step 1.5:** MIT.
  - **Non-commercial:** SheetSage2 (used by covers), Audio Flamingo and MuLaCover.
  - **Also used:** Qwen3-ASR and ForcedAligner, Mel-Band RoFormer, HTDemucs, ROSVOT, CED, Apollo, Stable Audio 3 Small,
    Magenta RealTime 2, SoulX-Singer, SAM-Audio and UniverSR.
- **Covers** of other people's songs are for personal use unless you hold the rights.

The songs in the screenshots were made with OffBeat.
