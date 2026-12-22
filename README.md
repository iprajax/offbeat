# OffBeat — a local AI song studio

Write, sing and remake full songs with vocals on this Mac, with [ACE Music](https://acemusic.ai) v1 Flash, YuE2-3B and
ACE-Step 1.5 through [audio.cpp](https://github.com/0xShug0/audio.cpp) on Metal. No Python ML stack, no cloud; the
page loads its fonts and scripts from this folder, so it works offline.

| Engine | Good for | Length | Outputs |
|---|---|---|---|
| **ACE Music v1 Flash** (Dec 2026) | whole songs, fast; 30 languages; writes an editable score | 5 s to 10 min | commercial use free up to US$500,000 yearly revenue, affiliates included; credit required when shared |
| **YuE2-3B** | score-first work, redo from the playhead, style switch, region replace | up to the score's length | individuals may monetise; otherwise non-commercial |
| **ACE-Step 1.5 Turbo** | repaint a region, extend, cover from audio | up to 10 min | MIT |

- Engine: `engine/audiocpp_cli`, a pinned audio.cpp 0.9.9 build installed by `./install_engine.sh`. It runs **once per
  job**, so Stop really cancels, and the studio uses no memory while idle (about 5 to 13 GB peak while rendering).
- Backend: `songstudio.py` (Python stdlib only). Job queue, stage progress, saves to `outputs/songs/<id>/`. The Mac is kept
  awake while a job runs (closing the lid still puts it to sleep).
- UI: `web/` (plain HTML/CSS/JS; abcjs vendored for sheet music) at http://127.0.0.1:7870

## Install (no sudo)
    ./install_engine.sh                                      # the engine, into engine/ (pinned version, checked by hash)
    brew install ffmpeg abcmidi yt-dlp uv huggingface-cli    # audio I/O, score → MIDI, links, Python tools, model downloads
    brew install rubberband fribidi                          # key/tempo changes (Edit), Indic text in lyric videos (Share)
    ./download_models.sh flash                               # ACE Music v1 Flash (6.8 GB); `all` for everything

## Run
    ./start.sh              # start in the background + open the browser
    ./start.sh --no-open
    ./status.sh             # running/queued jobs, engine memory
    ./stop.sh               # stop studio and any running render
    ./download_models.sh [cover|studio|flash|ace|extra|lab|all]   # sizes are listed at the top of the script

| Tier | Adds | Size |
|---|---|---|
| (none) | YuE2 Q8_0 + VAE, needed by the remake tools | 4.6 GB |
| `cover` | melody and lyric transcription, vocal isolation, take checks | 5.5 GB |
| `studio` | stems, word timing, sound tags, audio → MIDI | 1.3 GB |
| `flash` | ACE Music v1 Flash Q8_0 | 6.8 GB |
| `ace` | ACE-Step 1.5 Turbo | 10.1 GB |
| `extra` | other sizes of YuE2, its VAE and Flash | 15.4 GB |
| `lab` | drum and FX sounds, note reader, voice conversion, listening model… | ~27 GB |

## Features
- **Create**: style + lyrics → song (48 kHz stereo). Presets, style chips, section tags, length cap (1/2/3 min/full),
  quality Fast/High/Studio (8/16/32 acoustic steps), seed, and Advanced options (CFG, score-writer and singer sampling,
  model Q8_0/Q4_0/BF16, VAE F16/F32).
- **Songwriting modes**: Full score (melody + chords, best) · Melody · Direct (no score).
- **Score first**: writes only the ABC plan (~15–30 s), so you can edit it before any audio is rendered.
- **Score editor**: ABC text with live sheet music, melody playback, "Melody only" (strip chords), and render from score.
- **Remake** (on any song):
  - Variation (new seed).
  - **Redo from the playhead**: keeps everything before it, new take after.
  - **Restyle**: same score, new style.
  - **Switch style mid-song**: port of audio.cpp's `yue2_style_change`, 4 engine passes, needs ≥ 0:47.
  - Edit score.
  - **Studio render**: the same tokens re-rendered at 32 steps (+ F32 VAE if downloaded).
  - Reuse settings.
- **Cover**: drop a file, **paste a YouTube/Shorts link** (yt-dlp, ≤ 15 min), or "Cover this" on a library song.
  - SheetSage2 transcribes the melody (chords removed).
  - Mel-Band RoFormer isolates the voice.
  - Qwen3-ASR reads the lyrics.
  - YuE2 then sings them in your new style (melody mode).
  - **Instrumental sources** work too. When the transcribed vocal line is empty, the lead instrument's melody becomes
    the sung line. If the score only has intro/outro labels (YuE2 hums through those), its sections are relabelled to
    follow your lyric sections.
- **Takes**: render 1–4 seeds at once (Create → Takes, or **Best of 4** on a song). They show side by side; switching
  takes keeps the playhead, for A/B at the same moment. Keep (star) one and discard the others.
- **Agent**: describe a change ("jazz ballad with a sax solo, keep the melody"). Claude Code (`claude -p`, no tools)
  revises style, lyrics and score as JSON. Render the revision, or use the copy-prompt flow with any assistant.
- **Library**: search, filters, favorites, rename, delete, lineage ("from …"), and downloads
  (WAV, AAC, ABC, semantic tokens, settings, engine log).
- Waveform with section markers from the score; click to set the playhead. Space plays, ←/→ seek, ⌘↵ submits.

## ACE Music v1 Flash (added 2026-12-22)
- **Create → Flash**: a style, optional lyrics and a language → a song with its written score. Passes (1 to 3) trade
  speed for care; the counter shows how much of the model's 4,096-character limit the style and lyrics use.
- **Score first / Render score**: write only the score (about 20 s), edit it, then sing it. **Cover**: choose "Sung by
  Flash" to sing a transcribed melody.
- Flash songs keep their score and music tokens, so **redo from the playhead, replace, extend, restyle, style switch
  and studio render work on them with YuE2**.
- The waveform decoder runs on the Neural Engine while the GPU writes the next part (62 s instead of 94 s for a 1:00
  song, 36 dB signal-to-noise against the GPU decoder). *Reference decoder* in Advanced uses the GPU only.
- **Queue**: failed jobs have a **Retry** button, and waiting jobs survive a restart of the studio.

## Studio (added 2026-12-03)
- **Layout**: library · arrangement (sections, waveform, loop flags, vocal presence, synced lyrics, 8 stem lanes with
  mute/solo/faders) · inspector (Create, Score, Cover, Mix & Master, Release, Agent) · job queue dock. Dark graphite +
  coral by default, light theme, `?` lists keyboard shortcuts.
- **Engines**: YuE2 (score-first, editable) and **ACE-Step 1.5 Turbo** (MIT; 50+ languages; 30 s song ≈ 47 s,
  12.6 GB peak). ACE-Step also repaints a region and extends a song.
- **Prompt builder**: genre (with BPM hints), tempo, key/mode, metre, voice, delivery, instruments (incl. Indian),
  mood, mix → one style line; structure templates, more section tags, syllable counter, LoRA adapters.
- **Take check** (automatic after each take): separates vocals, transcribes with timings, scores length, ending,
  silence, peaks, lyric match and loops; a flagged take gets one automatic "redo from the problem" job.
  Loops are found in the timed transcript (token-level detection does not work); intended repeats in your lyrics
  and ASR "oh oh oh" hallucinations are ignored.
- **Region tools**: drag a region → Replace (YuE2, experimental) or Repaint (ACE-Step); Redo from here; Extend
  (YuE2 extend tends to drift into humming — prefer ACE-Step).
- **Mix & Master**: meters (LUFS, LRA, true peak, PLR, correlation, 7 bands), presets (Streaming −14, Loud −10,
  Warm, Club, Cinematic, Transparent), Air / De-harsh / Mono bass, A/B at the same playhead, **master to a reference
  track** (Matchering via `uv`, then our limiter), stem split, print a stem remix, audio → MIDI. Masters never use
  `loudnorm`; all stay ≤ −1.2 dBTP.
- **Release**: licence light (green/amber/red with reasons), authorship + edit log, disclosure texts, dated platform
  matrix, exports (WAV 24/16, FLAC, MP3, AAC, tagged), release bundle zip with provenance.json. Informational, not
  legal advice. Covers and YouTube sources are always red (personal use).
- **Cover extras**: "Describe this track" (meters + tags + tempo/key → a name-free style line), optional Apollo
  restoration of lossy/YouTube sources.
- **Track analysis + emotion map** (any audio or library song): `outputs/analysis/run_stages.sh <audio> <dir> [asr-lang]`
  then `python3 tools/analyze_track.py <dir> --title "…" [--notes notes.json] [--sections '[["intro",0],…]'] [--compare <dir>…]`
  (`--song <id>` analyses a library song from its cached stems). Writes `analysis.json` and `report.html`: valence/arousal
  path on a circumplex, timeline, layer levels, groove grids + swing, chord loops, mix meters, tags, timed lyrics.
  The emotion model (`emotion.py`) is rule-based and transparent, not a trained classifier.
- **Groove transplant** (when YuE2's own beat lacks a reference's feel): `python3 tools/groove_beat.py <ref analysis.json> <song id> out.wav`
  synthesizes kick/dhol/clap/shaker/conga/bass on the reference's measured step grids + swing, over the song's own
  chords and tempo, replaces YuE2's drums+bass stems with it and masters (warm, -11.5 LUFS). Nothing from the
  reference recording is used. `tools/import_mix.py <parent> out.wav "Title"` adds it to the library;
  `tools/groove_match.py <ref> <candidate>...` scores groove similarity 0-100.
- **Lab (added 2026-12-05)**: nine tools as plug-in modules in `lab/*.py` (contract: `docs/LAB.md`, how-tos: `docs/lab/*.md`).
  Models: `./download_models.sh lab` (~27 GB).
  - **Groove** tab: drum kits generated from text (playable pads), groove transplant onto any analysed song or genre
    pattern, ear candy at section changes, texture layers.
  - **Vocal** tab: pitch lane (sung notes, off-pitch cents), Tune, Clearer words, Change voice (voice library needs a
    consent tick; swapped songs get a voice-clone rights warning). Re-singing from notes is not available for Hindi/Punjabi.
  - **Emotion → Understand**: listening notes checked against measurements, "Ask about this song", genre match.
    **Emotion → Arc**: target vs actual and "Shape to this arc"; Create has an arc planner.
  - **Genre atlas** (top bar, `A`): 61 genres, 158 drum patterns, DNA profiles built from your own songs.
  - **Mix**: Add air, Pull out a sound. **Release**: one-click release pack (masters per platform, cover art, synced
    lyrics, model-name leak scan). **Cover**: optional second engine (non-commercial output).
  - Every Lab tool makes a new version; the Versions bar does A/B at the same position, level-matched.
  - One heavy model at a time: jobs share `outputs/.engine.lock`; use `tools/gpu_run.py` for manual engine runs.
- **Lab 2 (added 2026-12-06)**: twenty more tools (contract: `docs/LAB2.md`, how-tos: `docs/lab/*.md`).
  - **Mix**: stem mixer (live faders, bounce), reference match, stereo and mono check and fix, restore.
  - **Edit** (key `D`): key and tempo (Rubber Band), radio edit / length cut, mashup. **Vocal**: harmonies.
  - **Emotion → Understand**: structure map, instrument timeline, raga lens. **Score**: chords with Roman numerals, MIDI
    export. **Groove**: taal lens. **Song header / Library**: "Sounds like", library map, near-duplicate warning.
  - **Create**: lyric lab (rhymes, syllables vs notes, hooks), prompt coach, hum to song (YuE2), take farm.
  - **Release**: lyric video and Shorts (MP4). **Player**: karaoke (key `K`) with live mic pitch scoring.
- **UI notes (2026-12-06)**:
  - **Library**: hover a row (or focus it) for Delete and ⋮ More; right-click or ⇧F10 opens the same menu. The checklist
    button (or ⇧/⌘-click, ⌘A) selects several songs → "Delete N songs". Delete/Backspace on a focused row asks first;
    every delete shows a dialog naming the songs and saying it is permanent (no undo). Songs whose original was deleted
    say "original deleted" instead of linking to it.
  - **Song views**: Arrange · Edit · Vocal · Groove · Emotion. The emotion map, timeline and Arc chart are 2-D SVG drawn
    with D3 (`web/vendor/d3.v7.min.js`, loaded only when Emotion opens); nothing animates while audio is paused.
  - **Side panel**: every card header folds its card (click, Enter or Space) and the fold is remembered. Mix is ordered
    Listen → Meters → Master → Stem mixer → *Fix and polish* (stereo, reference, air, restore) → *Pull out parts*.
  - **Keyboard**: coral focus ring on every control, ←/→ between tabs, Esc closes the topmost menu/dialog and puts the
    focus back; `?` lists all shortcuts.
- Tests: `python3 -m unittest discover -s tests -v` (backend) and `node tools/ui-test.mjs <shots|lab|lab2|emotion|emoperf|ux>`
  (UI; `W=1280 H=800` for the small size; songs are picked from the library, missing preconditions are skipped).

## Speed (M5 Pro, 24 GB, measured 2026-12-22)
| Job | Time | Peak memory |
|---|---|---|
| Flash, 1:00 song with score | 62 s | 8.4 GB |
| same, reference decoder (GPU only) | 94 to 104 s | 7.2 to 7.9 GB |
| Flash, 2:30 and 3:55 songs, from Create to the finished take check | 182 s, 284 s | – |
| YuE2 Q8_0, 1:00 song with score, 8 steps | 39 to 42 s | 5.4 GB |

## Speed (base M5 MacBook Air, YuE2 Q8_0, measured 2026-12-02)
Score ≈ 50 tokens/s (~240 + 45 per lyric line, for the whole song even when length is capped).
Singing ≈ 47–54 tokens/s (25 tokens = 1 s of audio).
Acoustic render ≈ 1.3–1.8 ms per frame per step; VAE ≈ 2.3 ms per frame.

| Job | Time |
|---|---|
| 30 s song | 44 s |
| 1:00 song, Fast | ~85 s |
| Redo from 0:20 | 23 s |
| Style switch | 73 s |
| Transcribe a 46 s clip | 45 s |

Estimates self-calibrate (`outputs/rates.json`).

## Notes
- YuE2 sings **English and Mandarin** best.
- **Hindi and Punjabi**, measured 2026-12-22 on one 45 s song each: the share of the lyric a speech recogniser heard back,
  one number per take.

  | Engine | Hindi, Devanagari | Hindi, Latin letters | Punjabi, Gurmukhi | Punjabi, Latin letters |
  |---|---|---|---|---|
  | ACE Music v1 Flash | 47, 47, 43% | 91, 96, 96% | 82, 88% | 95, 89% |
  | YuE2 | 93, 72% | 64, 77% | – | – |
  | ACE-Step 1.5 | 92, 93% | 77, 92% | – | – |

  So Flash gets Devanagari lyrics converted to Latin letters (`qc.romanise`); the song keeps the lyrics as you wrote them.
- Licences: YuE2 weights CC BY-NC 4.0 (non-commercial). Covers of others' songs are for personal use.
- Tests: `node tools/ui-test.mjs shots|flash|flows|create|remakes|takes|youtube|eval` (headless Chrome; screenshots in tools/out/). `shots` = layout + interaction checks, no jobs; `flows` = master/stems/check/remix/export/bundle on `FLOW_SONG`; `create` = one 30 s YuE2 + one 20 s ACE render.

## Licence and credits
- **Code:** MIT (see `LICENSE`). Bundled: abcjs (MIT), d3 (ISC) and the Google Sans Flex, Roboto Mono and Material Symbols fonts
  in `web/vendor/` with their licence files.
- **Models are not included** and keep their own licences; read them before releasing music:
  **[ACE Music](https://acemusic.ai) v1 Flash** (ACE Music licence: commercial use is free while yearly revenue,
  affiliates included, is at most US$500,000; an app made available to others must show "ACE Music" linked to
  https://acemusic.ai where people create or play music, which the studio's footer does),
  YuE2-3B (CC BY-NC 4.0, with an individual-creator permission in the upstream MODEL_LICENSE), ACE-Step 1.5,
  Qwen3-ASR + ForcedAligner, Mel-Band RoFormer, HTDemucs, SheetSage2 (non-commercial), ROSVOT, CED, Apollo,
  Stable Audio 3 Small, Magenta RealTime 2, SoulX-Singer, Audio Flamingo (non-commercial), SAM-Audio, UniverSR,
  MuLaCover (non-commercial). The studio's Release tab shows a licence light per song.
- **Engine:** [audio.cpp](https://github.com/0xShug0/audio.cpp) (Apache-2.0). Model options: its `docs/models/`.
- Covers of other people's songs are for personal use unless you hold the rights.

